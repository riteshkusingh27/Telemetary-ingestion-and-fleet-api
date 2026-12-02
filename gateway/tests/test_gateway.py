# Seed S = 9152
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

from gateway.queue_store import QueueFull, QueueStore, StorageError
from gateway.replay import parse_start
from gateway.tests.fault_proxy import DropAckProxy

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BACKEND = os.environ.get("BACKEND_URL", "http://localhost:8080")
CSV = next(p for p in (os.path.join(ROOT, "data", "9152_telemetry.csv"), os.path.join(ROOT, "data", "telemetry_9152.csv"))
           if os.path.exists(p))
DEAD_URL = "http://127.0.0.1:9"
RUN = time.strftime("%H%M%S")


def sql(query):
    out = subprocess.run(
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "telemetry", "-d", "telemetry", "-At", "-c", query],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line]


def stored_ids(cart):
    return set(sql(f"SELECT record_id FROM telemetry WHERE cart_id = '{cart}'"))


def gateway(*args):
    proc = subprocess.run([sys.executable, "-m", "gateway", *args], cwd=ROOT, capture_output=True, text=True)
    last = [line for line in proc.stdout.splitlines() if line.startswith("{")]
    return proc.returncode, (json.loads(last[-1]) if last else {}), proc.stderr


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "queue.sqlite")

    def tearDown(self):
        self.tmp.cleanup()

    def test_restart_with_same_sqlite_file_drains_1800_backlog(self):
        cart = f"t-restart-{RUN}"
        started = time.monotonic()
        code, collected, _ = gateway("simulate", "--db", self.db, "--url", DEAD_URL, "--cart", cart, "--count", "1800",
                                     "--interval", "0.002", "--timeout", "1", "--backoff-base", "0.5")
        self.assertEqual(code, 0)
        self.assertEqual(collected["queue_pending"], 1800)
        self.assertEqual(collected["acked_records"], 0)
        self.assertGreater(collected["transient_failures"], 0)
        self.assertEqual(stored_ids(cart), set())

        queue = QueueStore(self.db)
        expected = queue.pending_record_ids(cart)
        queue.close()
        self.assertEqual(len(expected), 1800)
        self.assertEqual(len(set(expected)), 1800)

        code, drained, _ = gateway("drain", "--db", self.db, "--url", BACKEND, "--batch-size", "200")
        elapsed = time.monotonic() - started
        self.assertEqual(code, 0, drained)
        self.assertEqual(drained["queue_pending"], 0)
        self.assertEqual(drained["rejected_records"], 0)
        self.assertEqual(stored_ids(cart), set(expected))
        print(json.dumps({"test": "restart_drain_1800", "simulated_outage": True,
                          "collection_failed_attempts": collected["transient_failures"],
                          "collect_seconds": collected["collect_seconds"], "drain_seconds": drained["drain_seconds"],
                          "total_wall_seconds": round(elapsed, 2), "requests_to_drain": drained["requests"],
                          "queue_disk_bytes_at_1800": collected["queue_disk_bytes"]}))

    def test_lost_acknowledgement_after_commit_leaves_no_missing_or_duplicate_records(self):
        cart = f"t-lostack-{RUN}"
        code, collected, _ = gateway("simulate", "--db", self.db, "--offline", "--cart", cart, "--count", "1800",
                                     "--interval", "0")
        self.assertEqual(code, 0)
        queue = QueueStore(self.db)
        expected = queue.pending_record_ids(cart)
        queue.close()
        self.assertEqual(len(expected), 1800)

        started = time.monotonic()
        with DropAckProxy(BACKEND, drop_first=3) as proxy:
            code, drained, _ = gateway("drain", "--db", self.db, "--url", proxy.url, "--batch-size", "200",
                                       "--timeout", "5", "--backoff-base", "0.05", "--backoff-cap", "0.2")
        elapsed = time.monotonic() - started
        self.assertEqual(code, 0, drained)
        self.assertEqual(drained["queue_pending"], 0)
        self.assertEqual(proxy.dropped, 3)
        self.assertGreaterEqual(proxy.duplicates_reported, 200)
        self.assertEqual(proxy.inserted_reported, 1800)
        db_ids = stored_ids(cart)
        self.assertEqual(db_ids, set(expected))
        self.assertEqual(int(sql(f"SELECT count(*) FROM telemetry WHERE cart_id = '{cart}'")[0]), 1800)
        print(json.dumps({"test": "lost_ack_1800", "responses_dropped_after_commit": proxy.dropped,
                          "requests_forwarded_to_backend": proxy.forwarded,
                          "records_inserted_total": proxy.inserted_reported,
                          "duplicate_records_absorbed": proxy.duplicates_reported,
                          "committed_rows": len(db_ids), "expected_rows": len(expected),
                          "missing": len(set(expected) - db_ids), "unexpected": len(db_ids - set(expected)),
                          "gateway_transient_failures": drained["transient_failures"],
                          "wall_seconds": round(elapsed, 2)}))

    def test_permanent_rejection_is_quarantined_not_dropped_and_does_not_block_good_records(self):
        cart = f"t-reject-{RUN}"
        queue = QueueStore(self.db)
        good = []
        for i in range(5):
            rid = f"{cart}-{i}"
            record = {"recordId": rid, "recordedAt": "2026-12-02T04:30:00Z", "cabinTemp1C": 4.0 + i,
                      "compressorState": "BROKEN" if i == 2 else "ON"}
            queue.enqueue(cart, rid, record)
            if i != 2:
                good.append(rid)
        queue.close()
        code, out, _ = gateway("drain", "--db", self.db, "--url", BACKEND, "--batch-size", "5")
        self.assertEqual(code, 1)
        self.assertEqual(out["queue_pending"], 0)
        self.assertEqual(out["queue_rejected"], 1)
        self.assertEqual(stored_ids(cart), set(good))
        queue = QueueStore(self.db)
        row = queue.conn.execute("SELECT record_id, http_status FROM rejected").fetchone()
        self.assertEqual(row, (f"{cart}-2", 400))
        queue.close()

    def test_full_queue_refuses_new_readings_and_keeps_existing_ones(self):
        queue = QueueStore(self.db, max_rows=10)
        for i in range(10):
            queue.enqueue("c", f"r{i}", {"recordId": f"r{i}"})
        with self.assertRaises(QueueFull):
            queue.enqueue("c", "r10", {"recordId": "r10"})
        self.assertEqual(queue.pending_record_ids(), [f"r{i}" for i in range(10)])
        queue.close()

    def test_sqlite_disk_full_raises_and_keeps_acknowledged_rows(self):
        queue = QueueStore(self.db, max_page_count=40)
        stored = 0
        with self.assertRaises(StorageError):
            for i in range(10_000):
                queue.enqueue("c", f"r{i}", {"recordId": f"r{i}", "pad": "x" * 200})
                stored += 1
        self.assertGreater(stored, 0)
        self.assertEqual(queue.pending_count(), stored)
        self.assertEqual(queue.pending_record_ids(), [f"r{i}" for i in range(stored)])
        queue.close()

    def test_csv_replay_reuses_ids_and_keeps_repeated_timestamp_rows(self):
        source = f"t{RUN}"
        start = "2026-12-01T00:00:00Z"
        rows = 3000
        ids_by_run = []
        for attempt in range(2):
            db = os.path.join(self.tmp.name, f"replay{attempt}.sqlite")
            code, out, err = gateway("replay", CSV, "--db", db, "--url", BACKEND, "--start", start,
                                     "--source", source, "--limit", str(rows))
            self.assertEqual(code, 0, err)
            ids_by_run.append(set(sql(f"SELECT record_id FROM telemetry WHERE record_id LIKE '{source}-%'")))
            self.assertEqual(out["queue_pending"], 0)
        self.assertEqual(len(ids_by_run[0]), rows)
        self.assertEqual(ids_by_run[0], ids_by_run[1])
        self.assertEqual(out["inserted_by_server"], 0)
        self.assertEqual(out["duplicates_reported_by_server"], rows)
        repeated = int(sql(
            f"SELECT count(*) FROM telemetry WHERE record_id LIKE '{source}-%' AND cart_id = '1' "
            f"AND recorded_at = timestamptz '{start}' + interval '2020 seconds'")[0])
        self.assertEqual(repeated, 2)
        first = sql(f"SELECT cabin_temp1_c, door_open, compressor_state, soc_pct, cabin_temp2_c, fan_state "
                    f"FROM telemetry WHERE record_id = '{source}-1-0000001'")[0]
        self.assertEqual(first, "4.97|f|OFF|100||")

    def test_start_time_requires_offset(self):
        with self.assertRaises(ValueError):
            parse_start("2026-12-01T00:00:00")


if __name__ == "__main__":
    unittest.main()
