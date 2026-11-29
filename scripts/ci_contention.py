"""Report CloudForge CI wait intervals and observed competition for the two VPS runners."""
import argparse
from datetime import datetime, timezone
from functools import lru_cache
import json
import subprocess
import sys

from scripts.ci_checks import github_api
from scripts.ci_timing import (REPO, attempt_bounds, duration, instant, job_ran, job_ready,
                               job_row, load_attempt, pages, positive, seconds, workflow_graph)

VPS = ("cloudforge-vps", "cloudforge-hostinger-vps")
COMPARISON = {
    "elapsed_seconds": "Workflow elapsed",
    "initial_wait_seconds": "Before first job",
    "runnable_gap_seconds": "Observed runnable gaps",
    "two_vps_seconds": "Both VPS on this run",
    "browser_gate_wait_seconds": "Browser gate dispatch wait",
}
WAITING = {"queued", "waiting", "pending", "requested"}


def clipped(first, second):
    start, end = max(first[0], second[0]), min(first[1], second[1])
    return (start, end) if start < end else None


def union(intervals):
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(merged[-1][1], end)
        else:
            merged.append((start, end))
    return merged


def total(intervals):
    return sum(seconds(start, end) for start, end in intervals)


def subtract(intervals, blockers):
    for start, end in intervals:
        for left, right in blockers:
            if right <= start:
                continue
            if left >= end:
                break
            if start < left:
                yield start, left
            start = max(start, right)
        if start < end:
            yield start, end


def execution(job, observed):
    if job_ran(job):
        start = instant(job.get("started_at"))
        end = observed if job["status"] == "in_progress" else instant(job.get("completed_at"))
        if start is not None and end is not None and start <= end:
            return start, end
    return None


def observed_wait(job, deps, bounds, active):
    """Return a proved interval after eligibility and before dispatch, clipped to the attempt."""
    if job.get("conclusion") == "skipped":
        return None
    ready = job_ready(job, deps)
    began = instant(job.get("started_at")) if job_ran(job) else None
    cutoff = bounds[1] if active and job.get("status") == "queued" else began
    if ready is not None and cutoff is not None and ready <= cutoff:
        start, end = max(ready, bounds[0]), min(cutoff, bounds[1])
        if start <= end:
            return start, end
    return None


def gate_dependency(indexed, dependents, bounds, active):
    """Measure the gate's dependency phase from attempt start, even before its job exists."""
    if None in bounds or len(dependents) <= 1:
        return None
    ends = []
    for name in dependents:
        dep = indexed.get(name, {})
        if dep.get("status") == "completed":
            ends.append(instant(dep.get("completed_at")))
        elif active and dep.get("status") in {*WAITING, "in_progress"}:
            ends.append(bounds[1])
        else:
            return None
    if not all(ends) or max(ends) > bounds[1]:
        return None
    return seconds(bounds[0], max(bounds[0], *ends))


def timeline(run, jobs, observed):
    indexed = {j["name"]: j for j in jobs}
    if len(indexed) != len(jobs):
        raise ValueError("Duplicate job names prevent unambiguous timing.")
    bounds = attempt_bounds(run, observed)
    mode, graph = workflow_graph(run, indexed)
    active = run["status"] != "completed"
    known_bounds = seconds(*bounds) is not None
    spans = [(j.get("runner_name"), execution(j, observed)) for j in jobs]
    incomplete = any(not span and (
        job_ran(j) or j.get("status") == "in_progress" or (
            j.get("status") == "completed" and j.get("conclusion") not in ("skipped", "cancelled")
        )) for j, (_, span) in zip(jobs, spans))
    if not active and run["run_attempt"] == 1 and run.get("conclusion") == "success":
        incomplete |= mode == "undetermined" or bool(graph.keys() - indexed.keys())
    spans = [(runner, span) for runner, span in spans if span is not None]
    if known_bounds:
        spans = [(runner, (max(start, bounds[0]), min(end, bounds[1]))) for runner, (start, end) in spans]
        spans = [(runner, span) for runner, span in spans if span[0] <= span[1]]
    busy = union(span for _, span in spans)
    lanes = [union(span for name, span in spans if name == runner) for runner in VPS]
    simultaneous = union(span for left in lanes[0] for right in lanes[1] if (span := clipped(left, right)))
    gate = job_row("browser", indexed, graph["browser"], mode != "undetermined", active, observed)
    wait_by_job = {}
    if known_bounds:
        for name, dependencies in graph.items():
            if name == "browser" and mode == "undetermined":
                continue
            span = observed_wait(indexed.get(name, {}), [indexed.get(d, {}) for d in dependencies], bounds, active)
            if span:
                wait_by_job[name] = span
    # A measured subset still explains individual gaps, but cannot support an exact total.
    missing_wait = any(name not in wait_by_job and (job_ran(job) or job.get("status") == "queued")
                       and not any(indexed.get(dep, {}).get("status") in WAITING | {"in_progress"}
                                   for dep in graph[name])
                       for name, job in indexed.items() if name in graph)
    waits = union(span for span in wait_by_job.values() if span[0] < span[1])
    gaps = list(subtract(waits, busy)) if known_bounds and not incomplete else []
    between = None
    if known_bounds and busy and not incomplete:
        between = total(subtract([(busy[0][0], bounds[1] if active else busy[-1][1])], busy))
    initial = None
    if known_bounds and not incomplete:
        if busy:
            initial = seconds(bounds[0], busy[0][0])
        elif active and waits:
            initial = seconds(*bounds)

    result = {
        "run_id": run["id"], "attempt": run["run_attempt"], "head_sha": run["head_sha"],
        "url": run["html_url"], "status": run["status"], "conclusion": run.get("conclusion"),
        "observed_at": observed.isoformat(), "elapsed_seconds": seconds(*bounds),
        "initial_wait_seconds": initial,
        "job_running_seconds": total(busy) if not incomplete else None,
        "two_vps_seconds": total(simultaneous) if not incomplete and all(name for name, _ in spans) else None,
        "between_jobs_seconds": between,
        "runnable_gap_seconds": total(gaps) if known_bounds and not incomplete and not missing_wait and wait_by_job else None,
        "browser_gate_wait_seconds": gate["inferred_wait_seconds"],
        "browser_gate_dependency_seconds": gate_dependency(indexed, graph["browser"], bounds, active),
        "browser_gate_state": gate["note"] or gate["conclusion"] or gate["status"],
    }
    return result, gaps, wait_by_job


def touches(interval, windows):
    start, end = interval
    return any((start is None or start < right) and (end is None or left < end) for left, right in windows)


def competing_jobs(api, selected, windows, observed):
    """Read repo-wide history, including attempts of runs created before a gap."""
    if not windows:
        return
    seen = set()
    for run in pages(api, "actions/runs", "workflow_runs"):
        run_id = run["id"]
        if run_id in seen:
            raise ValueError("GitHub run history changed during pagination. Try the report again.")
        seen.add(run_id)
        if run_id in selected:
            continue
        latest = run["run_attempt"]
        if not touches((instant(run.get("created_at")), attempt_bounds(run, observed)[1]), windows):
            continue
        for attempt in range(1, latest + 1):
            path = f"actions/runs/{run_id}/attempts/{attempt}"
            metadata = run if attempt == latest else api(path)
            if not touches(attempt_bounds(metadata, observed), windows):
                continue
            job_ids = set()
            for job in pages(api, path + "/jobs", "jobs"):
                if job.get("run_attempt") != attempt:
                    continue
                if job["id"] in job_ids:
                    raise ValueError("GitHub jobs changed during pagination. Try the report again.")
                job_ids.add(job["id"])
                if job.get("runner_name") not in VPS:
                    continue
                span = execution(job, observed)
                if span and touches(span, windows):
                    yield run_id, attempt, job, span


def explain_gaps(gaps, waits, external):
    output = []
    for interval in gaps:
        observed = []
        rows = []
        for run, attempt, job, span in external:
            overlap = clipped(interval, span)
            if not overlap:
                continue
            observed.append(overlap)
            rows.append({
                "runner": job["runner_name"], "job": job["name"], "run_id": run,
                "attempt": attempt, "url": job["html_url"], "overlap_seconds": seconds(*overlap),
                "start": overlap[0].isoformat(), "end": overlap[1].isoformat(),
            })
        length = seconds(*interval)
        observed_seconds = total(union(observed))
        output.append({
            "start": interval[0].isoformat(), "end": interval[1].isoformat(), "seconds": length,
            "runnable_jobs": sorted(name for name, wait in waits.items() if clipped(interval, wait)),
            "other_job_seconds": observed_seconds,
            "unknown_seconds": length - observed_seconds,
            "other_jobs": sorted(rows, key=lambda r: (r["start"], r["runner"], r["url"])),
        })
    return output


def comparison(primary, baseline):
    return {key: primary[key] - baseline[key] if None not in (primary[key], baseline[key]) else None
            for key in COMPARISON}


def display(result):
    def show(report):
        print(f"Run {report['run_id']} attempt {report['attempt']}  {report['conclusion'] or report['status']}  {report['url']}")
        print(f"  Observed {report['observed_at']}")
        for key, label in {**COMPARISON, "job_running_seconds": "At least one job running",
                           "between_jobs_seconds": "Gaps after first job",
                           "browser_gate_dependency_seconds": "Gate dependency phase"}.items():
            print(f"  {label:<28} {duration(report[key])}")
        print(f"  Browser gate: {report['browser_gate_state']}")
        for gap in report["gaps"]:
            print(f"  {gap['start']} → {gap['end']}  runnable gap {duration(gap['seconds'])}")
            print(f"    {', '.join(gap['runnable_jobs'])} | no observed VPS job {duration(gap['unknown_seconds'])} (unknown)")
            for row in gap["other_jobs"]:
                print(f"    {row['runner']}  {row['job']}  {duration(row['overlap_seconds'])}  {row['url']}")

    show(result["primary"])
    if result["comparison"]:
        print()
        show(result["comparison"])
        print("\nPrimary minus comparison")
        for key, value in result["delta_seconds"].items():
            change = "unknown" if value is None else ("-" if value < 0 else "+") + duration(abs(value))
            print(f"  {COMPARISON[key]:<28} {change}")
    print("\nRunnable gaps are inferred from job creation and known dependencies. Recorded overlaps show activity, not dispatch eligibility.")


def collect(api, args):
    # PR head checks need fresh reads. Reuse the same run and job snapshots across both reports.
    cached = lru_cache(maxsize=None)(api)

    def request(path):
        return api(path) if path.startswith("pulls/") else cached(path)

    targets = [load_attempt(request, args.pr, args.run, args.attempt)]
    if args.compare_pr is not None:
        targets.append(load_attempt(request, args.compare_pr, None, None))
    elif args.compare_run is not None:
        targets.append(load_attempt(request, None, args.compare_run, args.compare_attempt))
    now = datetime.now(timezone.utc)
    reports = [timeline(run, jobs, now) for run, jobs in targets]
    windows = union(interval for _, gaps, _ in reports for interval in gaps)
    # Collect target runs too when their windows overlap so either can provide evidence for the other.
    selected = {targets[0][0]["id"]} if len(targets) == 1 else set()
    external = list(competing_jobs(request, selected, windows, now))
    for data, gaps, waits in reports:
        data["gaps"] = explain_gaps(gaps, waits, [entry for entry in external if entry[0] != data["run_id"]])
    primary = reports[0][0]
    baseline = reports[1][0] if len(reports) > 1 else None
    for pr, data in ((args.pr, primary), (args.compare_pr, baseline)):
        if pr is not None and request(f"pulls/{pr}")["head"]["sha"] != data["head_sha"]:
            raise ValueError(f"PR #{pr} head changed during observation. Run the report again.")
    return {"primary": primary, "comparison": baseline,
            "delta_seconds": comparison(primary, baseline) if baseline else None}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--pr", type=positive)
    target.add_argument("--run", type=positive)
    parser.add_argument("--attempt", type=positive)
    baseline = parser.add_mutually_exclusive_group()
    baseline.add_argument("--compare-pr", type=positive)
    baseline.add_argument("--compare-run", type=positive)
    parser.add_argument("--compare-attempt", type=positive)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if (args.attempt and not args.run) or (args.compare_attempt and not args.compare_run):
        parser.error("use --attempt with --run and --compare-attempt with --compare-run")
    try:
        result = collect(lambda path: github_api(REPO, path), args)
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Contention report unavailable: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        display(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
