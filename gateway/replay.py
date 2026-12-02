# Seed S = 9152
import csv
from datetime import datetime, timedelta, timezone

EXPECTED_COLUMNS = ["cart_id", "ts_s", "cabin_temp", "door", "compressor", "soc_pct"]
DEFAULT_SOURCE = "csv9152"


def parse_start(text):
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("replay start time must include a UTC offset, for example 2026-12-01T00:00:00Z")
    return value.astimezone(timezone.utc)


def record_id(source, cart_id, row_number):
    return f"{source}-{cart_id}-{row_number:07d}"


def row_to_record(source, start, row, row_number):
    cart_id = row["cart_id"]
    recorded_at = start + timedelta(seconds=int(row["ts_s"]))
    compressor = {"0": "OFF", "1": "ON"}[row["compressor"]]
    door = {"0": False, "1": True}[row["door"]]
    record = {
        "recordId": record_id(source, cart_id, row_number),
        "recordedAt": recorded_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cabinTemp1C": float(row["cabin_temp"]),
        "cabinTemp2C": None,
        "doorOpen": door,
        "compressorState": compressor,
        "fanState": None,
        "batteryVoltageV": None,
        "batteryCurrentA": None,
        "socPct": float(row["soc_pct"]),
        "latitude": None,
        "longitude": None,
        "faultBits": None,
    }
    return cart_id, record["recordId"], record


def read_rows(path, source, start):
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != EXPECTED_COLUMNS:
            raise ValueError(f"unexpected CSV columns {reader.fieldnames}; expected {EXPECTED_COLUMNS}")
        for number, row in enumerate(reader, start=1):
            try:
                yield row_to_record(source, start, row, number)
            except (KeyError, ValueError) as exc:
                raise ValueError(f"data row {number} (file line {number + 1}) is invalid: {exc!r}") from exc


def replay(path, store, uploader, start, source=DEFAULT_SOURCE, chunk=2000, limit=None):
    total = 0
    pending = []
    for item in read_rows(path, source, start):
        pending.append(item)
        total += 1
        if len(pending) >= chunk:
            store.enqueue_many(pending)
            pending = []
            uploader.drain()
        if limit is not None and total >= limit:
            break
    if pending:
        store.enqueue_many(pending)
    uploader.drain()
    return total
