import copy
import ipaddress
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from exercise import FIXTURES, diagnosis, grade, local_uids, recovered


def packet(key):
    return json.loads((FIXTURES / f"{key}-v1.json").read_text())


PATHS = {
    "a": ["pods", "endpoints", "requests", "nodes", "service", "assess", "local", "RB S N E", "place", "both"],
    "b": ["service", "nodes", "endpoints", "requests", "assess", "port", "RB S", "probe", "both"],
}


def play(key, *steps):
    script = Path(__file__).resolve().with_name("exercise.py")
    with tempfile.TemporaryDirectory() as scratch:
        r = subprocess.run([sys.executable, "-IB", str(script)], cwd=scratch, timeout=5, check=True,
                           input="\n".join([key, *steps]) + "\n", text=True, capture_output=True)
    return r.stdout


class PacketReview(unittest.TestCase):
    def test_shared_ticket_ports_client_and_placement(self):
        for key in "ab":
            c = packet(key)
            self.assertEqual(c["ticket"], "The inventory API responds through worker-a, but the external check against worker-b fails.")
            self.assertEqual(c["revision"], 1)
            initial = c["before"]
            svc = initial["service"]
            self.assertEqual(svc["externalTrafficPolicy"], "Local")
            self.assertEqual((svc["port"], svc["targetPort"], svc["nodePort"]), (8080, 8000, 31080))
            nodes = c["nodes"]["addresses"]
            self.assertEqual(set(nodes), {"worker-a", "worker-b"})
            self.assertEqual(len(set(nodes.values())), 2)
            eligible = ipaddress.ip_network(c["nodes"]["nodePortAddresses"][0])
            self.assertTrue(all(ipaddress.ip_address(address) in eligible for address in nodes.values()))
            self.assertNotIn(ipaddress.ip_address(c["clientIP"]), eligible)
            a, b = c["requests"]
            self.assertEqual(a["destinationIP"], nodes["worker-a"])
            self.assertEqual(b["destinationIP"], nodes["worker-b"])
            self.assertEqual((a["destinationPort"],b["destinationPort"]), (31080,31080 if key=="a" else 8080))
            self.assertEqual(a["response"]["status"],200)
            self.assertIn(a["response"]["body"]["podUID"],local_uids(initial,"worker-a"))
            self.assertEqual(b["response"]["outcome"],"timeout")
            self.assertEqual({r["clientIP"] for r in c["requests"]+c["rechecks"]},{c["clientIP"]})
            self.assertEqual(len(local_uids(initial,"worker-b")),0 if key=="a" else 1)
            self.assertTrue(all(not ep["conditions"]["terminating"] for phase in ("before","after")
                                for ep in c[phase]["slice"]["endpoints"]))
            self.assertTrue(recovered(c))

    def test_endpoint_eligibility_is_node_and_uid_scoped(self):
        original = packet("b")["before"]
        for field, value in [("nodeName","worker-a"),("address","10.0.0.99"),("targetRef",{"kind":"Pod","uid":"stale"}),
                             ("conditions",{"ready":False,"terminating":False}),("conditions",{"ready":True,"terminating":True})]:
            state = copy.deepcopy(original)
            state["slice"]["endpoints"][1][field] = value
            self.assertEqual(local_uids(state,"worker-b"),set())
        state = copy.deepcopy(original)
        state["slice"]["serviceUID"] = "wrong"
        self.assertFalse(local_uids(state,"worker-b"))

    def test_two_exact_external_responses_required(self):
        for case in "ab":
            for field, value in [("destinationPort",8080),("destinationPort",8000),("destinationIP","192.0.2.11"),
                                 ("clientIP","10.42.3.7"),("method","POST"),("path","/health"),("at","2026-01-01T00:00:00Z")]:
                with self.subTest(case=case,field=field):
                    c = packet(case)
                    c["rechecks"][1][field] = value
                    self.assertFalse(recovered(c))
            c = packet(case)
            c["rechecks"].pop()
            self.assertFalse(recovered(c))

    def test_response_must_identify_local_ready_inventory_backend(self):
        for change in ("remote", "foreign", "health", "http", "policy", "unready", "targetPort"):
            with self.subTest(change=change):
                c = packet("b")
                response = c["rechecks"][1]["response"]
                if change == "remote":
                    response["body"] = c["rechecks"][0]["response"]["body"].copy()
                elif change == "foreign":
                    response["body"]["podUID"] = "same-name-old-pod"
                elif change == "health":
                    response["body"]["application"] = "diagnostics"
                elif change == "http":
                    response["status"] = 503
                elif change == "policy":
                    c["after"]["service"]["externalTrafficPolicy"] = "Cluster"
                elif change == "unready":
                    c["after"]["pods"][1]["ready"] = False
                else:
                    c["after"]["slice"]["port"] = 8080
                self.assertFalse(recovered(c))

    def test_placement_adds_replica_probe_preserves_original_uids(self):
        for case in "ab":
            c = packet(case)
            a, b = c["after"]["pods"]
            self.assertIn(a,c["before"]["pods"])
            self.assertEqual(b in c["before"]["pods"],case=="b")
            c["after"]["pods"][1]["uid"] = "replacement"
            c["after"]["slice"]["endpoints"][1]["targetRef"]["uid"] = "replacement"
            c["rechecks"][1]["response"]["body"]["podUID"] = "replacement"
            self.assertEqual(recovered(c),case=="a")
        c = packet("a")
        c["after"]["deployment"]["replicas"] = 1
        self.assertFalse(recovered(c))
        c = packet("b")
        c["after"]["pods"].reverse()
        c["after"]["slice"]["endpoints"].reverse()
        self.assertTrue(recovered(c))


class LearnerFlow(unittest.TestCase):
    def test_both_paths_and_card_revisits(self):
        for key, steps in PATHS.items():
            out = play(key, "requests", *steps)
            self.assertGreaterEqual(out.count("[snapshot exercise] External client request transcripts"),2)
            self.assertIn("Recovery verified in both external request snapshots",out)
            self.assertIn("worker-a 192.0.2.11:31080 → inventory HTTP 200 from original",out)
            identity = "new" if key=="a" else "original"
            self.assertIn("worker-b 192.0.2.12:31080 → inventory HTTP 200 from "+identity,out)

    def test_defer_from_ticket_and_from_timeout(self):
        for prefix in ([],["requests"]):
            out = play("b",*prefix,"assess","unknown","service",*PATHS["b"])
            self.assertIn("Diagnosis deferred",out)
            self.assertIn("Recovery verified",out)

    def test_swapping_repairs_and_switching_policy(self):
        for key in "ab":
            for repair in (("probe" if key=="a" else "place"),"cluster","target"):
                steps = PATHS[key][:-2] + [repair,"q"]
                out = play(key,*steps)
                self.assertIn("First mismatch — correct",out)
                self.assertIn("Cited records — correct",out)
                self.assertIn("Smallest repair — revisit",out)
                self.assertNotIn("Synthetic follow-up",out)
                if repair == "cluster":
                    self.assertIn("The ticket requires externalTrafficPolicy: Local",out)

    def test_ports_and_remote_endpoint_misdiagnosis(self):
        for key, wrong in [("a","port"),("a","remote"),("a","target"),("b","target"),("b","local")]:
            c = packet(key)
            _, effective, refs, _ = diagnosis(c)
            scores = grade(c,refs,wrong,refs,effective)
            self.assertEqual([s[1] for s in scores],[False,True,True])

    def test_evidence_must_be_decisive_and_inspected(self):
        out = play("a","requests","assess","local","RB","place","q")
        self.assertIn("Cited records — revisit",out)
        self.assertIn("Smallest repair — correct",out)
        out = play("b","requests","assess","port","RB S","probe","q")
        self.assertIn("Open each record you cite",out)
        self.assertNotIn("Synthetic follow-up",out)

    def test_one_node_or_endpoint_list_alone_cannot_reveal_followup(self):
        for key in "ab":
            for weak in ("a","slice","internal"):
                out = play(key,*PATHS[key][:-1],weak,"q")
                self.assertIn("Revisit the proof",out)
                self.assertNotIn("Synthetic follow-up",out)


if __name__ == "__main__":
    unittest.main()
