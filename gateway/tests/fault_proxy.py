# Seed S = 9152
import json
import socket
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class DropAckProxy:
    def __init__(self, backend_url, drop_first):
        self.backend_url = backend_url.rstrip("/")
        self.remaining_drops = drop_first
        self.lock = threading.Lock()
        self.forwarded = 0
        self.dropped = 0
        self.duplicates_reported = 0
        self.inserted_reported = 0
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                request = urllib.request.Request(
                    proxy.backend_url + self.path, data=body,
                    headers={"Content-Type": self.headers.get("Content-Type", "application/json")}, method="POST")
                try:
                    with urllib.request.urlopen(request, timeout=30) as response:
                        status, payload = response.status, response.read()
                except urllib.error.HTTPError as exc:
                    status, payload = exc.code, exc.read()
                with proxy.lock:
                    proxy.forwarded += 1
                    if status == 200:
                        data = json.loads(payload)
                        proxy.duplicates_reported += data.get("duplicates", 0)
                        proxy.inserted_reported += data.get("inserted", 0)
                    drop = proxy.remaining_drops > 0 and status == 200
                    if drop:
                        proxy.remaining_drops -= 1
                        proxy.dropped += 1
                if drop:
                    self.close_connection = True
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
