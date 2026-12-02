# Seed S = 9152
import json
import os
import shutil
import sqlite3
import time


class QueueFull(Exception):
    pass


class StorageError(Exception):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS queue (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    cart_id     TEXT NOT NULL,
    record_id   TEXT NOT NULL,
    payload     TEXT NOT NULL,
    enqueued_at REAL NOT NULL,
    UNIQUE (cart_id, record_id)
);
CREATE TABLE IF NOT EXISTS rejected (
    seq         INTEGER PRIMARY KEY,
    cart_id     TEXT NOT NULL,
    record_id   TEXT NOT NULL,
    payload     TEXT NOT NULL,
    http_status INTEGER,
    error       TEXT,
    rejected_at REAL NOT NULL
);
"""


class QueueStore:
    def __init__(self, path, max_rows=100_000, min_free_bytes=50 * 1024 * 1024, max_page_count=None):
        self.path = path
        self.max_rows = max_rows
        self.min_free_bytes = min_free_bytes
        self.conn = sqlite3.connect(path, isolation_level=None, timeout=30)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        if max_page_count is not None:
            self.conn.execute(f"PRAGMA max_page_count={int(max_page_count)}")
        self.conn.executescript(SCHEMA)

    def close(self):
        self.conn.close()

    def pending_count(self):
        return self.conn.execute("SELECT count(*) FROM queue").fetchone()[0]

    def rejected_count(self):
        return self.conn.execute("SELECT count(*) FROM rejected").fetchone()[0]

    def disk_bytes(self):
        total = 0
        for suffix in ("", "-wal", "-shm"):
            candidate = self.path + suffix
            if os.path.exists(candidate):
                total += os.path.getsize(candidate)
        return total

    def enqueue_many(self, items):
        items = list(items)
        if not items:
            return 0
        if self.pending_count() + len(items) > self.max_rows:
            raise QueueFull(
                f"queue holds {self.pending_count()} of {self.max_rows} rows; refusing {len(items)} more"
            )
        directory = os.path.dirname(os.path.abspath(self.path))
        if shutil.disk_usage(directory).free < self.min_free_bytes:
            raise QueueFull(f"free disk space below reserve of {self.min_free_bytes} bytes")
        now = time.time()
        rows = [(cart, rid, json.dumps(rec, separators=(",", ":")), now) for cart, rid, rec in items]
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            before = self.conn.total_changes
            self.conn.executemany(
                "INSERT OR IGNORE INTO queue (cart_id, record_id, payload, enqueued_at) VALUES (?, ?, ?, ?)", rows
            )
            added = self.conn.total_changes - before
            self.conn.execute("COMMIT")
            return added
        except sqlite3.OperationalError as exc:
            self._rollback()
            raise StorageError(f"could not persist readings: {exc}") from exc

    def enqueue(self, cart_id, record_id, record):
        return self.enqueue_many([(cart_id, record_id, record)])

    def peek_batch(self, limit):
        first = self.conn.execute("SELECT cart_id FROM queue ORDER BY seq LIMIT 1").fetchone()
        if first is None:
            return []
        rows = self.conn.execute(
            "SELECT seq, cart_id, record_id, payload FROM queue WHERE cart_id = ? ORDER BY seq LIMIT ?",
            (first[0], limit),
        ).fetchall()
        return [{"seq": s, "cart_id": c, "record_id": r, "record": json.loads(p)} for s, c, r, p in rows]

    def ack(self, seqs):
        self.conn.execute("BEGIN IMMEDIATE")
        self.conn.executemany("DELETE FROM queue WHERE seq = ?", [(s,) for s in seqs])
        self.conn.execute("COMMIT")

    def reject(self, row, http_status, error):
        self.conn.execute("BEGIN IMMEDIATE")
        self.conn.execute(
            "INSERT OR REPLACE INTO rejected (seq, cart_id, record_id, payload, http_status, error, rejected_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (row["seq"], row["cart_id"], row["record_id"], json.dumps(row["record"]), http_status, error, time.time()),
        )
        self.conn.execute("DELETE FROM queue WHERE seq = ?", (row["seq"],))
        self.conn.execute("COMMIT")

    def pending_record_ids(self, cart_id=None):
        if cart_id is None:
            rows = self.conn.execute("SELECT record_id FROM queue ORDER BY seq").fetchall()
        else:
            rows = self.conn.execute("SELECT record_id FROM queue WHERE cart_id = ? ORDER BY seq", (cart_id,)).fetchall()
        return [r[0] for r in rows]

    def _rollback(self):
        try:
            self.conn.execute("ROLLBACK")
        except sqlite3.OperationalError:
            pass
