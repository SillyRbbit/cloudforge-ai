"""Select smoke testing only when the merged Git tree passed full PR verification."""
import os
import subprocess
from pathlib import Path

from scripts.ci_checks import SHA, full_run_revision, github_api, latest_pr_run, run_jobs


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
    run = latest_pr_run(repo, head, api)
    if run is None:
        return False, "The latest pull request run could not establish a full pass."

    revision = full_run_revision(run_jobs(run, api))
    if revision is None:
        return False, "Verification, browser gate and all four shards must pass in the same attempt."

    # The REST run head is the branch tip. The PR checkout actually tests
    # github.sha, a synthetic merge commit recorded in every full shard step.
    tested = api(f"git/commits/{revision}")
    parents = tested["parents"]
    if (tested["sha"] == revision and len(parents) == 2 and parents[1]["sha"] == head
            and SHA.fullmatch(tree) and tested["tree"]["sha"] == tree):
        return True, f"PR #{pr['number']} run {run['id']} passed verification and all four shards on merged tree {tree}."
    return False, "The full browser check did not prove that it tested the merged tree."


def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    commit = os.environ["GITHUB_SHA"]

    def api(path):
        return github_api(repo, path)

    try:
        tree = subprocess.check_output(["git", "rev-parse", f"{commit}^{{tree}}"], text=True).strip()
        reuse, reason = select_checks(repo, commit, tree, api)
    except (subprocess.SubprocessError, OSError, KeyError, TypeError, ValueError) as exc:
        reuse, reason = False, f"GitHub evidence unavailable ({type(exc).__name__})."

    mode = "smoke" if reuse else "full"
    print(f"Post-merge checks: {mode}. {reason}")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        output.write(f"mode={mode}\n")
        output.write("shards=[1]\n" if reuse else "shards=[1,2,3,4]\n")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(f"**Post-merge checks: {mode}.** {reason}\n")


if __name__ == "__main__":
    main()
