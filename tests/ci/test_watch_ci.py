"""Disposable GitHub snapshots and a manual clock for the terminal watcher."""
from contextlib import redirect_stdout
import io
import json
import subprocess
import unittest
from unittest.mock import patch

from scripts.check_pr_ci import MAIN
from scripts.ci_timing import REPO, SHARDS, WORKFLOW
from scripts.watch_ci import Watch, main, wait_for_result
from test_merge_plan import GitHub


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.github = GitHub()
        self.revision = self.github.add(1)
        self.head = self.github.prs[1]["head"]["sha"]
        self.base = self.github.main
        self.run = self.github.runs[self.head][0]
        self.run["head_branch"] = "topic-1"
        self.watch = Watch(self.github, REPO, self.head, 1, self.base)

    def test_quiet_until_workflow_exists_and_completes(self):
        saved = self.github.runs[self.head].pop()
        elapsed = 0
        stdout = io.StringIO()

        def sleep(seconds):
            nonlocal elapsed
            self.assertEqual(stdout.getvalue(), "")
            elapsed += seconds
            if elapsed == 1:
                saved.update(status="queued", conclusion=None)
                self.github.runs[self.head].append(saved)
            if elapsed == 2:
                saved.update(status="in_progress")
            if elapsed == 3:
                saved.update(status="completed", conclusion="success")

        def wait(watch, interval, timeout):
            return wait_for_result(watch, interval, timeout, clock=lambda: elapsed, sleep=sleep)

        with patch("scripts.watch_ci.github_api", side_effect=lambda repo, path: self.github(path)), \
                patch("scripts.watch_ci.wait_for_result", side_effect=wait), redirect_stdout(stdout):
            self.assertEqual(main(["--pr", "1", "--head", self.head, "--base", self.base,
                                   "--poll-seconds", "1"]), 0)
        line, = stdout.getvalue().splitlines()
        result = json.loads(line)
        self.assertEqual(result["event"], "passed")
        self.assertEqual(result["tested_commit"], self.revision)
        self.assertEqual((result["run_id"], result["attempt"]), (1, 2))
        self.assertEqual(self.github.calls[f"git/commits/{self.revision}"], 1)

    def test_pr_head_changes_while_run_is_pending(self):
        self.run.update(status="queued", conclusion=None)
        self.assertIsNone(self.watch.poll())
        self.github.prs[1]["head"]["sha"] = "c" * 40
        result = self.watch.poll()
        self.assertEqual((result["event"], result["pr_head"]), ("head_changed", "c" * 40))

    def test_main_changes_while_waiting_for_a_run(self):
        self.github.runs[self.head].clear()
        self.assertIsNone(self.watch.poll())
        self.github.main = "c" * 40
        result = self.watch.poll()
        self.assertEqual((result["event"], result["live_base"]), ("base_changed", "c" * 40))

    def test_receipt_detects_stale_base_before_workflow_finishes(self):
        self.run.update(status="in_progress", conclusion=None)
        self.github.commits[self.revision]["parents"][0]["sha"] = "b" * 40
        result = self.watch.poll()
        self.assertEqual((result["event"], result["tested_base"]), ("base_changed", "b" * 40))
        self.assertEqual(result["live_base"], self.base)

    def test_receipt_detects_different_tested_head(self):
        self.run.update(status="in_progress", conclusion=None)
        self.github.commits[self.revision]["parents"][1]["sha"] = "b" * 40
        result = self.watch.poll()
        self.assertEqual((result["event"], result["tested_head"]), ("head_changed", "b" * 40))

    def test_failed_and_cancelled_are_terminal(self):
        for conclusion in ("failure", "cancelled", "timed_out", "skipped"):
            with self.subTest(conclusion=conclusion):
                self.run["conclusion"] = conclusion
                result = self.watch.poll()
                self.assertEqual((result["event"], result["conclusion"]), ("failed", conclusion))

    def test_green_workflow_with_skipped_shard_fails(self):
        self.github.jobs[1][-1]["conclusion"] = "skipped"
        self.assertEqual(self.watch.poll()["event"], "failed")

    def test_main_rechecked_after_successful_jobs(self):
        def api(path):
            response = self.github(path)
            if "/jobs?" in path:
                self.github.main = "c" * 40
            return response

        watch = Watch(api, REPO, self.head, 1, self.base)
        self.assertEqual(watch.poll()["event"], "base_changed")
        self.assertEqual(self.github.calls[MAIN], 2)

    def test_rerun_supersedes_an_older_completion(self):
        def api(path):
            response = self.github(path)
            if "/jobs?" in path:
                self.github.runs[self.head][0] = dict(self.run, run_attempt=3, status="in_progress", conclusion=None)
            return response

        watch = Watch(api, REPO, self.head, 1, self.base)
        self.assertIsNone(watch.poll())
        self.assertEqual(watch.details["attempt"], 2)

    def test_access_errors_are_retried_without_progress_output(self):
        failed_reads = 0

        def api(path):
            nonlocal failed_reads
            if path.startswith("pulls/") and failed_reads < 2:
                failed_reads += 1
                raise subprocess.CalledProcessError(1, ["gh", "api"])
            return self.github(path)

        result = wait_for_result(Watch(api, REPO, self.head, 1, self.base), 1, 60, sleep=lambda _: None)
        self.assertEqual(result["event"], "passed")
        self.assertEqual(failed_reads, 2)

    def test_wrong_pr_association_fails_closed(self):
        self.run["pull_requests"] = [{"number": 2}]
        result = wait_for_result(self.watch, 1, 60, sleep=lambda _: None)
        self.assertEqual(result["event"], "unavailable")

    def test_timeout_without_a_run(self):
        self.github.runs[self.head].clear()
        times = iter([0, 2])
        waits = []
        result = wait_for_result(self.watch, 5, 2, clock=lambda: next(times), sleep=waits.append)
        self.assertEqual((result["event"], waits), ("timeout", []))

    def post_merge(self, full):
        merged = "d" * 40
        run = self.run
        run.update(event="push", head_sha=merged, head_branch="main", pull_requests=[], path=WORKFLOW)
        self.github.runs[merged] = [run]
        self.github.main = "f" * 40
        post = dict(name="post-merge", status="completed", conclusion="success")
        if full:
            for job in self.github.jobs[1]:
                if job["name"] in SHARDS:
                    job["steps"][0]["name"] = f"Full {job['name']} at {merged}"
            self.github.jobs[1].append(post)
        else:
            browser = self.github.jobs[1][1]
            step = dict(name="Start the merged app and sign in", status="completed", conclusion="success")
            smoke = dict(name="browser smoke", status="completed", conclusion="success", steps=[step])
            self.github.jobs[1] = [post, browser, smoke]
        return Watch(self.github, REPO, merged)

    def test_post_merge_smoke_and_full_success(self):
        for full in (True, False):
            with self.subTest(full=full):
                self.setUp()
                result = self.post_merge(full).poll()
                self.assertEqual(result["event"], "passed")
                self.assertNotIn(MAIN, self.github.calls)

    def test_post_merge_success_requires_same_attempt_browser_evidence(self):
        watch = self.post_merge(False)
        self.github.jobs[1][-1]["steps"][0]["conclusion"] = "skipped"
        self.assertEqual(watch.poll()["event"], "failed")
        self.github.jobs[1][-1]["run_attempt"] = 1
        result = wait_for_result(watch, 1, 60, sleep=lambda _: None)
        self.assertEqual(result["event"], "unavailable")
