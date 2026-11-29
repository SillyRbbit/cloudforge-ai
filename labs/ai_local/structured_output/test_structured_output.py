import contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import threading
import unittest

from labs.ai_local.structured_output.__main__ import CONDITIONS, fixture, main
from labs.ai_local.structured_output.ticket import Observation, SCHEMA, evaluate, schema_errors


class ScoringTests(unittest.TestCase):
    expected = {"booth_id": "B-21", "symptom": "hum", "ticket_id": None}

    def test_schema_rejections_still_parse(self):
        invalid = [
            {"booth_id": "B-21", "symptom": "hum"},
            dict(self.expected, extra=None),
            dict(self.expected, symptom="noise"),
            dict(self.expected, booth_id=21),
            dict(self.expected, ticket_id="T-1234"),
            [], None,
        ]
        for value in invalid:
            with self.subTest(value=value):
                score = evaluate(Observation(raw=json.dumps(value)), self.expected)
                self.assertEqual((score.parsed, score.compliant, score.exact), (True, False, False))

    def test_null_and_factual_mismatches(self):
        for ticket, exact in [(self.expected, True), (dict(self.expected, booth_id="B-12"), False),
                              (dict(self.expected, ticket_id="T-111"), False)]:
            with self.subTest(ticket=ticket):
                score = evaluate(Observation(raw=json.dumps(ticket)), self.expected)
                self.assertEqual((score.parsed, score.compliant, score.exact), (True, True, exact))

    def test_duplicate_is_not_silently_overwritten(self):
        raw = '{"booth_id":"B-12","booth_id":"B-21","symptom":"hum","ticket_id":null}'
        score = evaluate(Observation(raw=raw), self.expected)
        self.assertEqual((score.parsed, score.compliant, score.exact), (True, False, False))
        self.assertIn("duplicate", score.detail)

    def test_invalid_json(self):
        for raw in ["", "NaN", '{"booth_id":', 'Here is the ticket: {}']:
            with self.subTest(raw=raw):
                score = evaluate(Observation(raw=raw), self.expected)
                self.assertEqual((score.parsed, score.compliant, score.exact), (False, False, False))

    def test_scripted_corpus_and_hand_counts(self):
        expected, replay = fixture("expected"), fixture("replay")
        self.assertEqual(expected.keys(), fixture("notes").keys())
        self.assertEqual(tuple(replay), CONDITIONS)
        for condition, totals in zip(CONDITIONS, [(5, 3, 2), (6, 6, 4)]):
            self.assertEqual(replay[condition].keys(), expected.keys())
            scores = []
            for case, ticket in expected.items():
                self.assertEqual(schema_errors(ticket), [])
                scores.append(evaluate(Observation(raw=replay[condition][case]), ticket))
            self.assertEqual(tuple(sum(getattr(s, metric) for s in scores)
                                   for metric in ("parsed", "compliant", "exact")), totals)

    def test_case_view_is_deterministic_and_offline(self):
        outputs = []
        for _ in range(2):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(["--demo", "--case", "corrected-booth"]), 0)
            outputs.append(output.getvalue())
        self.assertEqual(*outputs)
        self.assertIn('"B-12" [mismatch]', outputs[0])
        self.assertIn("exact ticket regressed", outputs[0])


@contextlib.contextmanager
def runtime(reply):
    """Disposable local Ollama stand-in. Record only requests sent to this fixture."""
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_json(self, status, body):
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/unexpected")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            requests.append((self.path, None))
            self.send_json(200, {"models": [{"name": "fixture:1"}]})

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, payload))
            self.send_json(*reply(payload))

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            worker.join(2)


class LocalModeTests(unittest.TestCase):
    def run_case(self, url, model="fixture:1"):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            result = main(["--url", url, "--model", model, "--case", "corrected-booth"])
        return result, out.getvalue() + err.getvalue()

    def test_only_format_changes_on_wire(self):
        expected = fixture("expected")["corrected-booth"]
        def reply(payload):
            answer = dict(expected, booth_id="B-12") if "format" in payload else expected
            return 200, {"done": True, "response": json.dumps(answer)}

        with runtime(reply) as (url, requests):
            status, report = self.run_case(url)
        self.assertEqual(status, 0)
        self.assertIn("exact ticket regressed", report)
        self.assertEqual([path for path, _ in requests], ["/api/tags", "/api/generate", "/api/generate"])
        plain, formatted = [body for _, body in requests[1:]]
        self.assertNotIn("format", plain)
        self.assertEqual(formatted, dict(plain, format=SCHEMA))
        self.assertIn(fixture("notes")["corrected-booth"], plain["prompt"])
        self.assertIn(json.dumps(SCHEMA), plain["prompt"])
        self.assertEqual(plain["options"], {"seed": 17, "temperature": 0, "num_predict": 128})

    def test_http_and_envelope_failures(self):
        for bad in [(302, {}), (200, {"done": False, "response": "{}"}), (200, "x" * 65536)]:
            with self.subTest(bad_status=bad[0]), runtime(lambda p: bad) as (url, requests):
                status, report = self.run_case(url)
                self.assertEqual(status, 1)
                self.assertIn("runtime failure", report)
                self.assertIn("comparison incomplete", report)
                self.assertRegex(report, r"schema format\s+0/1\s+0/1\s+0/1\s+1/1")
                self.assertEqual(len(requests), 3)

    def test_missing_model_stops_before_generation(self):
        with runtime(None) as (url, requests):
            status, report = self.run_case(url, "absent:1")
        self.assertEqual(status, 1)
        self.assertIn("not found", report)
        self.assertEqual(requests, [("/api/tags", None)])

    def test_non_loopback_stops_before_inventory(self):
        status, report = self.run_case("http://192.0.2.1")
        self.assertEqual(status, 1)
        self.assertIn("loopback", report)
