"""Fail-closed evidence shared by browser, pre-merge and post-merge checks."""
import json
import re
import subprocess

SHARD_COUNT = 4
SHA = re.compile(r"[0-9a-f]{40}")


def github_api(repo, path):
    response = subprocess.run(["gh", "api", f"repos/{repo}/{path}"],
                              capture_output=True, text=True, check=True, timeout=12)
    return json.loads(response.stdout)


def successful_job(jobs, name):
    matches = [job for job in jobs if job["name"] == name]
    if len(matches) != 1:
        return None
    job = matches[0]
    return job if job["status"] == "completed" and job["conclusion"] == "success" else None


def browser_revision(jobs):
    """Every shard must finish its real test step on the same checkout."""
    expected = {f"browser shard {i}/{SHARD_COUNT}" for i in range(1, SHARD_COUNT + 1)}
    shard_jobs = [job for job in jobs if job["name"].startswith("browser shard ")]
    if len(shard_jobs) != SHARD_COUNT or {job["name"] for job in shard_jobs} != expected:
        return None
    revisions = set()
    for index in range(1, SHARD_COUNT + 1):
        job = successful_job(shard_jobs, f"browser shard {index}/{SHARD_COUNT}")
        if job is None:
            return None
        marker = re.compile(rf"Full browser shard {index}/{SHARD_COUNT} at ([0-9a-f]{{40}})")
        receipts = [marker.fullmatch(step["name"]) for step in job["steps"]
                    if step["status"] == "completed" and step["conclusion"] == "success"
                    and marker.fullmatch(step["name"])]
        if len(receipts) != 1:
            return None
        revisions.add(receipts[0][1])
    return next(iter(revisions)) if len(revisions) == 1 else None


def latest_pr_run(repo, head, api):
    runs = api(f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={head}&per_page=1")["workflow_runs"]
    if not runs:
        return None
    run = runs[0]
    if (run["event"] != "pull_request" or run["path"] != ".github/workflows/ci.yml"
            or run["head_sha"] != head or run["status"] != "completed" or run["conclusion"] != "success"
            or (run["head_repository"] or {}).get("full_name") != repo):
        return None
    return run


def run_jobs(run, api):
    # All evidence must belong to this attempt; never combine successful jobs
    # from an earlier attempt with a failed, cancelled or incomplete latest one.
    result = api(f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100")
    jobs = result["jobs"]
    if result["total_count"] != len(jobs):
        raise ValueError("Incomplete job evidence")
    return jobs


def full_run_revision(jobs):
    if successful_job(jobs, "verify") is None or successful_job(jobs, "browser") is None:
        return None
    return browser_revision(jobs)
