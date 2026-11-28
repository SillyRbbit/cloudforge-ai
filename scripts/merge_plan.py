"""Read-only planning snapshot for CloudForge PRs targeting main."""
import argparse
from datetime import datetime, timezone
from functools import cache
import json
import re
import subprocess
import sys

from scripts.check_pr_ci import MAIN, check_pr
from scripts.ci_checks import SHA, github_api
from scripts.ci_timing import REPO, SHARDS, latest_run, pages, positive

API_ERRORS = (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError)


def open_pulls(api):
    pulls = {}
    page = 1
    while True:
        batch = api(f"pulls?state=open&base=main&sort=created&direction=asc&per_page=100&page={page}")
        for pr in batch:
            pulls[pr["number"]] = pr
        if len(batch) < 100:
            return pulls
        page += 1


def receipts(jobs):
    """Only an executing or executed browser-test step identifies an observed revision."""
    revisions = set()
    for job in jobs:
        if job["name"] not in SHARDS or job["status"] not in ("in_progress", "completed"):
            continue
        for step in job.get("steps", []):
            executed = step["status"] == "completed" and step["conclusion"] in ("success", "failure")
            if step["status"] != "in_progress" and not executed:
                continue
            marker = re.fullmatch(r"Full (browser shard \d+/\d+) at ([0-9a-f]{40})", step["name"])
            if marker and marker[1] == job["name"]:
                revisions.add(marker[2])
    return revisions


def blank(pr):
    return dict(number=pr["number"], title=pr["title"], draft=pr["draft"], head=pr["head"]["sha"],
                run=None, tested_revision=None, tested_base=None, base_state="unknown",
                guard="not checked", detail="", snapshot_stale=False)


def inspect(pr, main, api):
    row = blank(pr)
    number, head = row["number"], row["head"]
    try:
        run = latest_run(api, number)
        if run["head_sha"] != head:
            row.update(snapshot_stale=True, detail="PR head changed during run selection")
            return row
        row["run"] = {key: run[key] for key in ("id", "run_attempt", "html_url", "status", "conclusion")}
        path = f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs"
        jobs = list(pages(api, path, "jobs"))
        if any(j.get("run_attempt", run["run_attempt"]) != run["run_attempt"] for j in jobs):
            raise ValueError("Job attempt mismatch")
        if len({j["id"] for j in jobs}) != len(jobs):
            raise ValueError("Duplicate job across pages")
        revisions = receipts(jobs)
        if len(revisions) != 1:
            row["detail"] = "conflicting shard receipts" if revisions else "no executed shard receipt"
            return row
        revision = revisions.pop()
        row["tested_revision"] = revision
        commit = api(f"git/commits/{revision}")
        parents = [p["sha"] for p in commit["parents"]]
        if commit["sha"] != revision or len(parents) != 2 or parents[1] != head or not SHA.fullmatch(parents[0]):
            row["detail"] = "commit parents do not establish this PR head"
            return row
        row["tested_base"] = parents[0]
        row["base_state"] = "current" if parents[0] == main else "older"
        if (not row["draft"] and row["base_state"] == "current" and
                run["status"] == "completed" and run["conclusion"] == "success"):
            # The guard selects by head. Ensure its candidate is also the run
            # associated with this PR (two PRs can share a head).
            candidates = api(f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={head}&per_page=1")["workflow_runs"]
            if not candidates or (candidates[0]["id"], candidates[0]["run_attempt"]) != (run["id"], run["run_attempt"]):
                row["detail"] = "latest guard candidate differs from the reported PR run"
                return row
            passed, reason = check_pr(REPO, number, head, api)
            row["guard"] = "passed" if passed else "blocked"
            if not passed:
                row["detail"] = reason
    except API_ERRORS as exc:
        row["detail"] = str(exc) if isinstance(exc, ValueError) else f"evidence unavailable ({type(exc).__name__})"
    return row


def collect(api, selected=None):
    # Keep the guard's exact first jobs page and commit lookups shared with the
    # report. Main and the final open-PR inventory deliberately bypass this cache.
    cached = cache(api)

    def evidence(path):
        if path == MAIN:
            return api(path)
        if path.endswith("/jobs?per_page=100"):
            path += "&page=1"
        return cached(path)

    main = api(MAIN)["object"]["sha"]
    initial = open_pulls(api)
    rows = {n: inspect(pr, main, evidence) for n, pr in initial.items()}
    final = open_pulls(api)
    final_main = api(MAIN)["object"]["sha"]
    if selected is not None and selected not in final:
        raise ValueError(f"#{selected} is not an open PR targeting main.")
    result = []
    for n, pr in sorted(final.items()):
        row = rows.get(n)
        changed = row is None or (row["head"], row["draft"]) != (pr["head"]["sha"], pr["draft"])
        if changed:
            row = blank(pr)
        if changed or main != final_main:
            row.update(snapshot_stale=True, base_state="unknown", guard="not checked",
                       detail="main or PR changed during collection; refresh the report")
        result.append(row)
    choices = [row["number"] for row in result if row["guard"] == "passed"]
    scenarios = []
    for n in ([selected] if selected is not None else choices):
        affected = [row["number"] for row in result if row["number"] != n and row["base_state"] == "current"]
        unknown = [row["number"] for row in result if row["number"] != n and row["base_state"] == "unknown"]
        scenarios.append(dict(if_merged=n, would_become_stale=affected, unknown_base=unknown))
    return dict(observed_at=datetime.now(timezone.utc).isoformat(), main_sha=final_main,
                pull_requests=result, guard_passed=choices, hypothetical=scenarios)


def numbers(values):
    return ", ".join(f"#{n}" for n in values) or "none"


def display(data):
    print(f"main {data['main_sha']}   observed {data['observed_at']}")
    for row in data["pull_requests"]:
        run = row["run"]
        state = (run["conclusion"] or run["status"]) if run else "unknown"
        kind = "draft" if row["draft"] else "open"
        print(f"#{row['number']} {kind}  {row['head'][:12]}  {state}  base {row['base_state']}"
              f"  guard {row['guard']}  {row['title']}")
        if run:
            print(f"  {run['html_url']}/attempts/{run['run_attempt']}")
        if row["detail"]:
            print("  " + row["detail"])
    print("Guard passed in this snapshot: " + numbers(data["guard_passed"]))
    for case in data["hypothetical"]:
        print(f"If #{case['if_merged']} lands: newly stale {numbers(case['would_become_stale'])}"
              f" | unknown base {numbers(case['unknown_base'])}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--if-merged", type=positive, metavar="OPEN_PR")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        data = collect(lambda path: github_api(REPO, path), args.if_merged)
    except API_ERRORS as exc:
        print(f"Merge plan unavailable: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        display(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
