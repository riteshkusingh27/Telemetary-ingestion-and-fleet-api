# Seed S = 9152
import http.client
import json
import logging
import random
import socket
import time
import urllib.error
import urllib.request

log = logging.getLogger("gateway.uploader")

TRANSIENT_CLIENT_STATUSES = {401, 403, 407, 408, 425, 429}


class TransientFailure(Exception):
    pass


class Backoff:
    def __init__(self, base=1.0, cap=60.0, rng=None):
        self.base = base
        self.cap = cap
        self.rng = rng or random.Random()
        self.attempt = 0

    def next_delay(self):
        ceiling = min(self.cap, self.base * (2 ** self.attempt))
        self.attempt += 1
        return self.rng.uniform(0, ceiling)

    def reset(self):
        self.attempt = 0


class Stats:
    def __init__(self):
        self.requests = 0
        self.acked_records = 0
        self.inserted = 0
        self.duplicates = 0
        self.transient_failures = 0
        self.rejected_records = 0
        self.latencies = []

    def as_dict(self):
        return {
            "requests": self.requests,
            "acked_records": self.acked_records,
            "inserted_by_server": self.inserted,
            "duplicates_reported_by_server": self.duplicates,
            "transient_failures": self.transient_failures,
            "rejected_records": self.rejected_records,
        }


class Uploader:
    def __init__(self, store, base_url, schema_version=1, batch_size=200, timeout=5.0, backoff=None,
                 sleep=time.sleep, auth_token=None):
        self.store = store
        self.url = base_url.rstrip("/") + "/api/v1/telemetry/batches"
        self.schema_version = schema_version
        self.batch_size = batch_size
        self.timeout = timeout
        self.backoff = backoff or Backoff()
        self.sleep = sleep
        self.auth_token = auth_token
        self.stats = Stats()

    def _post(self, rows):
        body = json.dumps({
            "schemaVersion": self.schema_version,
            "cartId": rows[0]["cart_id"],
            "records": [r["record"] for r in rows],
        }, separators=(",", ":")).encode()
        headers = {"Content-Type": "application/json"}
        if self.auth_token:
            headers["Authorization"] = "Bearer " + self.auth_token
        request = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        self.stats.requests += 1
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = response.read()
                status = response.status
        except urllib.error.HTTPError as exc:
            status = exc.code
            payload = exc.read()
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError,
                http.client.HTTPException, OSError) as exc:
            self.stats.transient_failures += 1
            raise TransientFailure(f"{type(exc).__name__}: {exc}") from exc
        finally:
            self.stats.latencies.append(time.perf_counter() - started)
        return status, payload

    def _deliver(self, rows):
        status, payload = self._post(rows)
        if status == 200:
            result = json.loads(payload)
            self.store.ack([r["seq"] for r in rows])
            self.stats.acked_records += len(rows)
            self.stats.inserted += result.get("inserted", 0)
            self.stats.duplicates += result.get("duplicates", 0)
            return
        if 500 <= status or status in TRANSIENT_CLIENT_STATUSES:
            self.stats.transient_failures += 1
            raise TransientFailure(f"HTTP {status}")
        if len(rows) > 1:
            middle = len(rows) // 2
            self._deliver(rows[:middle])
            self._deliver(rows[middle:])
            return
        detail = payload.decode("utf-8", "replace")[:500]
        log.error("permanent rejection of record %s (HTTP %s): %s", rows[0]["record_id"], status, detail)
        self.store.reject(rows[0], status, detail)
        self.stats.rejected_records += 1

    def upload_once(self):
        rows = self.store.peek_batch(self.batch_size)
        if not rows:
            return 0
        self._deliver(rows)
        self.backoff.reset()
        return len(rows)

    def drain(self, max_seconds=None):
        deadline = None if max_seconds is None else time.monotonic() + max_seconds
        while self.store.pending_count() > 0:
            try:
                self.upload_once()
            except TransientFailure as exc:
                delay = self.backoff.next_delay()
                log.warning("upload failed (%s); retrying in %.2fs, %d records stay queued", exc, delay,
                            self.store.pending_count())
                if deadline is not None and time.monotonic() + delay > deadline:
                    return False
                self.sleep(delay)
            if deadline is not None and time.monotonic() > deadline:
                return self.store.pending_count() == 0
        return True
