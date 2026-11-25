import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.post_merge_ci import main, select_checks


class PostMergeTests(unittest.TestCase):
    def setUp(self):
        self.repo = "example/cloudforge"
        self.main, self.head, self.tested, self.tree = [char * 40 for char in "abcd"]
        self.pr = {"number": 18, "merged_at": "2026-11-25T17:41:00Z", "merge_commit_sha": self.main,
                   "base": {"ref": "main", "repo": {"full_name": self.repo}},
                   "head": {"sha": self.head, "repo": {"full_name": self.repo}}}
        self.run = {"id": 17, "run_attempt": 2, "event": "pull_request", "path": ".github/workflows/ci.yml",
                    "head_sha": self.head, "head_repository": {"full_name": self.repo},
                    "status": "completed", "conclusion": "success"}
        self.step = {"name": f"Full browser suite for PR #18 at {self.tested}", "conclusion": "success"}
        self.jobs = [{"name": "verify", "conclusion": "success"},
                     {"name": "browser", "conclusion": "success", "steps": [self.step]}]
        self.commit = {"sha": self.tested, "parents": [{"sha": "0" * 40}, {"sha": self.head}],
                       "tree": {"sha": self.tree}}
        self.pulls = [self.pr]
        self.inputs = {f"commits/{self.main}/pulls": self.pulls,
                       f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={self.head}&per_page=1":
                           {"workflow_runs": [self.run]},
                       "actions/runs/17/attempts/2/jobs": {"jobs": self.jobs},
                       f"git/commits/{self.tested}": self.commit}

    def reuse(self):
        return select_checks(self.repo, self.main, self.tree, self.inputs.__getitem__)[0]

    def test_distinct_merge_shas_with_identical_trees(self):
        self.assertNotEqual(self.tested, self.main)
        self.assertTrue(self.reuse())

    def test_direct_push_or_ambiguous_pr(self):
        self.pulls.clear()
        self.assertFalse(self.reuse())
        self.pulls.extend([self.pr, self.pr])
        self.assertFalse(self.reuse())

    def test_must_be_exact_merged_same_repository_pr(self):
        for item, update in [(self.pr, {"merged_at": None}), (self.pr, {"merge_commit_sha": self.head}),
                             (self.pr["base"], {"ref": "release"}), (self.pr["head"], {"repo": None}),
                             (self.pr["head"]["repo"], {"full_name": "elsewhere/cloudforge"})]:
            with self.subTest(update=update), patch.dict(item, update):
                self.assertFalse(self.reuse())

    def test_unverified_or_different_run(self):
        for update in [{"status": "in_progress"}, {"conclusion": "failure"}, {"conclusion": "cancelled"},
                       {"head_sha": self.main}, {"event": "push"}, {"path": ".github/workflows/other.yml"},
                       {"head_repository": None}]:
            with self.subTest(update=update), patch.dict(self.run, update):
                self.assertFalse(self.reuse())

    def test_both_full_jobs_and_actual_browser_step_are_required(self):
        for item in self.jobs + [self.step]:
            with patch.dict(item, {"conclusion": "skipped"}):
                self.assertFalse(self.reuse())
        for name in ["Run npm run test:e2e", "Start the merged app and sign in",
                     f"Full browser suite for PR #19 at {self.tested}"]:
            with patch.dict(self.step, {"name": name}):
                self.assertFalse(self.reuse())

    def test_changed_tree_and_wrong_tested_parents(self):
        with patch.dict(self.commit["tree"], {"sha": self.head}):
            self.assertFalse(self.reuse())
        with patch.dict(self.commit, {"parents": [{"sha": self.head}]}):
            self.assertFalse(self.reuse())
        with patch.dict(self.commit["parents"][1], {"sha": self.main}):
            self.assertFalse(self.reuse())

    def test_failed_api_lookup_requests_full_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            output, summary = (Path(directory) / name for name in ["output", "summary"])
            with patch.dict(os.environ, {"GITHUB_REPOSITORY": self.repo, "GITHUB_SHA": self.main,
                                        "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}), \
                 patch("subprocess.check_output", return_value=self.tree + "\n"), \
                 patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "gh api")):
                main()
            self.assertEqual(output.read_text(), "mode=full\n")
            self.assertIn("evidence unavailable", summary.read_text())
