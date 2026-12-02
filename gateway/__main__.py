# Seed S = 9152
import argparse
import json
import logging
import math
import os
import random
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

from gateway.queue_store import QueueFull, QueueStore, StorageError
from gateway.replay import DEFAULT_SOURCE, parse_start, replay
from gateway.uploader import Backoff, TransientFailure, Uploader

EXIT_STORAGE = 3


def common(parser):
    parser.add_argument("--db", default=os.environ.get("GATEWAY_DB", "gateway-queue.sqlite"))
    parser.add_argument("--url", default=os.environ.get("BACKEND_URL", "http://localhost:8080"))
    parser.add_argument("--batch-size", type=int, default=200)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--backoff-base", type=float, default=1.0)
    parser.add_argument("--backoff-cap", type=float, default=60.0)
    parser.add_argument("--max-rows", type=int, default=100_000)
    parser.add_argument("--auth-token", default=os.environ.get("GATEWAY_TOKEN"))


def build(args):
    store = QueueStore(args.db, max_rows=args.max_rows)
    uploader = Uploader(store, args.url, batch_size=args.batch_size, timeout=args.timeout,
                        backoff=Backoff(args.backoff_base, args.backoff_cap), auth_token=args.auth_token)
    return store, uploader


def summary(store, uploader, extra=None):
    out = {
        "queue_pending": store.pending_count(),
        "queue_rejected": store.rejected_count(),
        "queue_disk_bytes": store.disk_bytes(),
        **uploader.stats.as_dict(),
    }
    if uploader.stats.latencies:
        out["max_request_seconds"] = round(max(uploader.stats.latencies), 4)
    out.update(extra or {})
    print(json.dumps(out))


def synthetic_reading(cart, index, start, rng):
    at = start + timedelta(seconds=10 * index)
    temp = 4.0 + 1.5 * math.sin(index / 60.0) + rng.uniform(-0.2, 0.2)
    return {
        "recordId": f"{cart}-{uuid.uuid4().hex}",
        "recordedAt": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cabinTemp1C": round(temp, 2),
        "cabinTemp2C": round(temp + 0.2, 2),
        "doorOpen": rng.random() < 0.02,
        "compressorState": "ON" if temp > 4.0 else "OFF",
        "fanState": "ON",
        "batteryVoltageV": round(24.0 + rng.uniform(-0.5, 0.5), 2),
        "batteryCurrentA": round(1.8 + rng.uniform(-0.3, 0.3), 2),
        "socPct": round(max(0.0, 100.0 - index * 0.002), 2),
        "latitude": None,
        "longitude": None,
        "faultBits": None,
    }


def cmd_simulate(args):
    store, uploader = build(args)
    rng = random.Random(9152)
    start = parse_start(args.start) if args.start else (
        datetime.now(timezone.utc).replace(microsecond=0) - timedelta(seconds=10 * args.count))
    next_attempt = 0.0
    began = time.monotonic()
    try:
        for i in range(args.count):
            record = synthetic_reading(args.cart, i, start, rng)
            store.enqueue(args.cart, record["recordId"], record)
            if not args.offline and time.monotonic() >= next_attempt:
                try:
                    uploader.upload_once()
                except TransientFailure:
                    next_attempt = time.monotonic() + uploader.backoff.next_delay()
            if args.interval:
                time.sleep(args.interval)
    except (QueueFull, StorageError) as exc:
        logging.error("collection stopped, unacknowledged readings are preserved: %s", exc)
        summary(store, uploader, {"collected": i, "stopped": str(exc)})
        return EXIT_STORAGE
    summary(store, uploader, {"collected": args.count, "collect_seconds": round(time.monotonic() - began, 3)})
    return 0


def cmd_drain(args):
    store, uploader = build(args)
    began = time.monotonic()
    complete = uploader.drain(max_seconds=args.max_seconds)
    summary(store, uploader, {"drained": complete, "drain_seconds": round(time.monotonic() - began, 3)})
    return 0 if complete and store.rejected_count() == 0 else 1


def cmd_replay(args):
    store, uploader = build(args)
    began = time.monotonic()
    count = replay(args.csv, store, uploader, parse_start(args.start), source=args.source, limit=args.limit)
    summary(store, uploader, {"csv_rows_read": count, "replay_seconds": round(time.monotonic() - began, 3)})
    return 0 if store.pending_count() == 0 and store.rejected_count() == 0 else 1


def cmd_status(args):
    store = QueueStore(args.db, max_rows=args.max_rows)
    print(json.dumps({"queue_pending": store.pending_count(), "queue_rejected": store.rejected_count(),
                      "queue_disk_bytes": store.disk_bytes()}))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="gateway")
    sub = parser.add_subparsers(dest="command", required=True)

    sim = sub.add_parser("simulate")
    common(sim)
    sim.add_argument("--cart", required=True)
    sim.add_argument("--count", type=int, required=True)
    sim.add_argument("--interval", type=float, default=10.0)
    sim.add_argument("--start")
    sim.add_argument("--offline", action="store_true")
    sim.set_defaults(func=cmd_simulate)

    drain = sub.add_parser("drain")
    common(drain)
    drain.add_argument("--max-seconds", type=float)
    drain.set_defaults(func=cmd_drain)

    rep = sub.add_parser("replay")
    common(rep)
    rep.add_argument("csv")
    rep.add_argument("--start", required=True)
    rep.add_argument("--source", default=DEFAULT_SOURCE)
    rep.add_argument("--limit", type=int)
    rep.set_defaults(func=cmd_replay)

    status = sub.add_parser("status")
    common(status)
    status.set_defaults(func=cmd_status)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s",
                        stream=sys.stderr)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
