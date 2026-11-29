"""Read-only timing report for CloudForge's Verify learning slice workflow."""
import argparse
from datetime import datetime, timezone
import json
import subprocess
import sys
from urllib.parse import urlencode

from scripts.ci_checks import SHARD_COUNT, github_api

REPO = "SillyRbbit/cloudforge-ai"
WORKFLOW = ".github/workflows/ci.yml"
SHARDS = [f"browser shard {n}/{SHARD_COUNT}" for n in range(1, SHARD_COUNT + 1)]


def pages(api, path, key):
    page = 1
    while True:
        separator = "&" if "?" in path else "?"
        result = api(f"{path}{separator}per_page=100&page={page}")
        yield from result[key]
        if (page - 1) * 100 + len(result[key]) >= result["total_count"]:
            return
        if len(result[key]) != 100:
            raise ValueError("GitHub returned an incomplete page. Try the report again.")
        page += 1


def latest_run(api, number):
    head = api(f"pulls/{number}")["head"]
    query = urlencode({"event": "pull_request", "head_sha": head["sha"]})
    for run in pages(api, "actions/workflows/ci.yml/runs?" + query, "workflow_runs"):
        if run["head_sha"] != head["sha"] or run["event"] != "pull_request" or run["path"] != WORKFLOW:
            continue
        associated = run["pull_requests"]
        if associated:
            if any(pr["number"] == number for pr in associated):
                return run
        elif (run["head_branch"] == head["ref"] and head.get("repo")
              and (run.get("head_repository") or {}).get("full_name") == head["repo"]["full_name"]):
            # GitHub can omit PR associations, including after a merge.
            return run
    raise ValueError(f"No CloudForge CI run found for PR #{number} at {head['sha']}.")


def load_attempt(api, pr, run_id, attempt):
    if pr is not None:
        run = latest_run(api, pr)
        run_id = run["id"]
        attempt = run["run_attempt"]
    elif attempt is None:
        attempt = api(f"actions/runs/{run_id}")["run_attempt"]
    path = f"actions/runs/{run_id}/attempts/{attempt}"
    run = api(path)
    if run["path"] != WORKFLOW or run["id"] != run_id or run["run_attempt"] != attempt:
        raise ValueError("Expected the selected CloudForge CI workflow and attempt.")
    jobs = [job for job in pages(api, path + "/jobs", "jobs")
            if job.get("run_attempt", attempt) == attempt]
    if len({j["id"] for j in jobs}) != len(jobs):
        raise ValueError("GitHub jobs changed during pagination. Try the report again.")
    if pr is not None and api(f"pulls/{pr}")["head"]["sha"] != run["head_sha"]:
        raise ValueError("The PR head changed during observation. Run the report again.")
    return run, jobs


def instant(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo and stamp.year > 1 else None


def seconds(start, end):
    if start is not None and end is not None and end >= start:
        return int((end - start).total_seconds())
    return None


def job_ran(job):
    # GitHub can give queued, skipped and pre-dispatch cancelled jobs a start timestamp.
    started_steps = any(
        instant(step.get("started_at")) and
        (step.get("status") == "in_progress" or step.get("conclusion") in ("success", "failure"))
        for step in job.get("steps", [])
    )
    assigned = job.get("runner_id") or job.get("runner_name") or started_steps
    return bool(job.get("status") in ("in_progress", "completed")
                and job.get("conclusion") != "skipped" and assigned)


def job_ready(job, dependencies):
    boundaries = [instant(job.get("created_at")),
                  *(instant(dep.get("completed_at")) for dep in dependencies)]
    if all(dep.get("status") == "completed" for dep in dependencies) and all(boundaries):
        return max(boundaries)
    return None


def job_row(name, indexed, dependencies, graph_known, active, now):
    job = indexed.get(name, {})
    status = job.get("status", "unreported")
    conclusion = job.get("conclusion")
    deps = [indexed.get(dep, {}) for dep in dependencies]
    unfinished = [dep for dep in dependencies if indexed.get(dep, {}).get("status") not in (None, "completed")]
    eligible = graph_known and all(dep.get("status") == "completed" for dep in deps)
    ready = job_ready(job, deps) if eligible else None
    began = instant(job.get("started_at")) if job_ran(job) else None
    duration = seconds(began, now if status == "in_progress" else instant(job.get("completed_at")))
    wait = seconds(ready, now if active and status == "queued" else began)
    note = ""
    if status in ("queued", "waiting", "pending", "requested", "unreported") and active:
        if unfinished:
            note = "waiting on " + ", ".join(unfinished)
        elif eligible and status == "queued":
            note = "eligible and queued"
        elif status == "unreported":
            note = "not reported in this attempt"
        else:
            note = "eligibility unknown" if not eligible else "awaiting dispatch"
    return dict(name=name, status=status, conclusion=conclusion,
                     started_at=began.isoformat() if began else None, execution_seconds=duration,
                     inferred_wait_seconds=wait, note=note)


def attempt_bounds(run, now):
    first = run["run_attempt"] == 1
    start = instant(run.get("created_at") if first else run.get("run_started_at"))
    if not first and start == instant(run.get("created_at")):
        start = None  # Original creation can predate the rerun by days.
    end = now if run["status"] != "completed" else instant(run.get("updated_at"))
    return start, end


def workflow_graph(run, indexed):
    if "browser smoke" in indexed:
        mode, tests = "smoke", ["browser smoke"]
    elif run["event"] == "pull_request" or any(name in indexed for name in SHARDS):
        mode, tests = "full", SHARDS
    else:
        mode, tests = "undetermined", []
    needs = {"post-merge": [], "verify": ["post-merge"], **{name: ["post-merge"] for name in tests},
             "browser": ["post-merge", *tests]}
    return mode, needs


def report(run, jobs, now):
    indexed = {j["name"]: j for j in jobs}
    if len(indexed) != len(jobs):
        raise ValueError("Duplicate job names prevent unambiguous timing.")
    active = run["status"] != "completed"
    start, end = attempt_bounds(run, now)
    mode, needs = workflow_graph(run, indexed)
    rows = [job_row(name, indexed, needs[name], name != "browser" or len(needs[name]) > 1, active, now)
            for name in needs]
    return dict(run_id=run["id"], attempt=run["run_attempt"], head_sha=run["head_sha"],
                url=run["html_url"], mode=mode, status=run["status"], conclusion=run.get("conclusion"),
                observed_at=now.isoformat(), elapsed_seconds=seconds(start, end), jobs=rows)


def duration(value):
    if value is None:
        return "unknown"
    minutes, sec = divmod(value, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{sec:02}"


def display(data):
    print(f"Run {data['run_id']}  attempt {data['attempt']}  head {data['head_sha'][:12]}  {data['mode']}")
    print(data["url"])
    print(f"{data['conclusion'] or data['status']}   elapsed {duration(data['elapsed_seconds'])}   observed {data['observed_at']}")
    print(f"{'Job':20} {'State':13} {'Started (UTC)':20} {'Execution':>9} {'Wait*':>9}  Detail")
    for job in data["jobs"]:
        started = instant(job["started_at"])
        label = started.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if started else "unknown"
        print(f"{job['name']:20} {job['conclusion'] or job['status']:13} {label:20} "
              f"{duration(job['execution_seconds']):>9} {duration(job['inferred_wait_seconds']):>9}  {job['note']}".rstrip())
    print("* Inferred time after job creation and known dependencies, including scheduler delay.")


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("use a positive integer")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pr", type=positive)
    source.add_argument("--run", type=positive)
    parser.add_argument("--attempt", type=positive)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.pr and args.attempt:
        parser.error("--attempt requires --run")
    try:
        run, jobs = load_attempt(lambda path: github_api(REPO, path), args.pr, args.run, args.attempt)
        result = report(run, jobs, datetime.now(timezone.utc))
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Timing report unavailable: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        display(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
