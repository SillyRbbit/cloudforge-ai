"""Select smoke testing only when the merged Git tree passed full PR verification."""
import json
import os
import re
import subprocess
from pathlib import Path

SHA = re.compile(r"[0-9a-f]{40}")


def select_checks(repo, commit, tree, api):
    pulls = api(f"commits/{commit}/pulls")
    merged = [pr for pr in pulls if pr["merged_at"] and pr["merge_commit_sha"] == commit
              and pr["base"]["ref"] == "main" and pr["base"]["repo"]["full_name"] == repo
              and (pr["head"]["repo"] or {}).get("full_name") == repo]
    if len(merged) != 1:
        return False, "No unique merged pull request from this repository matches the push."

    pr = merged[0]
    head = pr["head"]["sha"]
    if not SHA.fullmatch(head):
        return False, "The pull request head could not be verified."

    # Check the newest run, including incomplete and unsuccessful runs. An older
    # success must never override a newer failure for the same feature commit.
    runs = api(f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={head}&per_page=1")["workflow_runs"]
    if not runs:
        return False, "No pull request run was found."
    run = runs[0]
    if (run["event"] != "pull_request" or run["path"] != ".github/workflows/ci.yml"
            or run["head_sha"] != head or run["status"] != "completed" or run["conclusion"] != "success"
            or (run["head_repository"] or {}).get("full_name") != repo):
        return False, "The latest pull request run could not establish a full pass."

    jobs = api(f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs")["jobs"]
    passed = {job["name"]: job for job in jobs if job["conclusion"] == "success"}
    if not {"verify", "browser"} <= passed.keys():
        return False, "Both verification jobs must have passed in the same attempt."

    # The REST run head is the branch tip. The PR checkout actually tests
    # github.sha, a synthetic merge commit recorded in the full browser step.
    marker = re.compile(rf"Full browser suite for PR #{pr['number']} at ([0-9a-f]{{40}})")
    for step in passed["browser"]["steps"]:
        receipt = marker.fullmatch(step["name"])
        if step["conclusion"] == "success" and receipt:
            tested = api(f"git/commits/{receipt[1]}")
            parents = tested["parents"]
            if (tested["sha"] == receipt[1] and len(parents) == 2 and parents[1]["sha"] == head
                    and SHA.fullmatch(tree) and tested["tree"]["sha"] == tree):
                return True, f"PR #{pr['number']} run {run['id']} passed both jobs on merged tree {tree}."
    return False, "The full browser check did not prove that it tested the merged tree."


def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    commit = os.environ["GITHUB_SHA"]

    def api(path):
        result = subprocess.run(["gh", "api", f"repos/{repo}/{path}"], capture_output=True,
                                text=True, check=True, timeout=12)
        return json.loads(result.stdout)

    try:
        tree = subprocess.check_output(["git", "rev-parse", f"{commit}^{{tree}}"], text=True).strip()
        reuse, reason = select_checks(repo, commit, tree, api)
    except (subprocess.SubprocessError, OSError, KeyError, TypeError, ValueError) as exc:
        reuse, reason = False, f"GitHub evidence unavailable ({type(exc).__name__})."

    mode = "smoke" if reuse else "full"
    print(f"Post-merge checks: {mode}. {reason}")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        output.write(f"mode={mode}\n")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(f"**Post-merge checks: {mode}.** {reason}\n")


if __name__ == "__main__":
    main()
