# Seed S = 9152
import datetime
import http.client
import json
import os
import random
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from load_test import make_record

BATCH = 200


def probe(mode, workers, seconds, url_host="localhost", url_port=8080):
    tag = f"P{int(time.time()) % 1000000}"
    latencies = []
    lock = threading.Lock()
    stop = time.time() + seconds
    records = [0]
    errors = [0]

    def worker(k):
        rng = random.Random(k)
        conn = http.client.HTTPConnection(url_host, url_port, timeout=120)
        now = datetime.datetime.now(datetime.timezone.utc)
        n = 0
        while time.time() < stop:
            cart = f"probe-{k}" if mode == "distinct" else "probe-same"
            recs = [make_record(f"{tag}-{k}-{n}-{i}", now - datetime.timedelta(seconds=10 * (100000 - n * BATCH - i)), rng)
                    for i in range(BATCH)]
            body = json.dumps({"schemaVersion": 1, "cartId": cart, "records": recs}).encode()
            started = time.perf_counter()
            conn.request("POST", "/api/v1/telemetry/batches", body, {"Content-Type": "application/json"})
            response = conn.getresponse()
            response.read()
            with lock:
                latencies.append((time.perf_counter() - started) * 1000)
                if response.status == 200:
                    records[0] += BATCH
                else:
                    errors[0] += 1
            n += 1

    threads = [threading.Thread(target=worker, args=(k,)) for k in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    latencies.sort()
    return {"mode": mode, "workers": workers, "seconds": seconds, "batch_size": BATCH,
            "records_per_sec": round(records[0] / seconds), "batches": len(latencies), "errors": errors[0],
            "p50_ms": round(latencies[len(latencies) // 2]), "p95_ms": round(latencies[int(len(latencies) * 0.95)])}


if __name__ == "__main__":
    for mode, workers in (("distinct", 1), ("distinct", 4), ("distinct", 8), ("same", 4)):
        print(json.dumps(probe(mode, workers, 15)), flush=True)
