import copy
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.check_browser_ci import check_browser, main as browser_main
from scripts.check_pr_ci import check_pr, main as pr_main
from scripts.ci_checks import browser_revision, full_run_revision, run_jobs
from scripts.post_merge_ci import main, select_checks


class CIEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.repo = 'example/cloudforge'
        self.main, self.head, self.tested, self.tree = [char * 40 for char in 'abcd']
        self.pr = {'number': 18, 'state': 'open', 'merged_at': '2026-11-25T17:41:00Z',
                   'merge_commit_sha': self.main,
                   'base': {'ref': 'main', 'sha': '0' * 40, 'repo': {'full_name': self.repo}},
                   'head': {'sha': self.head, 'repo': {'full_name': self.repo}}}
        self.run = {'id': 17, 'run_attempt': 2, 'event': 'pull_request', 'path': '.github/workflows/ci.yml',
                    'head_sha': self.head, 'head_repository': {'full_name': self.repo},
                    'status': 'completed', 'conclusion': 'success'}
        self.jobs = [{'name': name, 'status': 'completed', 'conclusion': 'success'}
                     for name in ('verify', 'browser')]
        self.jobs += [{'name': f'browser shard {i}/4', 'status': 'completed', 'conclusion': 'success',
                       'steps': [{'name': f'Full browser shard {i}/4 at {self.tested}',
                                  'status': 'completed', 'conclusion': 'success'}]}
                      for i in range(1, 5)]
        self.commit = {'sha': self.tested, 'parents': [{'sha': '0' * 40}, {'sha': self.head}],
                       'tree': {'sha': self.tree}}
        self.pulls = [self.pr]
        self.job_response = {'total_count': len(self.jobs), 'jobs': self.jobs}
        self.inputs = {f'commits/{self.main}/pulls': self.pulls, 'pulls/18': self.pr,
                       'git/ref/heads/main': {'ref': 'refs/heads/main',
                                              'object': {'type': 'commit', 'sha': self.pr['base']['sha']}},
                       f'actions/workflows/ci.yml/runs?event=pull_request&head_sha={self.head}&per_page=1':
                           {'workflow_runs': [self.run]},
                       'actions/runs/17/attempts/2/jobs?per_page=100': self.job_response,
                       f'git/commits/{self.tested}': self.commit}

    def reuse(self):
        return select_checks(self.repo, self.main, self.tree, self.inputs.__getitem__)[0]

    def premerge(self):
        return check_pr(self.repo, 18, self.head, self.inputs.__getitem__)[0]

    def test_unavailable_live_main_blocks_green_pr(self):
        def api(path):
            if path == 'git/ref/heads/main':
                raise subprocess.CalledProcessError(1, 'gh api')
            return self.inputs[path]

        passed, reason = check_pr(self.repo, 18, self.head, api)
        self.assertFalse(passed)
        self.assertIn('refs/heads/main', reason)

    def test_invalid_live_main_blocks_green_pr(self):
        ref = self.inputs['git/ref/heads/main']
        for field, update in [(ref, {'ref': 'refs/heads/other'}), (ref, {'object': None}),
                              (ref['object'], {'type': 'tag'}), (ref['object'], {'sha': 'short'})]:
            with self.subTest(update=update), patch.dict(field, update):
                self.assertFalse(self.premerge())

    def test_distinct_merge_shas_with_identical_trees(self):
        self.assertNotEqual(self.tested, self.main)
        self.assertTrue(self.reuse())
        self.assertTrue(self.premerge())
        self.assertTrue(check_browser(self.jobs, 'full', self.tested, 'success'))

    def test_direct_push_or_ambiguous_pr(self):
        self.pulls.clear()
        self.assertFalse(self.reuse())
        self.pulls.extend([self.pr, self.pr])
        self.assertFalse(self.reuse())

    def test_must_be_exact_merged_same_repository_pr(self):
        for item, update in [(self.pr, {'merged_at': None}), (self.pr, {'merge_commit_sha': self.head}),
                             (self.pr['base'], {'ref': 'release'}), (self.pr['head'], {'repo': None}),
                             (self.pr['head']['repo'], {'full_name': 'elsewhere/cloudforge'})]:
            with self.subTest(update=update), patch.dict(item, update):
                self.assertFalse(self.reuse())

    def test_latest_run_must_explicitly_succeed(self):
        for update in [{'status': 'in_progress'}, {'conclusion': 'failure'}, {'conclusion': 'cancelled'},
                       {'conclusion': 'timed_out'}, {'conclusion': 'skipped'}, {'conclusion': 'neutral'},
                       {'head_sha': self.main}, {'event': 'push'}, {'path': '.github/workflows/other.yml'},
                       {'head_repository': None}]:
            with self.subTest(update=update), patch.dict(self.run, update):
                self.assertFalse(self.reuse())
                self.assertFalse(self.premerge())

    def test_older_success_cannot_override_newer_cancelled_run(self):
        key = f'actions/workflows/ci.yml/runs?event=pull_request&head_sha={self.head}&per_page=1'
        self.inputs[key]['workflow_runs'] = [{**self.run, 'conclusion': 'cancelled'}, self.run]
        self.assertFalse(self.reuse())
        self.assertFalse(self.premerge())

    def test_missing_run_blocks_reuse_and_merge(self):
        self.inputs[f'actions/workflows/ci.yml/runs?event=pull_request&head_sha={self.head}&per_page=1']['workflow_runs'] = []
        self.assertFalse(self.reuse())
        self.assertFalse(self.premerge())

    def test_every_job_and_real_shard_step_must_succeed(self):
        items = self.jobs + [job['steps'][0] for job in self.jobs[2:]]
        for item in items:
            for conclusion in ('failure', 'skipped', 'cancelled', 'timed_out', 'neutral', None):
                with self.subTest(name=item['name'], conclusion=conclusion), patch.dict(item, {'conclusion': conclusion}):
                    self.assertFalse(self.reuse())
                    self.assertFalse(self.premerge())
            with patch.dict(item, {'status': 'in_progress'}):
                self.assertFalse(self.reuse())

    def test_missing_duplicate_extra_or_wrong_shards_fail_even_if_gate_is_green(self):
        for change in ('missing', 'duplicate', 'extra', 'wrong_total'):
            jobs = copy.deepcopy(self.jobs)
            if change == 'missing':
                jobs.pop()
            elif change == 'duplicate':
                jobs[-1] = copy.deepcopy(jobs[-2])
            elif change == 'extra':
                jobs.append({**jobs[-1], 'name': 'browser shard 5/4'})
            else:
                jobs[-1]['name'] = 'browser shard 4/5'
            with self.subTest(change=change):
                self.assertIsNone(full_run_revision(jobs))
                self.assertFalse(check_browser(jobs, 'full', self.tested, 'success'))

    def test_each_shard_needs_its_own_real_receipt(self):
        for name in ['Run npm run test:e2e', 'Start the merged app and sign in',
                     f'Full browser shard 2/4 at {self.tested}',
                     f'Full browser suite for PR #18 at {self.tested}']:
            with self.subTest(name=name), patch.dict(self.jobs[2]['steps'][0], {'name': name}):
                self.assertFalse(self.reuse())
        self.jobs[2]['steps'].append(self.jobs[2]['steps'][0].copy())
        self.assertIsNone(browser_revision(self.jobs))

    def test_all_shards_must_test_the_same_expected_commit(self):
        with patch.dict(self.jobs[-1]['steps'][0], {'name': f'Full browser shard 4/4 at {self.head}'}):
            self.assertFalse(self.reuse())
            self.assertFalse(self.premerge())
        self.assertFalse(check_browser(self.jobs, 'full', self.head, 'success'))

    def test_changed_tree_and_wrong_tested_parents(self):
        with patch.dict(self.commit['tree'], {'sha': self.head}):
            self.assertFalse(self.reuse())
        with patch.dict(self.commit, {'parents': [{'sha': self.head}]}):
            self.assertFalse(self.reuse())
            self.assertFalse(self.premerge())
        with patch.dict(self.commit['parents'][1], {'sha': self.main}):
            self.assertFalse(self.reuse())
            self.assertFalse(self.premerge())
        with patch.dict(self.pr['base'], {'sha': self.main}):
            self.assertFalse(self.premerge())

    def test_premerge_rejects_closed_changed_head_or_foreign_pr(self):
        for item, update in [(self.pr, {'state': 'closed'}), (self.pr['head'], {'sha': self.main}),
                             (self.pr['head'], {'repo': None}), (self.pr['base'], {'ref': 'other'})]:
            with self.subTest(update=update), patch.dict(item, update):
                self.assertFalse(self.premerge())
        self.assertFalse(check_pr(self.repo, 18, 'short', self.inputs.__getitem__)[0])

    def test_duplicate_aggregate_or_verify_job_is_not_a_pass(self):
        for job in self.jobs[:2]:
            self.assertIsNone(full_run_revision(self.jobs + [job]))

    def test_latest_attempt_only_and_truncated_job_pages_fail(self):
        with patch.dict(self.run, {'run_attempt': 3}):
            with self.assertRaises(KeyError):
                self.reuse()
        self.job_response['total_count'] += 1
        with self.assertRaises(ValueError):
            run_jobs(self.run, self.inputs.__getitem__)

    def test_smoke_requires_real_step_and_successful_matrix(self):
        smoke = {'name': 'browser smoke', 'status': 'completed', 'conclusion': 'success',
                 'steps': [{'name': 'Start the merged app and sign in', 'status': 'completed', 'conclusion': 'success'}]}
        self.assertTrue(check_browser([smoke], 'smoke', self.main, 'success'))
        self.assertFalse(check_browser([smoke], 'full', self.main, 'success'))
        self.assertFalse(check_browser(self.jobs, 'smoke', self.main, 'success'))
        self.assertFalse(check_browser([smoke, smoke], 'smoke', self.main, 'success'))
        for result in ('failure', 'cancelled', 'skipped', ''):
            self.assertFalse(check_browser([smoke], 'smoke', self.main, result))
            self.assertFalse(check_browser(self.jobs, 'full', self.tested, result))
        with patch.dict(smoke['steps'][0], {'conclusion': 'skipped'}):
            self.assertFalse(check_browser([smoke], 'smoke', self.main, 'success'))
        self.assertFalse(check_browser(self.jobs, 'unknown', self.tested, 'success'))

    def test_unavailable_api_falls_back_to_all_four_shards(self):
        with tempfile.TemporaryDirectory() as directory:
            output, summary = (Path(directory) / name for name in ['output', 'summary'])
            with patch.dict(os.environ, {'GITHUB_REPOSITORY': self.repo, 'GITHUB_SHA': self.main,
                                        'GITHUB_OUTPUT': str(output), 'GITHUB_STEP_SUMMARY': str(summary)}), \
                 patch('subprocess.check_output', return_value=self.tree + '\n'), \
                 patch('scripts.post_merge_ci.github_api', side_effect=subprocess.CalledProcessError(1, 'gh api')):
                main()
            self.assertEqual(output.read_text(), 'mode=full\nshards=[1,2,3,4]\n')
            self.assertIn('evidence unavailable', summary.read_text())

    def test_verified_tree_selects_only_one_smoke_job(self):
        with tempfile.TemporaryDirectory() as directory:
            output, summary = (Path(directory) / name for name in ['output', 'summary'])
            with patch.dict(os.environ, {'GITHUB_REPOSITORY': self.repo, 'GITHUB_SHA': self.main,
                                        'GITHUB_OUTPUT': str(output), 'GITHUB_STEP_SUMMARY': str(summary)}), \
                 patch('subprocess.check_output', return_value=self.tree + '\n'), \
                 patch('scripts.post_merge_ci.github_api', side_effect=lambda repo, path: self.inputs[path]):
                main()
            self.assertEqual(output.read_text(), 'mode=smoke\nshards=[1]\n')

    def test_merge_and_browser_commands_fail_closed_on_api_error(self):
        with patch('sys.argv', ['check_pr_ci', '18', '--repo', self.repo, '--head', self.head]), \
             patch('scripts.check_pr_ci.github_api', side_effect=OSError('offline')):
            self.assertEqual(pr_main(), 1)
        with patch.dict(os.environ, {'GITHUB_RUN_ID': '17', 'GITHUB_RUN_ATTEMPT': '2',
                                    'GITHUB_REPOSITORY': self.repo}), \
             patch('scripts.check_browser_ci.github_api', side_effect=OSError('offline')):
            self.assertEqual(browser_main(), 1)
