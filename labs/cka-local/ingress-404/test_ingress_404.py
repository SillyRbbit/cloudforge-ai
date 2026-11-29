from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import unittest

from exercise import HOST, PROBES, grade, load_case, proposed_rule, route

CLI = Path(__file__).resolve().with_name("exercise.py")
EXPECTED = ["api", "api", "default", "default"]


def play(*answers):
    return subprocess.run([sys.executable, "-I", "-B", str(CLI)], cwd=CLI.parent.parent,
                          input="\n".join(answers) + "\n", text=True, capture_output=True,
                          check=True, timeout=5).stdout


class FixtureReview(unittest.TestCase):
    def test_common_ticket_and_ambiguous_initial_response(self):
        env, a = load_case("a")
        _, b = load_case("b")
        self.assertEqual(a["ticket"], b["ticket"])
        self.assertEqual(a["ticket"], "GET /api/items on inventory.example.test returns 404, but the inventory Pods are Ready.")
        rule_a = a["ingress"]["spec"]["rules"][0]
        self.assertEqual(proposed_rule(a, "prefix"), proposed_rule(b, "api"))
        self.assertEqual(rule_a["http"]["paths"][0]["pathType"], "Exact")
        for p in (a, b):
            self.assertEqual((env["revision"], p["revision"]), (1, 1))
            self.assertEqual({k: v for k, v in p["http"].items() if k != "requestId"},
                             {"method": "GET", "host": HOST, "path": "/api/items", "body": "Not Found", "status": 404})
            self.assertEqual(p["ingress"]["spec"]["ingressClassName"], env["ingressClass"]["metadata"]["name"])
            self.assertEqual(env["ingressClass"]["spec"]["controller"], env["controller"]["controllerClass"])
            self.assertTrue(env["controller"]["running"])

    def test_service_to_ready_endpoint_mapping(self):
        env, _ = load_case("a")
        svc, endpoints = env["service"], env["endpointSlice"]
        self.assertEqual(endpoints["metadata"]["labels"]["kubernetes.io/service-name"], svc["metadata"]["name"])
        self.assertEqual(endpoints["metadata"]["namespace"], svc["metadata"]["namespace"])
        ports = {p["name"]: (p["port"], p["targetPort"]) for p in svc["spec"]["ports"]}
        self.assertEqual(ports, {"api": (80, 8080), "diagnostics": (81, 9090)})
        self.assertEqual({p["name"]: p["port"] for p in endpoints["ports"]}, {k: v[1] for k, v in ports.items()})
        self.assertEqual(len(endpoints["endpoints"]), 2)
        for e in endpoints["endpoints"]:
            self.assertTrue(e["conditions"]["ready"])
            self.assertEqual(e["targetRef"]["namespace"], svc["metadata"]["namespace"])

    def test_traces_agree_with_routes_and_recorded_http(self):
        for case, source, change in (("a", "default", "prefix"), ("b", "diagnostics", "api")):
            env, p = load_case(case)
            before, after = p["http"], p["followup"]["http"]
            self.assertNotEqual(before["requestId"], after["requestId"])
            self.assertEqual((after["status"], after["body"]), (200, {"items": ["notebook", "pencil"]}))
            edge, = [r for r in p["controllerLog"] if r["requestId"] == before["requestId"]]
            app, = [r for r in p["backendLog"] if r["requestId"] == before["requestId"]]
            for http, c, b, listener, rule in (
                (before, edge, app, source, p["ingress"]["spec"]["rules"][0]),
                (after, p["followup"]["controllerLog"], p["followup"]["backendLog"], "api", proposed_rule(p, change)),
            ):
                for field in ("host", "method", "path", "requestId"):
                    self.assertEqual(c[field], http[field])
                    self.assertEqual(b[field], http[field])
                self.assertEqual(c["upstreamStatus"], http["status"])
                self.assertEqual(b["responseStatus"], http["status"])
                self.assertEqual(c["upstream"], b["localAddress"])
                self.assertEqual(b["listener"], listener)
                self.assertEqual(route(env, rule, http["host"], http["path"]), listener)
                self.assertEqual(c["matchedRule"], None if listener == "default" else "stock/inventory")
                if listener != "default":
                    address, port = c["upstream"].split(":")
                    sl = env["endpointSlice"]
                    self.assertIn(address, [e["addresses"][0] for e in sl["endpoints"] if e["conditions"]["ready"]])
                    self.assertIn((listener, int(port)), [(s["name"], s["port"]) for s in sl["ports"]])


class Decisions(unittest.TestCase):
    def test_all_repairs_and_boundaries(self):
        outcomes = {
            "a": {"prefix": EXPECTED, "api": ["api","default","default","default"],
                  "target": ["unresolved","default","default","default"], "catchall": ["api"]*4},
            "b": {"prefix": ["diagnostics","diagnostics","default","default"], "api": EXPECTED,
                  "target": ["unresolved","unresolved","default","default"], "catchall": ["api"]*4},
        }
        for case, changes in outcomes.items():
            env, packet = load_case(case)
            original = deepcopy(packet)
            for action, wanted in changes.items():
                with self.subTest(case=case, action=action):
                    rule = proposed_rule(packet, action)
                    self.assertEqual([route(env, rule, h, p) for h, p in PROBES], wanted)
                    edge = next(r for r in packet["controllerLog"] if r["requestId"] == packet["http"]["requestId"])
                    app = next(r for r in packet["backendLog"] if r["requestId"] == packet["http"]["requestId"])
                    scores, actual = grade(env, packet, app["listener"], edge, app, action)
                    self.assertEqual(actual, wanted)
                    self.assertEqual([x[1] for x in scores], [True, True, wanted == EXPECTED])
                    self.assertEqual(packet, original)

    def test_prefix_elements_and_numeric_service_port(self):
        env, packet = load_case("a")
        rule = proposed_rule(packet, "prefix")
        rule["http"]["paths"][0]["backend"]["service"]["port"] = {"number": 80}
        for path in ("/api", "/api/", "/api/items"):
            self.assertEqual(route(env, rule, HOST, path), "api")
        for path in ("/apiv2", "/API/items", "/"):
            self.assertEqual(route(env, rule, HOST, path), "default")

    def test_wrong_request_id_does_not_prove_the_responder(self):
        env, packet = load_case("a")
        noise, edge = packet["controllerLog"]
        app, other = packet["backendLog"]
        for selected in ((noise, other), (edge, other), (noise, app)):
            scores, _ = grade(env, packet, "default", *selected, "prefix")
            self.assertEqual([s[1] for s in scores], [True, False, True])
        scores, _ = grade(env, packet, "api", edge, app, "prefix")
        self.assertEqual([s[1] for s in scores], [False, True, True])


class LearnerFlow(unittest.TestCase):
    def test_cards_in_any_order_and_exact_path_repair(self):
        out = play("a","backend","slice","service","http","controller","ingress","http",
                   "answer","default","2","1","prefix",*EXPECTED)
        self.assertEqual(out.count("| Original HTTP exchange"), 2)
        self.assertEqual(out.count("| correct |"), 7)
        self.assertIn('"notebook"', out.split("synthetic follow-up")[1])

    def test_wrong_prefix_prediction_and_correct_port_repair(self):
        out = play("b","answer","diagnostics","1","2","api","api","api","api","default","retry",
                   "answer","diagnostics","1","2","api",*EXPECTED)
        self.assertIn("/apiv2 | revisit | predicted api, routes to default", out)
        self.assertEqual(out.count("synthetic follow-up"), 1)
        self.assertIn("req-619-retry", out.split("synthetic follow-up")[1])

    def test_predictions_use_ineffective_proposal_and_gate_followup(self):
        answers = ("b","answer","diagnostics","1","2","catchall")
        for tail in (("api",)*3, ("api",)*4 + ("end",)):
            out = play(*answers,*tail)
            self.assertNotIn("req-619-retry", out)
            if len(tail) > 3:
                self.assertIn("Repair | revisit", out)
                self.assertIn("other.example.test/api/items | correct | predicted api, routes to api", out)


if __name__ == "__main__":
    unittest.main()
