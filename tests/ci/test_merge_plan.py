"""Synthetic GitHub responses, including concurrent changes during a snapshot."""
from collections import Counter
import copy
import unittest
from urllib.parse import parse_qs, urlsplit

from scripts.check_pr_ci import check_pr
from scripts.ci_timing import REPO, SHARDS, WORKFLOW
from scripts.merge_plan import MAIN, collect, open_pulls


class GitHub:
    def __init__(self):
        self.main = "a" * 40
        self.prs = {}
        self.runs = {}
        self.jobs = {}
        self.commits = {}
        self.calls = Counter()
        self.on_final_list = None

    def add(self, number, status="completed", conclusion="success", draft=False):
        head = f"{100 + number:040x}"
        merge = f"{200 + number:040x}"
        pr = dict(number=number, state="open", title=f"Topic {number}", draft=draft,
                  base=dict(ref="main", sha=self.main, repo=dict(full_name=REPO)),
                  head=dict(ref=f"topic-{number}", sha=head, repo=dict(full_name=REPO)))
        run = dict(id=number, run_attempt=2, head_sha=head, event="pull_request", path=WORKFLOW,
                   head_repository=pr["head"]["repo"], pull_requests=[{"number": number}],
                   status=status, conclusion=conclusion, html_url=f"https://example.test/{number}")
        self.prs[number] = pr
        self.runs[head] = [run]
        self.commits[merge] = dict(sha=merge, parents=[dict(sha=self.main), dict(sha=head)])
        jobs = []
        for idx, name in enumerate(["verify", "browser", *SHARDS]):
            steps = [dict(name=f"Full {name} at {merge}", status="completed", conclusion="success")]
            jobs.append(dict(id=idx+1, name=name, status="completed", conclusion="success",
                             run_attempt=2, steps=steps if name in SHARDS else []))
        self.jobs[number] = jobs
        return merge

    def __call__(self, path):
        self.calls[path] += 1
        url = urlsplit(path)
        query = parse_qs(url.query)
        if path == MAIN:
            return {"ref": "refs/heads/main", "object": {"type": "commit", "sha": self.main}}
        if url.path == "pulls":
            if self.calls[path] == 2 and self.on_final_list:
                self.on_final_list()
            return copy.deepcopy(list(self.prs.values()))
        if path.startswith("pulls/"):
            return copy.deepcopy(self.prs[int(path.split("/")[1])])
        if url.path.endswith("ci.yml/runs"):
            runs = self.runs[query["head_sha"][0]]
            return {"workflow_runs": runs[:int(query["per_page"][0])], "total_count": len(runs)}
        if url.path.endswith("/jobs"):
            jobs = self.jobs[int(url.path.split("/")[2])]
            return {"jobs": jobs, "total_count": len(jobs)}
        if path.startswith("git/commits/"):
            return self.commits[path.split("/")[-1]]
        raise AssertionError(path)


class MergePlanTests(unittest.TestCase):
    def setUp(self):
        self.github = GitHub()

    def test_guard_blocks_second_green_pr_after_first_merges(self):
        first_merge = self.github.add(1)
        self.github.add(2)
        for number, pr in self.github.prs.items():
            self.assertTrue(check_pr(REPO, number, pr["head"]["sha"], self.github)[0])

        self.github.prs[1]["state"] = "closed"
        self.github.main = first_merge
        second = self.github.prs[2]
        passed, reason = check_pr(REPO, 2, second["head"]["sha"], self.github)
        self.assertFalse(passed)
        self.assertIn(second["base"]["sha"], reason)
        self.assertIn(first_merge, reason)
        self.assertIn("fresh", reason)

    def test_two_green_choices_and_cache(self):
        self.github.add(1)
        self.github.add(2)
        data = collect(self.github)
        self.assertEqual(data["guard_passed"], [1, 2])
        self.assertEqual([s["would_become_stale"] for s in data["hypothetical"]], [[2], [1]])
        for path, count in self.github.calls.items():
            if path.startswith("git/commits/") or "/jobs?" in path:
                self.assertEqual(count, 1, path)

    def test_old_base_and_current_draft(self):
        merge = self.github.add(1)
        self.github.commits[merge]["parents"][0]["sha"] = "b" * 40
        self.github.add(2, draft=True)
        rows = collect(self.github)["pull_requests"]
        self.assertEqual([row["base_state"] for row in rows], ["older", "current"])
        self.assertTrue(rows[1]["draft"])
        self.assertTrue(all(row["guard"] != "passed" for row in rows))

    def test_active_partial_and_queued_receipts(self):
        self.github.add(1)
        for n in (2, 3):
            self.github.add(n, "queued", None)
            for job in self.github.jobs[n]:
                job.update(status="queued", conclusion=None)
                for step in job["steps"]:
                    step.update(status="pending", conclusion=None)
        live = self.github.jobs[2][-1]
        live["status"] = live["steps"][0]["status"] = "in_progress"
        data = collect(self.github, 1)
        self.assertEqual(data["guard_passed"], [1])
        self.assertEqual(data["hypothetical"], [dict(if_merged=1, would_become_stale=[2], unknown_base=[3])])
        self.assertIsNone(data["pull_requests"][2]["tested_revision"])

    def test_mixed_receipts_or_wrong_parents(self):
        merge = self.github.add(1)
        self.github.jobs[1][-1]["steps"][0]["name"] = f"Full {SHARDS[-1]} at " + "f" * 40
        other = self.github.add(2)
        self.github.commits[other]["parents"][1]["sha"] = merge
        rows = collect(self.github)["pull_requests"]
        self.assertEqual([r["base_state"] for r in rows], ["unknown", "unknown"])

    def test_newer_failure_or_cancellation_supersedes_green(self):
        for n, result in enumerate(("failure", "cancelled"), 1):
            self.github.add(n, conclusion=result)
            runs = self.github.runs[self.github.prs[n]["head"]["sha"]]
            runs.append(dict(runs[0], conclusion="success", run_attempt=1))
        data = collect(self.github)
        self.assertEqual(data["guard_passed"], [])
        self.assertEqual([r["run"]["conclusion"] for r in data["pull_requests"]], ["failure", "cancelled"])

    def test_green_workflow_with_skipped_shard_fails_actual_guard(self):
        self.github.add(1)
        self.github.jobs[1][-1].update(conclusion="skipped")
        data = collect(self.github)
        self.assertEqual(data["pull_requests"][0]["guard"], "blocked")
        self.assertEqual(data["guard_passed"], [])

    def test_change_during_collection(self):
        self.github.add(1)
        self.github.add(2)
        self.github.on_final_list = lambda: self.github.prs[2]["head"].update(sha="f"*40)
        data = collect(self.github)
        self.assertEqual(data["guard_passed"], [1])
        self.assertTrue(data["pull_requests"][1]["snapshot_stale"])
        self.assertEqual(data["hypothetical"][0]["unknown_base"], [2])

    def test_main_moves(self):
        self.github.add(1)
        self.github.on_final_list = lambda: setattr(self.github, "main", "c"*40)
        data = collect(self.github)
        self.assertEqual(data["main_sha"], "c"*40)
        self.assertEqual(data["guard_passed"], [])
        self.assertTrue(data["pull_requests"][0]["snapshot_stale"])

    def test_paginated_inventory_and_closed_selection(self):
        def api(path):
            first = parse_qs(urlsplit(path).query)["page"] == ["1"]
            return [dict(number=i) for i in (range(1, 101) if first else [101])]
        self.assertEqual(len(open_pulls(api)), 101)
        with self.assertRaisesRegex(ValueError, "not an open PR"):
            collect(self.github, 67)
