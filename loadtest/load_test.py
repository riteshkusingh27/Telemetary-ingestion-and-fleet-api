# Seed S = 9152
import argparse
import csv
import http.client
import json
import os
import platform
import random
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INTERVAL_S = 10.0


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def make_record(record_id, at, rng):
    temp = 4.0 + rng.uniform(-0.8, 0.8)
    return {
        "recordId": record_id,
        "recordedAt": iso(at),
        "cabinTemp1C": round(temp, 2),
        "cabinTemp2C": round(temp + 0.2, 2),
        "doorOpen": False,
        "compressorState": "ON",
        "fanState": "ON",
        "batteryVoltageV": 24.1,
        "batteryCurrentA": 1.8,
        "socPct": 81.0,
        "latitude": None,
        "longitude": None,
        "faultBits": None,
    }


class Client:
    def __init__(self, url, timeout):
        parsed = urlparse(url)
        self.host, self.port, self.timeout = parsed.hostname, parsed.port or 80, timeout
        self.local = threading.local()

    def post(self, body):
        conn = getattr(self.local, "conn", None)
        if conn is None:
            conn = self.local.conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            conn.request("POST", "/api/v1/telemetry/batches", body=body, headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            payload = response.read()
            return response.status, payload
        except Exception:
            conn.close()
            self.local.conn = None
            raise


class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.rows = []
        self.errors = {}
        self.retries = 0
        self.expected = 0
        self.per_second_acked = {}
        self.request_bytes = []

    def add(self, row):
        with self.lock:
            self.rows.append(row)


def send(client, rec, kind, cart, records, t0, scheduled, rng, max_retries=5):
    body = json.dumps({"schemaVersion": 1, "cartId": cart, "records": records}, separators=(",", ":")).encode()
    retries = 0
    status = None
    started = time.perf_counter()
    sent_wall = time.time()
    while True:
        attempt_start = time.perf_counter()
        try:
            status, _ = client.post(body)
            outcome = "ok" if status == 200 else f"http_{status}"
        except Exception as exc:
            outcome = type(exc).__name__
            status = None
        transient = status is None or status >= 500 or status in (408, 429)
        if outcome == "ok" or not transient or retries >= max_retries:
            break
        retries += 1
        time.sleep(min(5.0, 0.25 * (2 ** retries)) * rng.random())
    finished = time.perf_counter()
    latency_ms = (finished - attempt_start) * 1000
    total_ms = (finished - started) * 1000
    with rec.lock:
        rec.retries += retries
        if outcome != "ok":
            rec.errors[outcome] = rec.errors.get(outcome, 0) + 1
        else:
            second = int(sent_wall - t0)
            rec.per_second_acked[second] = rec.per_second_acked.get(second, 0) + len(records)
        rec.request_bytes.append(len(body))
        rec.rows.append((round(sent_wall - t0, 3), kind, cart, len(records), status or 0, outcome, retries,
                         round(latency_ms, 2), round(total_ms, 2), round((sent_wall - scheduled) * 1000, 2)))


def sleep_until(target):
    while True:
        remaining = target - time.time()
        if remaining <= 0:
            return
        time.sleep(remaining if remaining > 0.003 else 0)


def percentile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[index]


def sql(query):
    out = subprocess.run(
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "telemetry", "-d", "telemetry", "-At", "-c",
         query], cwd=ROOT, capture_output=True, text=True, timeout=300)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip())
    return out.stdout.strip()


def powershell(command):
    try:
        return subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True,
                              timeout=60).stdout.strip()
    except Exception as exc:
        return f"unavailable: {exc}"


def run_cmd(args):
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=60)
        return (out.stdout + out.stderr).strip()
    except Exception as exc:
        return f"unavailable: {exc}"


def environment(url):
    port = urlparse(url).port or 80
    pid = powershell(f"(Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue "
                     f"| Select-Object -First 1).OwningProcess")
    return {
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "cpu": powershell("(Get-CimInstance Win32_Processor | Select-Object -First 1).Name"),
        "logical_cpus": os.cpu_count(),
        "ram_gb": powershell("[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)"),
        "java": run_cmd(["java", "-version"]).splitlines()[0:2],
        "docker": run_cmd(["docker", "version", "--format", "client {{.Client.Version}} server {{.Server.Version}}"]),
        "docker_vm_cpus_mem_bytes": run_cmd(["docker", "info", "--format", "{{.NCPU}} cpus {{.MemTotal}}"]),
        "postgres": sql("SELECT version()"),
        "postgres_settings": sql("SELECT name||'='||setting FROM pg_settings WHERE name IN "
                                 "('shared_buffers','max_connections','synchronous_commit','fsync','wal_level')"
                                 ).splitlines(),
        "backend_pid": pid,
        "backend_config": {"hikari_pool": os.environ.get("DB_POOL_SIZE", "20 (default)"),
                           "tomcat_threads": os.environ.get("TOMCAT_THREADS", "100 (default)"),
                           "max_batch_size": os.environ.get("MAX_BATCH_SIZE", "500 (default)")},
        "note": "load generator, backend, and PostgreSQL container all share this one machine",
    }


def cpu_seconds(pid):
    if not pid or not pid.isdigit():
        return None
    out = powershell(f"(Get-Process -Id {pid}).TotalProcessorTime.TotalSeconds")
    try:
        return float(out)
    except ValueError:
        return None


def docker_stats():
    return run_cmd(["docker", "stats", "--no-stream", "--format", "{{.Name}} cpu={{.CPUPerc}} mem={{.MemUsage}}"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["steady", "reconnect"], required=True)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--carts", type=int, default=2000)
    parser.add_argument("--warmup", type=float, default=30.0)
    parser.add_argument("--duration", type=float, default=300.0, help="steady: measured seconds")
    parser.add_argument("--reconnect-carts", type=int, default=200)
    parser.add_argument("--backlog", type=int, default=1800)
    parser.add_argument("--backlog-batch", type=int, default=200)
    parser.add_argument("--backlog-batches-per-sec", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=64)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--run-id")
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "results"))
    args = parser.parse_args()

    run_id = args.run_id or "L" + datetime.now().strftime("%m%d%H%M%S")
    os.makedirs(args.out_dir, exist_ok=True)
    rng = random.Random(9152)
    client = Client(args.url, args.timeout)
    rec = Recorder()
    env = environment(args.url)
    cpu_before = cpu_seconds(env["backend_pid"])
    self_before = time.process_time()

    carts = [f"load-{i:04d}" for i in range(args.carts)]
    slot = INTERVAL_S / args.carts
    counters = [0] * args.carts
    expected_ids = set()
    expected_lock = threading.Lock()

    live_pool = ThreadPoolExecutor(max_workers=args.workers)
    backlog_pool = ThreadPoolExecutor(max_workers=8)
    futures = []

    t0 = time.time() + 1.0
    measure_start = t0 + args.warmup
    burst = {"start": None, "end": None, "scheduled_batches": 0, "done_batches": 0}
    stop_live = threading.Event()
    stats_snapshots = []

    def backlog_dispatcher():
        burst["start"] = time.time()
        batches = []
        per_cart_batches = (args.backlog + args.backlog_batch - 1) // args.backlog_batch
        burst_wall = datetime.now(timezone.utc)
        for b in range(per_cart_batches):
            for c in range(args.reconnect_carts):
                lo = b * args.backlog_batch
                hi = min(args.backlog, lo + args.backlog_batch)
                records = []
                for i in range(lo, hi):
                    at = burst_wall - timedelta(seconds=INTERVAL_S * (args.backlog - i))
                    records.append(make_record(f"{run_id}-bk-{c:04d}-{i:05d}", at, rng))
                batches.append((carts[c], records))
        burst["scheduled_batches"] = len(batches)
        interval = 1.0 / args.backlog_batches_per_sec
        start = time.time()
        pending = []
        for n, (cart, records) in enumerate(batches):
            sleep_until(start + n * interval)
            with expected_lock:
                expected_ids.update((cart, r["recordId"]) for r in records)
            pending.append(backlog_pool.submit(send, client, rec, "backlog", cart, records, t0,
                                               start + n * interval, rng))
        for f in pending:
            f.result()
        burst["end"] = time.time()
        stop_live.set()

    def progress():
        last_rows = 0
        while not progress_stop.wait(10):
            with rec.lock:
                done = len(rec.rows)
                errors = sum(rec.errors.values())
                retries = rec.retries
                recent = [r[7] for r in rec.rows[-200:]]
            rate = (done - last_rows) / 10
            last_rows = done
            print(f"[t={time.time() - t0:6.0f}s] requests_done={done} (+{rate:.0f}/s) errors={errors} "
                  f"retries={retries} recent_p50_ms={percentile(recent, 0.5)}", file=sys.stderr, flush=True)

    progress_stop = threading.Event()
    threading.Thread(target=progress, daemon=True).start()
    dispatcher = None
    live_sent = 0
    n = 0
    live_end = measure_start + args.duration if args.scenario == "steady" else None
    burst_at = measure_start
    try:
        while True:
            now_target = t0 + n * slot
            if args.scenario == "steady" and now_target >= live_end:
                break
            if args.scenario == "reconnect":
                if dispatcher is None and now_target >= burst_at:
                    dispatcher = threading.Thread(target=backlog_dispatcher)
                    dispatcher.start()
                if stop_live.is_set():
                    break
            sleep_until(now_target)
            c = n % args.carts
            seq = counters[c]
            counters[c] += 1
            at = datetime.now(timezone.utc)
            record = make_record(f"{run_id}-lv-{c:04d}-{seq:06d}", at, rng)
            with expected_lock:
                expected_ids.add((carts[c], record["recordId"]))
            futures.append(live_pool.submit(send, client, rec, "live", carts[c], [record], t0, now_target, rng))
            live_sent += 1
            n += 1
            if n % (args.carts * 5) == 0 and len(stats_snapshots) < 3:
                stats_snapshots.append({"at_s": round(time.time() - t0, 1), "docker_stats": docker_stats()})
        if dispatcher:
            dispatcher.join()
        for f in futures:
            f.result()
    finally:
        progress_stop.set()
        live_pool.shutdown(wait=True)
        backlog_pool.shutdown(wait=True)
    t_end = time.time()
    cpu_after = cpu_seconds(env["backend_pid"])

    live_rows = [r for r in rec.rows if r[1] == "live"]
    back_rows = [r for r in rec.rows if r[1] == "backlog"]
    window_end = t_end if args.scenario == "reconnect" else live_end
    window_start = measure_start - t0
    window_len = (window_end - measure_start)
    in_window = [r for r in rec.rows if r[0] >= window_start and r[0] <= window_end - t0]
    acked_in_window = sum(r[3] for r in in_window if r[5] == "ok")

    def lat(rows, key):
        values = [r[key] for r in rows if r[5] == "ok"]
        return {"p50": percentile(values, 0.5), "p95": percentile(values, 0.95), "p99": percentile(values, 0.99),
                "max": max(values) if values else None, "n": len(values)}

    expected_unique = len(expected_ids)
    committed = int(sql(f"SELECT count(*) FROM telemetry WHERE record_id LIKE '{run_id}-%'"))
    committed_distinct = int(sql(
        f"SELECT count(DISTINCT cart_id || '/' || record_id) FROM telemetry WHERE record_id LIKE '{run_id}-%'"))
    live_window = [r for r in live_rows if r[0] >= window_start and r[0] <= window_end - t0]
    lag_values = [r[9] for r in live_rows]

    result = {
        "seed": 9152,
        "run_id": run_id,
        "scenario": args.scenario,
        "label": "local single-machine benchmark",
        "command": "python loadtest/load_test.py " + " ".join(sys.argv[1:]),
        "parameters": vars(args),
        "started_at_utc": datetime.fromtimestamp(t0, timezone.utc).isoformat(),
        "total_wall_seconds": round(t_end - t0, 1),
        "warmup_seconds": args.warmup,
        "measure_window_seconds": round(window_len, 1),
        "offered": {
            "live_records_per_sec_target": args.carts / INTERVAL_S,
            "live_records_scheduled_total": live_sent,
            "live_requests_per_sec_offered_in_window": round(len(live_window) / window_len, 2),
            "backlog_batches_per_sec_target": args.backlog_batches_per_sec if args.scenario == "reconnect" else None,
            "backlog_records_per_sec_target": (args.backlog_batches_per_sec * args.backlog_batch
                                               if args.scenario == "reconnect" else None),
        },
        "achieved": {
            "acked_records_per_sec_in_window": round(acked_in_window / window_len, 2),
            "batch_requests_per_sec_in_window": round(len(in_window) / window_len, 2),
            "live_acked_records_per_sec_in_window": round(
                sum(r[3] for r in live_window if r[5] == "ok") / window_len, 2),
            "dispatch_lag_ms_p95": percentile(lag_values, 0.95),
            "dispatch_lag_ms_max": max(lag_values) if lag_values else None,
        },
        "latency_ms_per_request_attempt": {"live": lat(live_rows, 7), "backlog": lat(back_rows, 7),
                                           "all": lat(rec.rows, 7)},
        "latency_ms_including_retries": {"live": lat(live_rows, 8), "backlog": lat(back_rows, 8)},
        "requests_total": len(rec.rows),
        "errors_by_type": rec.errors,
        "errors_total": sum(rec.errors.values()),
        "retries_total": rec.retries,
        "request_body_bytes": {"mean": round(sum(rec.request_bytes) / len(rec.request_bytes), 1),
                               "live_single_record_mean": round(
                                   sum(b for b, r in zip(rec.request_bytes, rec.rows) if r[1] == "live")
                                   / max(1, len(live_rows)), 1)},
        "records": {"expected_unique": expected_unique, "committed_rows": committed,
                    "committed_distinct": committed_distinct, "missing": expected_unique - committed_distinct,
                    "duplicates": committed - committed_distinct},
        "environment": env,
        "backend_cpu_seconds_used": None if cpu_before is None or cpu_after is None
        else round(cpu_after - cpu_before, 1),
        "load_generator_cpu_seconds_used": round(time.process_time() - self_before, 1),
        "docker_stats_samples": stats_snapshots,
    }
    if args.scenario == "reconnect":
        drain = burst["end"] - burst["start"]
        backlog_records = args.reconnect_carts * args.backlog
        result["reconnect"] = {
            "reconnecting_carts": args.reconnect_carts,
            "backlog_records_per_cart": args.backlog,
            "backlog_records_total": backlog_records,
            "backlog_batch_size": args.backlog_batch,
            "rate_limit_batches_per_sec": args.backlog_batches_per_sec,
            "rate_limit_records_per_sec": args.backlog_batches_per_sec * args.backlog_batch,
            "backlog_batches": burst["scheduled_batches"],
            "drain_seconds": round(drain, 1),
            "drain_records_per_sec": round(backlog_records / drain, 1),
            "ideal_drain_seconds_at_rate_limit": round(backlog_records / (args.backlog_batches_per_sec
                                                                          * args.backlog_batch), 1),
        }

    base = os.path.join(args.out_dir, f"load_{args.scenario}_{run_id}")
    with open(base + ".json", "w") as handle:
        json.dump(result, handle, indent=2)
    with open(base + "_requests.csv", "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["t_offset_s", "kind", "cart", "records", "status", "outcome", "retries",
                         "attempt_latency_ms", "total_latency_ms", "dispatch_lag_ms"])
        writer.writerows(rec.rows)
    print(json.dumps({k: result[k] for k in ("run_id", "scenario", "measure_window_seconds", "offered", "achieved",
                                              "latency_ms_per_request_attempt", "errors_total", "retries_total",
                                              "records", "reconnect") if k in result}, indent=2))
    print("results written to", base + ".json")


if __name__ == "__main__":
    main()
