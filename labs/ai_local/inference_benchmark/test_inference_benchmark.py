from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler
from io import StringIO
import json
from threading import Barrier, Lock
from time import sleep
import unittest
from unittest.mock import patch

from labs.ai_local.inference_benchmark import __main__
from labs.ai_local.inference_benchmark.client import RequestFailure, generate, loopback_endpoint, require_installed_model
from labs.ai_local.inference_benchmark.demo import serve

PROMPT = {"id": "test", "text": "Write a fictional booth name."}
DONE = b'{"response":"fictional","done":true}\n'


def scripted(rows=(), status=200, headers=(), observe=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            self.send()

        def do_POST(self):
            self.send()

        def send(self):
            try:
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                if observe is not None:
                    observe(self.path, body)
                self.send_response(status)
                for header, value in headers:
                    self.send_header(header, value)
                self.end_headers()
                for delay, data in rows:
                    sleep(delay)
                    self.wfile.write(data)
                    self.wfile.flush()
            except OSError:
                pass

    return Handler


def request(endpoint, prompt=PROMPT, timeout=1):
    return generate(endpoint, "fictional:latest", prompt, {"num_predict": 32}, timeout)


class InferenceBenchmarkTests(unittest.TestCase):
    def test_valid_stream_times_first_nonempty_text_and_counts_runtime_tokens(self):
        rows = (
            (0, b'{"response":"","thinking":"hidden","done":false}\n'),
            (0.025, b'{"response":"test","done":false}\n'),
            (0.025, b'{"response":"","done":true,"eval_count":4}\n'),
        )
        sent = []
        with serve(scripted(rows, observe=lambda path, body: sent.append((path, json.loads(body))))) as endpoint:
            result = request(endpoint)
        self.assertEqual(result["status"], "success")
        self.assertGreaterEqual(result["first_text_ms"], 20)
        self.assertGreater(result["elapsed_ms"], result["first_text_ms"])
        self.assertEqual(result["generated_tokens"], 4)
        self.assertEqual(sent, [("/api/generate", {"model": "fictional:latest", "prompt": PROMPT["text"],
                                                 "stream": True, "options": {"num_predict": 32}})])

    def test_missing_token_count_and_empty_text_are_distinct(self):
        for stream, expected in ((DONE, "success"),
                                 (b'{"response":"","done":true,"eval_count":2}\n', "empty_response")):
            with self.subTest(status=expected), serve(scripted([(0, stream)])) as endpoint:
                result = request(endpoint)
            self.assertEqual(result["status"], expected)
            self.assertIsNone(result["generated_tokens"])

    def test_malformed_and_truncated_streams_are_failures(self):
        for stream, status in [
            (b'{bad}\n', "malformed_stream"),
            (b'{"response":"x","done":"true"}\n', "malformed_stream"),
            (b'{"response":"x","done":false}\n', "incomplete_stream"),
            (DONE.rstrip(b"\n"), "incomplete_stream"),
            (b'{"error":"simulated"}\n', "stream_error"),
        ]:
            with self.subTest(status=status, stream=stream), serve(scripted([(0, stream)])) as endpoint:
                result = request(endpoint)
            self.assertEqual(result["status"], status)
            self.assertIsNone(result["generated_tokens"])

    def test_http_chunk_boundaries_can_split_an_ndjson_frame(self):
        def chunk(data):
            return f"{len(data):x}\r\n".encode() + data + b"\r\n"

        headers = [("Transfer-Encoding", "chunked")]
        encoded = chunk(DONE[:8]) + chunk(DONE[8:]) + b"0\r\n\r\n"
        with serve(scripted([(0, encoded)], headers=headers)) as endpoint:
            self.assertEqual(request(endpoint)["status"], "success")
        with serve(scripted([(0, b"40\r\ntruncated")], headers=headers)) as endpoint:
            self.assertEqual(request(endpoint)["status"], "incomplete_stream")

    def test_excessive_json_depth(self):
        nested = b"[" * 3000 + b"0" + b"]" * 3000 + b"\n"
        with serve(scripted([(0, nested)])) as endpoint:
            self.assertEqual(request(endpoint)["status"], "malformed_stream")
            with self.assertRaisesRegex(ValueError, "inventory"):
                require_installed_model(endpoint, "fictional:latest", 1)

    def test_deadline_cuts_off_trickling_stream(self):
        text = b'{"response":"x","done":false}\n'
        rows = [(0, text), *[(0.04, text)] * 14, (0.04, DONE)]
        with serve(scripted(rows)) as endpoint:
            result = request(endpoint, timeout=0.13)
        self.assertEqual(result["status"], "timeout")
        self.assertIsNotNone(result["first_text_ms"])
        self.assertLess(result["first_text_ms"], result["elapsed_ms"])
        self.assertLess(result["elapsed_ms"], 450)

    def test_loopback_and_redirect_boundary(self):
        for address in ("http://127.0.0.1:11434", "http://[::1]:11434/"):
            with self.subTest(address=address):
                self.assertEqual(loopback_endpoint(address).port, 11434)
        for address in ("http://localhost:11434", "https://127.0.0.1", "http://127.0.0.1.example",
                        "http://127.0.0.1:99999", "http://127.0.0.1:0", "http://user@127.0.0.1",
                        "http://127.0.0.1/foo", "http://192.0.2.2", "http://127.0.0.1?",
                        "http://[::1]extra", "http://127.0.0.1:"):
            with self.subTest(address=address), self.assertRaisesRegex(ValueError, "loopback"):
                loopback_endpoint(address)
        requests = []
        with serve(scripted(status=302, headers=[("Location", "http://127.0.0.1/follow")],
                            observe=lambda path, _: requests.append(path))) as endpoint:
            self.assertEqual(request(endpoint)["status"], "redirect")
            with self.assertRaises(RequestFailure) as error:
                require_installed_model(endpoint, "fictional:latest", 1)
            self.assertEqual(error.exception.status, "redirect")
        self.assertEqual(requests, ["/api/generate", "/api/tags"])

    def test_require_exact_local_model_excludes_remote_entries(self):
        rows = [
            {"name": "fictional:latest", "model": "fictional:latest"},
            {"name": "alias:latest", "remote_host": "synthetic remote"},
            {"name": "upstream:latest", "remote_model": "synthetic remote"},
        ]
        requests = []
        with serve(scripted([(0, json.dumps({"models": rows}).encode())],
                            observe=lambda path, _: requests.append(path))) as endpoint:
            require_installed_model(endpoint, "fictional:latest", 1)
            for name in ("fictional", "alias:latest", "upstream:latest", "fictional:cloud", "fictional:8b-cloud"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    require_installed_model(endpoint, name, 1)
        self.assertEqual(requests, ["/api/tags"] * 4)

    def test_phase_limits_concurrency_and_reports_throughput(self):
        prompts = [{**PROMPT, "id": str(n)} for n in range(4)]
        for concurrency in (1, 2):
            with self.subTest(concurrency=concurrency):
                barrier = Barrier(2, timeout=1) if concurrency == 2 else None
                lock = Lock()
                state = {"active": 0, "peak": 0}

                def observe(path, body):
                    with lock:
                        state["active"] += 1
                        state["peak"] = max(state["peak"], state["active"])
                    if barrier is not None:
                        barrier.wait()
                    with lock:
                        state["active"] -= 1

                with serve(scripted([(0, DONE)], observe=observe)) as endpoint:
                    result = __main__.phase(lambda prompt: request(endpoint, prompt), prompts, concurrency)
                self.assertEqual(state["peak"], concurrency)
                self.assertEqual(result["successes"], 4)
                self.assertEqual(result["failures"], 0)
                self.assertEqual(result["median_sample_size"], 4)
                self.assertEqual([row["prompt_id"] for row in result["results"]], ["0", "1", "2", "3"])
                self.assertAlmostEqual(result["successful_requests_per_second"],
                                       4000 / result["wall_ms"], delta=2)

    def test_phase_failures_do_not_enter_success_medians(self):
        prompts = [PROMPT, {**PROMPT, "id": "failure"}]
        good = {"prompt_id": "test", "status": "success", "first_text_ms": 7.0, "elapsed_ms": 11.0}
        bad = {"prompt_id": "failure", "status": "incomplete_stream", "first_text_ms": 50.0, "elapsed_ms": 110.0}
        result = __main__.phase(lambda prompt: good if prompt["id"] == "test" else bad, prompts, 2)
        self.assertEqual((result["successes"], result["failures"], result["median_sample_size"]), (1, 1, 1))
        self.assertEqual((result["median_first_text_ms"], result["median_elapsed_ms"]), (7.0, 11.0))

    def test_demo_closes_its_socket_on_success_and_warmup_failure(self):
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(__main__.main(["--demo", "--json"]), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["evidence"], "simulator measurements")
        self.assertEqual([entry["requests"] for entry in result["phases"]], [4, 4])
        endpoint = loopback_endpoint(result["configuration"]["endpoint"])
        self.assertEqual(request(endpoint)["status"], "connection_error")

        out = StringIO()
        with patch.object(__main__, "serve", lambda: serve(scripted([(0, b'broken\n')]))), redirect_stdout(out):
            self.assertEqual(__main__.main(["--demo", "--json"]), 1)
        result = json.loads(out.getvalue())
        self.assertEqual(result["warmup"]["status"], "malformed_stream")
        self.assertEqual(result["phases"], [])
        endpoint = loopback_endpoint(result["configuration"]["endpoint"])
        self.assertEqual(request(endpoint)["status"], "connection_error")
