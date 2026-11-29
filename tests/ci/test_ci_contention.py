"""Synthetic Actions receipts. All time offsets are seconds after ORIGIN."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest

from scripts.ci_contention import VPS, collect, competing_jobs, explain_gaps, timeline
from scripts.ci_timing import SHARDS, WORKFLOW

ORIGIN = datetime(2026, 1, 1, tzinfo=timezone.utc)


def moment(offset):
    return ORIGIN + timedelta(seconds=offset)


def stamp(offset):
    return moment(offset).isoformat() if offset is not None else None


def run(run_id=100, attempt=1, start=0, end=100, status="completed"):
    return dict(id=run_id, path=WORKFLOW, run_attempt=attempt, event="pull_request", head_sha="abc",
                status=status, conclusion="success" if status == "completed" else None,
                created_at=stamp(0), run_started_at=stamp(start), updated_at=stamp(end),
                html_url=f"https://example.test/runs/{run_id}")


def job(name, start, end, runner=VPS[0], *, created=0, status="completed",
        conclusion="success", attempt=1, job_id=1):
    return dict(id=job_id, name=name, runner_name=runner, created_at=stamp(created),
                status=status, conclusion=conclusion, started_at=stamp(start), completed_at=stamp(end),
                run_attempt=attempt, html_url=f"https://example.test/jobs/{job_id}")


def full_run():
    return [job("post-merge", 0, 0, None, conclusion="skipped", job_id=1),
            job("verify", 10, 50, job_id=2),
            job(SHARDS[0], 25, 35, VPS[1], job_id=3),
            job(SHARDS[1], 55, 65, job_id=4),
            job(SHARDS[2], 55, 70, VPS[1], job_id=5),
            job(SHARDS[3], 70, 80, job_id=6),
            job("browser", 90, 100, job_id=7)]


class ContentionTests(unittest.TestCase):
    def test_union_overlap_and_dispatch_gap(self):
        data, gaps, waits = timeline(run(), full_run(), moment(120))
        self.assertEqual(data["elapsed_seconds"], 100)
        self.assertEqual(data["initial_wait_seconds"], 10)
        self.assertEqual(data["job_running_seconds"], 75)
        self.assertEqual(data["two_vps_seconds"], 20)
        self.assertEqual(data["between_jobs_seconds"], 15)
        self.assertEqual(data["runnable_gap_seconds"], 25)
        self.assertEqual(data["browser_gate_dependency_seconds"], 80)
        self.assertEqual(data["browser_gate_wait_seconds"], 10)
        self.assertEqual(waits["browser"], (moment(80), moment(90)))
        self.assertEqual(gaps, [(moment(a), moment(b)) for a, b in [(0, 10), (50, 55), (80, 90)]])

    def test_full_partial_and_unknown_external_activity(self):
        _, gaps, waits = timeline(run(), full_run(), moment(120))
        other = [
            (101, 1, job("initial", 0, 14), (moment(0), moment(14))),
            (102, 2, job("straddles", 45, 53, VPS[1]), (moment(45), moment(53))),
            (105, 1, job("contained", 51, 52), (moment(51), moment(52))),
        ]
        evidence = explain_gaps(gaps, waits, other)
        self.assertEqual([row["other_job_seconds"] for row in evidence], [10, 3, 0])
        self.assertEqual([row["unknown_seconds"] for row in evidence], [0, 2, 10])
        self.assertEqual([job["overlap_seconds"] for job in evidence[1]["other_jobs"]], [3, 1])
        self.assertEqual(evidence[1]["other_jobs"][0]["attempt"], 2)
        self.assertEqual(evidence[2]["runnable_jobs"], ["browser"])

    def test_active_gate_with_unfinished_then_completed_dependencies(self):
        jobs = full_run()[:-2]
        jobs.append(job(SHARDS[-1], 70, None, status="in_progress", conclusion=None, job_id=6))
        data, gaps, _ = timeline(run(status="in_progress"), jobs, moment(75))
        self.assertEqual(data["elapsed_seconds"], 75)
        self.assertEqual(data["job_running_seconds"], 60)
        self.assertEqual(data["browser_gate_dependency_seconds"], 75)
        self.assertIsNone(data["browser_gate_wait_seconds"])
        self.assertEqual(data["browser_gate_state"], f"waiting on {SHARDS[-1]}")
        self.assertEqual(gaps[-1], (moment(50), moment(55)))
        jobs = full_run()[:-1] + [job("browser", 80, None, None, created=80, status="queued",
                                      conclusion=None, job_id=7)]
        data, gaps, _ = timeline(run(status="in_progress"), jobs, moment(85))
        self.assertEqual(data["browser_gate_wait_seconds"], 5)
        self.assertEqual(data["browser_gate_state"], "eligible and queued")
        self.assertEqual(gaps[-1], (moment(80), moment(85)))

    def test_post_merge_dependency_wait_stays_out_of_runnable_gaps(self):
        jobs = [job("post-merge", 10, 40), job("verify", 45, 80),
                job("browser smoke", 45, 70, VPS[1]), job("browser", 85, 90)]
        data, gaps, _ = timeline({**run(), "event": "push"}, jobs, moment(120))
        self.assertEqual(data["browser_gate_dependency_seconds"], 70)
        self.assertEqual(data["browser_gate_wait_seconds"], 15)
        self.assertEqual(gaps, [(moment(0), moment(10)), (moment(40), moment(45)), (moment(80), moment(85))])

    def test_missing_timestamps_do_not_create_idle_evidence(self):
        jobs = full_run()
        jobs[3]["completed_at"] = None
        data, gaps, _ = timeline(run(), jobs, moment(120))
        self.assertIsNone(data["job_running_seconds"])
        self.assertIsNone(data["two_vps_seconds"])
        self.assertIsNone(data["between_jobs_seconds"])
        self.assertIsNone(data["runnable_gap_seconds"])
        self.assertIsNone(data["browser_gate_wait_seconds"])
        self.assertEqual(gaps, [])
        jobs = full_run()
        jobs[-1]["created_at"] = None
        data, gaps, _ = timeline(run(), jobs, moment(120))
        self.assertIsNone(data["browser_gate_wait_seconds"])
        self.assertIsNone(data["runnable_gap_seconds"])
        self.assertNotIn((moment(80), moment(90)), gaps)

    def test_rerun_history_filters_attempts_and_reuses_job_pages(self):
        prior = run(101, end=9)
        latest = run(101, attempt=2, start=50, end=100)
        primary_jobs = full_run()
        latest_jobs = [
            job("other", 50, 60, attempt=2, job_id=9),
            job("old record", 80, 90, attempt=1, job_id=10),
        ]
        data = {
            "actions/runs/100/attempts/1": run(),
            "actions/runs/101/attempts/1": prior,
            "actions/runs/101/attempts/2": latest,
            "actions/runs?per_page=100&page=1": {"total_count": 2, "workflow_runs": [latest, run()]},
        }
        for run_id, attempt, items in [(100, 1, primary_jobs), (101, 1, [job("early", 2, 8)]),
                                       (101, 2, latest_jobs)]:
            data[f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100&page=1"] = {
                "total_count": len(items), "jobs": items,
            }
        calls = []
        def api(path):
            calls.append(path)
            return data[path]
        args = SimpleNamespace(pr=None, run=100, attempt=1, compare_pr=None,
                               compare_run=101, compare_attempt=2)
        result = collect(api, args)
        overlaps = [g["other_jobs"] for g in result["primary"]["gaps"]]
        self.assertEqual([(r["job"], r["attempt"], r["overlap_seconds"])
                          for group in overlaps for r in group], [("early", 1, 6), ("other", 2, 5)])
        self.assertEqual(result["comparison"]["elapsed_seconds"], 50)
        self.assertIsNone(result["comparison"]["browser_gate_dependency_seconds"])
        self.assertEqual(result["delta_seconds"]["elapsed_seconds"], 50)
        self.assertEqual(len(calls), len(set(calls)))

    def test_zero_wait_and_unknown_rerun_start(self):
        jobs = [job("post-merge", 0, 0, None, conclusion="skipped"),
                job("verify", 0, 40), *(job(shard, 0, 35) for shard in SHARDS),
                job("browser", 35, 45)]
        data, _, _ = timeline(run(end=45), jobs, moment(120))
        self.assertEqual(data["runnable_gap_seconds"], 0)
        self.assertEqual(data["browser_gate_wait_seconds"], 0)
        data, gaps, _ = timeline(run(attempt=2), [job("verify", 65, 75, attempt=2)], moment(120))
        self.assertIsNone(data["elapsed_seconds"])
        self.assertIsNone(data["initial_wait_seconds"])
        self.assertEqual(data["job_running_seconds"], 10)
        self.assertFalse(gaps)

    def test_competitor_on_second_page_and_older_run_spanning_gap(self):
        early = run(101, end=70)
        later = [run(run_id, end=10) for run_id in range(200, 300)]
        jobs = [job("crosses gap", 30, 65, job_id=8), job("Mac job", 40, 60, "cloudforge-mac", job_id=9)]
        fixture = {
            "actions/runs?per_page=100&page=1": {"total_count": 101, "workflow_runs": later},
            "actions/runs?per_page=100&page=2": {"total_count": 101, "workflow_runs": [early]},
            "actions/runs/101/attempts/1/jobs?per_page=100&page=1": {"total_count": 2, "jobs": jobs},
        }
        records = list(competing_jobs(fixture.__getitem__, set(), [(moment(45), moment(50))], moment(120)))
        self.assertEqual([(r, a, j["name"]) for r, a, j, _ in records], [(101, 1, "crosses gap")])
