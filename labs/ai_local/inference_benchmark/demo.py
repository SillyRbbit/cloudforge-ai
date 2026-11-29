"""Invocation-owned loopback simulator for the streaming benchmark."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from time import sleep

from .client import Endpoint

DEMO_MODEL = "scripted-demo"
SCRIPT = (
    (0, {"response": "", "done": False}),
    (0.035, {"response": "Fictional", "done": False}),
    (0.035, {"response": " recording booth", "done": False}),
    (0.035, {"response": " example.", "done": True}),
)


class LocalServer(ThreadingHTTPServer):
    daemon_threads = False

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(2)
        return connection, address


class DemoHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if self.path != "/api/generate" or not 0 < size <= 4096:
            self.send_error(400)
            return
        try:
            self.rfile.read(size)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            for delay, frame in SCRIPT:
                sleep(delay)
                self.wfile.write(json.dumps(frame).encode("utf-8") + b"\n")
                self.wfile.flush()
        except OSError:
            pass  # The invocation may close a timed-out connection.


@contextmanager
def serve(handler=DemoHandler):
    with LocalServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield Endpoint(*server.server_address)
        finally:
            server.shutdown()
            thread.join()
