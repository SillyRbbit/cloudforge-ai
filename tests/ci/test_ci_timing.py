"""Synthetic GitHub snapshots. Every offset is seconds after the fixture's origin."""
from datetime import datetime, timedelta, timezone
import unittest

from scripts.ci_timing import SHARDS, WORKFLOW, latest_run, load_attempt, pages, report

ORIGIN = datetime(2026, 1, 1, tzinfo=timezone.utc)


def stamp(offset):
    return None if offset is None else (ORIGIN + timedelta(seconds=offset)).isoformat()


def run(**changes):
    return dict({"id": 31, "run_attempt": 1, "path": WORKFLOW, "event": "pull_request",
                 "head_sha": "abc", "head_branch": "topic", "head_repository": {"full_name": "org/repo"},
                 "pull_requests": [], "created_at": stamp(0), "run_started_at": stamp(0),
                 "updated_at": stamp(100), "status": "completed", "conclusion": "success",
                 "html_url": "https://example.test/31"}, **changes)


def job(name, created=0, started=5, ended=40, status="completed", conclusion="success", runner=1):
    return dict(name=name, created_at=stamp(created), started_at=stamp(started), completed_at=stamp(ended),
                status=status, conclusion=conclusion, runner_id=runner)


def snapshot(jobs, **changes):
    data = report(run(**changes), jobs, ORIGIN + timedelta(seconds=90))
    return data, {j["name"]: j for j in data["jobs"]}


class Timing(unittest.TestCase):
    def setUp(self):
        self.plan = job("post-merge", ended=1, started=0, conclusion="skipped", runner=None)
        self.shards = [job(name, ended=40 + n) for n, name in enumerate(SHARDS)]

    def test_full_gate_wait_excludes_dependencies_and_ignores_parallel_verify(self):
        data, rows = snapshot([self.plan, job("verify", ended=99), *self.shards,
                               job("browser", started=85, ended=91)])
        self.assertEqual(data["elapsed_seconds"], 100)
        self.assertEqual(rows["browser"]["inferred_wait_seconds"], 42)
        self.assertEqual(rows["browser"]["execution_seconds"], 6)
        self.assertIsNone(rows["post-merge"]["started_at"])

    def test_active_gate_before_and_after_last_shard(self):
        queued = job("browser", created=10, started=10, ended=None, status="queued", conclusion=None, runner=0)
        working = job(SHARDS[-1], started=55, ended=None, status="in_progress", conclusion=None)
        active = dict(status="in_progress", conclusion=None)
        data, rows = snapshot([self.plan, *self.shards[:-1], working], **active)
        self.assertEqual(rows["browser"]["note"], "waiting on " + SHARDS[-1])
        self.assertEqual(rows[SHARDS[-1]]["execution_seconds"], 35)
        self.assertEqual(data["elapsed_seconds"], 90)
        _, rows = snapshot([self.plan, *self.shards, queued], **active)
        self.assertEqual(rows["browser"]["note"], "eligible and queued")
        self.assertEqual(rows["browser"]["inferred_wait_seconds"], 47)
        self.assertIsNone(rows["browser"]["started_at"])
        self.assertIsNone(rows["browser"]["execution_seconds"])

    def test_smoke_on_push_and_skipped_verification(self):
        data, rows = snapshot([job("post-merge", ended=20), job("verify", conclusion="skipped"),
                               job("browser smoke", created=25, started=35, ended=60),
                               job("browser", started=80, ended=82)], event="push")
        self.assertEqual(data["mode"], "smoke")
        self.assertEqual(set(rows), {"post-merge", "verify", "browser smoke", "browser"})
        self.assertEqual(rows["browser smoke"]["inferred_wait_seconds"], 10)
        self.assertEqual(rows["browser"]["inferred_wait_seconds"], 20)
        self.assertIsNone(rows["verify"]["execution_seconds"])
        data, _ = snapshot([job("post-merge", status="in_progress", ended=None)], event="push")
        self.assertEqual(data["mode"], "undetermined")

    def test_cancelled_before_assignment_and_failed_or_cancelled_after_start(self):
        for result in ["failure", "cancelled"]:
            with self.subTest(result=result):
                data, rows = snapshot([self.plan, job("verify", conclusion=result),
                                       job(SHARDS[1], conclusion="cancelled", runner=0)], conclusion=result)
                self.assertEqual(data["conclusion"], result)
                self.assertEqual(rows["verify"]["execution_seconds"], 35)
                self.assertIsNone(rows[SHARDS[1]]["execution_seconds"])
                self.assertIsNone(rows[SHARDS[1]]["inferred_wait_seconds"])

    def test_missing_or_invalid_timestamps_and_partial_attempt(self):
        for value in [None, "malformed", "0001-01-01T00:00:00Z"]:
            with self.subTest(value=value):
                missing = {**self.shards[0], "completed_at": value}
                data, rows = snapshot([self.plan, missing, *self.shards[1:], job("browser")], updated_at=value)
                self.assertIsNone(rows["browser"]["inferred_wait_seconds"])
                self.assertIsNone(rows[SHARDS[0]]["execution_seconds"])
                self.assertIsNone(data["elapsed_seconds"])
        data, rows = snapshot([job("browser", started=95, ended=98)], run_attempt=2, run_started_at=stamp(91))
        self.assertEqual(data["elapsed_seconds"], 9)
        self.assertIsNone(rows["browser"]["inferred_wait_seconds"])
        self.assertEqual(rows["verify"]["status"], "unreported")
        self.assertIsNone(snapshot([], run_attempt=2)[0]["elapsed_seconds"])

    def test_attempt_specific_pages_ignore_prior_attempts(self):
        selected = run(run_attempt=2)
        calls = []
        def api(path):
            calls.append(path)
            if path.endswith("/attempts/2"):
                return selected
            current = [{"id": i, "run_attempt": 2} for i in range(100)]
            items = current if path.endswith("page=1") else [{"id": 101, "run_attempt": 1}, {"id": 102, "run_attempt": 2}]
            return {"total_count": 102, "jobs": items}
        _, jobs = load_attempt(api, None, 31, 2)
        self.assertEqual(len(jobs), 101)
        self.assertEqual(jobs[-1]["id"], 102)
        self.assertTrue(all("/attempts/2" in call for call in calls))

    def test_latest_matching_head_even_while_queued(self):
        candidate = run(status="queued", conclusion=None)
        foreign = [run(head_sha="other"), run(head_branch="other"), run(pull_requests=[{"number": 2}]),
                   run(head_repository={"full_name": "fork/repo"})]
        def api(path):
            if path == "pulls/1":
                return {"head": {"sha": "abc", "ref": "topic", "repo": {"full_name": "org/repo"}}}
            self.assertIn("head_sha=abc", path)
            return {"workflow_runs": [*foreign, candidate, run(id=12)], "total_count": 6}
        self.assertEqual(latest_run(api, 1), candidate)

    def test_incomplete_page(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            list(pages(lambda _: {"total_count": 101, "jobs": []}, "jobs", "jobs"))
