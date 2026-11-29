"""Synthetic runner inventories and attempt-scoped GitHub job receipts."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import subprocess
import unittest
from urllib.parse import parse_qs, urlsplit

from scripts import runner_queue as queue
from scripts.ci_timing import SHARDS, WORKFLOW


NOW = datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc)


def run(event="pull_request", **changes):
    return dict(dict(id=12, run_attempt=1, event=event, head_branch="main" if event == "push" else "topic",
                     head_sha="a" * 40, path=WORKFLOW, html_url="https://example.test/runs/12",
                     status="queued", pull_requests=[]), **changes)


def job(name, status="queued", **changes):
    return dict(dict(id=1, name=name, status=status, labels=["Linux", "X64"],
                     created_at="2026-01-01T00:00:05Z",
                     completed_at="2026-01-01T00:00:20Z" if status == "completed" else None), **changes)


def runner(number, name, labels, status="online", busy=False):
    return dict(id=number, name=name, status=status, busy=busy, labels=[{"name": s} for s in labels])


class RunnerQueue(unittest.TestCase):
    def test_labels_and_runner_job_receipts(self):
        inventory = [runner(1, "vps", ["linux", "x64"], busy=True), runner(2, "mac", ["macOS", "arm64"]),
                     runner(3, "offline", ["linux", "arm64"], status="offline"),
                     runner(4, "other", ["linux"], busy=True)]
        receipts = [job("verify", "in_progress", id=10, runner_name="vps", runner_id=1),
                    job(SHARDS[0], id=11), job(SHARDS[1], id=13, labels=["linux", "arm64"]),
                    job(SHARDS[2], id=14, labels=[]),
                    job(SHARDS[3], "completed", id=15, runner_name="other")]
        report = queue.report([(run(), receipts)], inventory, NOW)
        machines = {r["name"]: r for r in report["runners"]}
        self.assertEqual(machines["vps"]["job"], dict(name="verify", id=10, run_id=12, attempt=1))
        self.assertIsNone(machines["other"]["job"])
        jobs = {j["name"]: j for j in report["runs"][0]["jobs"]}
        self.assertEqual(jobs[SHARDS[0]]["online_label_matches"], ["vps"])
        self.assertEqual(jobs[SHARDS[1]]["online_label_matches"], [])
        self.assertIsNone(jobs[SHARDS[2]]["online_label_matches"])
        self.assertIsNone(jobs[SHARDS[0]]["runner_group"])
        self.assertEqual(report["dispatch_access"], "unknown")
        stream = StringIO()
        with redirect_stdout(stream):
            queue.display(report)
        self.assertIn("busy; job unknown", stream.getvalue())

    def test_running_job_requires_named_nonconflicting_receipt(self):
        inventory = [runner(1, "vps", ["linux"], busy=True)]
        for receipt in (job("verify", "in_progress", runner_id=1),
                        job("verify", "in_progress", runner_name="vps", runner_id=2)):
            with self.subTest(receipt=receipt):
                data = queue.report([(run(), [receipt])], inventory, NOW)
                self.assertIsNone(data["runners"][0]["job"])

    def test_full_gate_timing(self):
        receipts = [job("post-merge", "completed"), *[job(s, "completed") for s in SHARDS[:-1]]]
        def gate(extra):
            return queue.report([(run(), receipts + extra)], [], NOW)["runs"][0]["jobs"][-1]

        blocked = gate([job(SHARDS[-1], "in_progress")])
        self.assertEqual(blocked["status"], "unreported")
        self.assertIn("waiting on " + SHARDS[-1], blocked["note"])
        self.assertIsNone(blocked["inferred_wait_seconds"])
        ready = gate([job(SHARDS[-1], "completed"), job("browser")])
        self.assertEqual(ready["note"], "eligible and queued")
        self.assertEqual(ready["inferred_wait_seconds"], 40)
        partial = gate([job("browser")])
        self.assertIn("unreported prerequisites: " + SHARDS[-1], partial["note"])
        self.assertIsNone(partial["inferred_wait_seconds"])

    def test_smoke_wait_and_missing_timestamp(self):
        receipts = [job("post-merge", "completed"), job("browser smoke", "in_progress"), job("browser")]
        def gate():
            return queue.report([(run("push"), receipts)], [], NOW)["runs"][0]["jobs"][-1]
        self.assertEqual(gate()["note"], "waiting on browser smoke")
        receipts[1]["status"] = "completed"
        self.assertEqual(gate()["note"], "eligible and queued")
        self.assertIsNone(gate()["inferred_wait_seconds"])

    def test_collection_pagination_permissions_and_reruns(self):
        paths = []
        def api(path):
            self.assertNotIn(path, paths)
            paths.append(path)
            query = parse_qs(urlsplit(path).query)
            page = int(query["page"][0])
            if path.startswith("actions/runners?"):
                raise subprocess.CalledProcessError(1, ["gh", "api"], stderr="HTTP 403")
            if path.startswith("actions/workflows/ci.yml/runs?"):
                status = query["status"][0]
                items = [run(status=status)] if status == "queued" else []
                if status == "in_progress":
                    items = [run(status=status, run_attempt=2)]
                return {"workflow_runs": items, "total_count": len(items)}
            self.assertTrue(path.startswith("actions/runs/12/attempts/2/jobs?"))
            old = [job(str(i), "completed", id=i, run_attempt=1) for i in range(100)]
            return {"jobs": old if page == 1 else [job("verify", id=101, run_attempt=2)], "total_count": 101}

        data = queue.collect(api)
        self.assertIsNone(data["runners"])
        current, = data["runs"]
        self.assertEqual(current["attempt"], 2)
        self.assertEqual([j["name"] for j in current["jobs"]], ["verify", "browser"])
        self.assertIsNone(current["jobs"][0]["online_label_matches"])
        self.assertEqual(len(paths), len(queue.ACTIVE) + 3)

    def test_empty_queue(self):
        data = queue.collect(lambda path: {"total_count": 0, "runners": [], "workflow_runs": []})
        self.assertEqual(data["runners"], [])
        self.assertEqual(data["runs"], [])
        self.assertIsNotNone(datetime.fromisoformat(data["observed_at"]).tzinfo)
