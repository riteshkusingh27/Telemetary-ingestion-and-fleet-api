S = 9152

import argparse
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

INTERVAL_S = 10
SECONDS_PER_HOUR = 3600
SECONDS_PER_DAY = 86400
MONTH_DAYS = 30


def model():
    b = 180 + (S % 121)
    d = 2 + (S % 7)
    queued = d * SECONDS_PER_HOUR // INTERVAL_S
    backlog_bytes = queued * b
    rps_100 = 100 / INTERVAL_S
    rps_2000 = 2000 / INTERVAL_S
    month_bytes = rps_2000 * b * MONTH_DAYS * SECONDS_PER_DAY
    return {
        "S": S,
        "S mod 121": S % 121,
        "B bytes per record on the wire": b,
        "S mod 7": S % 7,
        "D hours of outage": d,
        "queued records per cart": queued,
        "backlog bytes per cart": backlog_bytes,
        "records/sec at 100 carts": rps_100,
        "records/sec at 2000 carts": rps_2000,
        "bytes/sec at 2000 carts": rps_2000 * b,
        "bytes per 30-day month at 2000 carts": month_bytes,
        "GB (10^9) per month at 2000 carts": round(month_bytes / 1e9, 2),
        "GiB (2^30) per month at 2000 carts": round(month_bytes / 2 ** 30, 2),
    }


def pct(measured, modelled):
    return round((measured - modelled) / modelled * 100, 1)


def measure(rows):
    from gateway.queue_store import QueueStore
    from gateway.replay import parse_start, read_rows

    csv_path = next(p for p in (os.path.join(ROOT, "data", "9152_telemetry.csv"),
                                os.path.join(ROOT, "data", "telemetry_9152.csv")) if os.path.exists(p))
    items = []
    for item in read_rows(csv_path, "check", parse_start("2026-12-01T00:00:00Z")):
        if item[0] == "1":
            items.append(item)
        if len(items) == rows:
            break
    records = [r for _, _, r in items]

    single = len(json.dumps({"schemaVersion": 1, "cartId": "1", "records": [records[0]]}, separators=(",", ":")))
    batch200 = len(json.dumps({"schemaVersion": 1, "cartId": "1", "records": records[:200]}, separators=(",", ":")))
    per_record_in_batch = batch200 / 200
    nonnull = [{k: v for k, v in r.items() if v is not None} for r in records[:200]]
    compact = len(json.dumps({"schemaVersion": 1, "cartId": "1", "records": nonnull}, separators=(",", ":"))) / 200
    queue_row_payload = sum(len(json.dumps(r, separators=(",", ":"))) for r in records) / len(records)

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "queue.sqlite")
        store = QueueStore(path)
        for i in range(0, len(items), 100):
            store.enqueue_many(items[i:i + 100])
        store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        size = os.path.getsize(path)
        store.close()

    out = {
        "rows measured (CSV cart 1, first rows)": len(records),
        "JSON bytes, single-record request": single,
        "JSON bytes per record in a 200-record request (nulls included)": round(per_record_in_batch, 1),
        "JSON bytes per record if null fields were omitted": round(compact, 1),
        "SQLite payload bytes per queued record": round(queue_row_payload, 1),
        "SQLite file bytes after checkpoint": size,
        "SQLite bytes per record on disk": round(size / len(records), 1),
    }
    out["JSON per record vs model B"] = f"{pct(per_record_in_batch, 180 + S % 121)}%"
    out["SQLite per record vs model B"] = f"{pct(size / len(records), 180 + S % 121)}%"
    return out


def postgres_storage():
    def sql(query):
        proc = subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "telemetry", "-d",
                               "telemetry", "-At", "-F", "|", "-c", query], cwd=ROOT, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr)
        return proc.stdout.strip()

    sql("VACUUM (ANALYZE) telemetry")
    rows, heap, idx, avg_tuple = sql(
        "SELECT count(*), pg_table_size('telemetry'), pg_indexes_size('telemetry'), "
        "(SELECT avg(pg_column_size(t.*)) FROM telemetry t) FROM telemetry").split("|")
    rows = int(rows)
    b = 180 + S % 121
    return {
        "PostgreSQL rows in telemetry": rows,
        "table bytes (heap + toast + fsm/vm)": int(heap),
        "index bytes": int(idx),
        "avg tuple bytes (pg_column_size, no row header)": round(float(avg_tuple), 1),
        "table bytes per row": round(int(heap) / rows, 1),
        "table+index bytes per row": round((int(heap) + int(idx)) / rows, 1),
        "table+index per row vs model B": f"{pct((int(heap) + int(idx)) / rows, b)}%",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--measure", action="store_true", help="measure JSON and SQLite size from the CSV")
    parser.add_argument("--postgres", action="store_true", help="also measure PostgreSQL storage (docker compose up)")
    parser.add_argument("--rows", type=int, default=1800)
    args = parser.parse_args()

    print(f"S = {S}")
    print("--- worked model ---")
    for key, value in model().items():
        print(f"{key}: {value}")
    if args.measure:
        print("--- measured (not the 257-byte model) ---")
        for key, value in measure(args.rows).items():
            print(f"{key}: {value}")
    if args.postgres:
        print("--- PostgreSQL ---")
        for key, value in postgres_storage().items():
            print(f"{key}: {value}")


if __name__ == "__main__":
    main()
