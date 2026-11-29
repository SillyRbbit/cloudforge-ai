"""Report observed self-hosted runner activity and CloudForge CI queue state."""
import argparse
from datetime import datetime, timezone
import json
import subprocess
import sys

from scripts import ci_timing
from scripts.ci_checks import github_api


ACTIVE = ("requested", "waiting", "pending", "queued", "in_progress")


def collect(api):
    # Runs can move between status queries. Keep the newest observed attempt
    # and fetch its job pages once, without walking completed workflow history.
    active = {}
    for status in ACTIVE:
        path = f"actions/workflows/ci.yml/runs?status={status}"
        for run in ci_timing.pages(api, path, "workflow_runs"):
            if run["path"] != ci_timing.WORKFLOW or run["status"] not in ACTIVE:
                continue
            previous = active.get(run["id"])
            if previous is None or run["run_attempt"] >= previous["run_attempt"]:
                active[run["id"]] = run

    attempts = []
    for run in sorted(active.values(), key=lambda r: r["id"]):
        attempt = run["run_attempt"]
        path = f"actions/runs/{run['id']}/attempts/{attempt}/jobs"
        jobs = [j for j in ci_timing.pages(api, path, "jobs") if j.get("run_attempt", attempt) == attempt]
        if len({j["id"] for j in jobs}) != len(jobs):
            raise ValueError("Job pages changed during collection. Run the report again.")
        attempts.append((run, jobs))

    try:
        inventory = list(ci_timing.pages(api, "actions/runners", "runners"))
    except (subprocess.SubprocessError, OSError, ValueError):
        inventory = None  # Job receipts remain useful without runner-list access.
    return report(attempts, inventory, datetime.now(timezone.utc))


def match_online(labels, runners):
    if not labels or runners is None:
        return None
    required = {label.casefold() for label in labels}
    return [r["name"] for r in runners if r["status"] == "online"
            and required.issubset(label.casefold() for label in r["labels"])]


def report(attempts, inventory, now):
    runners = None
    if inventory is not None:
        runners = sorted((dict(id=r["id"], name=r["name"], status=r["status"], busy=r["busy"],
                               labels=[label["name"] for label in r["labels"]], job=None)
                          for r in inventory), key=lambda r: r["name"])
    runs = []
    running = {}
    for run, receipts in attempts:
        timing = ci_timing.report(run, receipts, now)
        timings = {j["name"]: j for j in timing["jobs"]}
        jobs = []
        if timing["mode"] in ("full", "smoke"):
            prerequisites = ["post-merge", *(ci_timing.SHARDS if timing["mode"] == "full" else ["browser smoke"])]
            missing = [name for name in prerequisites if timings[name]["status"] == "unreported"]
            if missing and timings["browser"]["status"] in ("unreported", "queued", "waiting", "pending", "requested"):
                note = timings["browser"]["note"]
                timings["browser"]["note"] = f"{note} | unreported prerequisites: {', '.join(missing)}"
        for receipt in receipts:
            name, status = receipt["name"], receipt["status"]
            runner = receipt.get("runner_name") or None
            if runner and status == "in_progress":
                running.setdefault(runner, []).append((receipt.get("runner_id"), dict(
                    name=name, id=receipt["id"], run_id=run["id"], attempt=run["run_attempt"])))
            labels = receipt.get("labels") or []
            detail = timings.get(name, {})
            jobs.append(dict(id=receipt["id"], name=name, status=status, conclusion=receipt.get("conclusion"),
                             labels=labels, assigned_runner=runner, runner_group=receipt.get("runner_group_name") or None,
                             online_label_matches=match_online(labels, runners) if status == "queued" else None,
                             inferred_wait_seconds=detail.get("inferred_wait_seconds"), note=detail.get("note", "")))
        if not any(j["name"] == "browser" for j in jobs):
            gate = timings["browser"]
            jobs.append(dict(id=None, name="browser", status="unreported", conclusion=None, labels=[],
                             assigned_runner=None, runner_group=None, online_label_matches=None, inferred_wait_seconds=None,
                             note=gate["note"]))
        runs.append(dict(id=run["id"], attempt=run["run_attempt"], event=run["event"],
                         branch=run["head_branch"], prs=[p["number"] for p in run.get("pull_requests", [])],
                         status=run["status"], url=run["html_url"], jobs=jobs))

    for runner in runners or []:
        matches = [job for rid, job in running.get(runner["name"], []) if not rid or rid == runner["id"]]
        if runner["busy"] and len(matches) == 1:
            runner["job"] = matches[0]
    return dict(version=1, observed_at=now.isoformat(), runners=runners, runs=runs,
                dispatch_access="unknown")


def display(data):
    print(f"Observed {data['observed_at']}  |  CloudForge CI")
    if data["runners"] is None:
        print("Runner inventory unavailable. Online label matches are unknown.")
    elif not data["runners"]:
        print("No repository-visible self-hosted runners.")
    for runner in data["runners"] or []:
        activity = "idle"
        if runner["busy"]:
            job = runner["job"]
            activity = (f"busy on {job['name']} (run {job['run_id']}, attempt {job['attempt']})"
                        if job else "busy; job unknown")
        print(f"{runner['name']}  {runner['status']}  {activity}  [{', '.join(runner['labels'])}]")

    if not data["runs"]:
        print("No active CloudForge CI runs observed.")
    for run in data["runs"]:
        ref = ", ".join(f"PR #{number}" for number in run["prs"]) or run["branch"]
        print(f"\n{run['event']} {ref}  run {run['id']} attempt {run['attempt']}  {run['status']}  {run['url']}")
        for job in run["jobs"]:
            details = [job["note"]] if job["note"] else []
            if job["assigned_runner"]:
                details.append("runner " + job["assigned_runner"])
            if job["status"] == "queued":
                names = job["online_label_matches"]
                if names is None:
                    details.append("online self-hosted matches unknown")
                elif names:
                    details.append("online label matches: " + ", ".join(names))
                else:
                    details.append("no observed online self-hosted label match")
                wait = job["inferred_wait_seconds"]
                if wait is not None:
                    details.append(f"inferred wait {ci_timing.duration(wait)}")
            labels = ", ".join(job["labels"]) or "unknown"
            print(f"  {job['name']:20} {job['conclusion'] or job['status']:12} [{labels}]  {' | '.join(details)}".rstrip())
    print("\nLabel matches include busy runners. Runner-group access and dispatch eligibility are unknown.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = collect(lambda path: github_api(ci_timing.REPO, path))
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as exc:
        print(f"Runner queue report unavailable: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        display(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
