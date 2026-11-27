"""Read-only pre-merge guard. A watcher exiting is not proof of a full pass."""
import argparse
import subprocess

from scripts.ci_checks import SHA, full_run_revision, github_api, latest_pr_run, run_jobs


def check_pr(repo, number, head, api):
    if not SHA.fullmatch(head):
        return False, "Supply the full expected PR head SHA."
    pr = api(f"pulls/{number}")
    if (pr["state"] != "open" or pr["head"]["sha"] != head
            or (pr["head"]["repo"] or {}).get("full_name") != repo
            or pr["base"]["ref"] != "main" or pr["base"]["repo"]["full_name"] != repo):
        return False, "The open same-repository PR no longer matches the expected head and base."
    run = latest_pr_run(repo, head, api)
    if run is None:
        return False, "The latest PR workflow has not explicitly succeeded."
    revision = full_run_revision(run_jobs(run, api))
    if revision is None:
        return False, "Verification, browser gate and all four shards must explicitly succeed."
    tested = api(f"git/commits/{revision}")
    if (tested["sha"] != revision or [p["sha"] for p in tested["parents"]]
            != [pr["base"]["sha"], head]):
        return False, "The tested merge does not contain the current PR base and expected head."
    return True, f"PR #{number} at {head}: full CI passed in run {run['id']}, attempt {run['run_attempt']}."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--head", required=True)
    parser.add_argument("--repo", required=True, help="GitHub owner/repository")
    args = parser.parse_args()
    try:
        passed, reason = check_pr(args.repo, args.number, args.head, lambda path: github_api(args.repo, path))
    except (subprocess.SubprocessError, OSError, KeyError, TypeError, ValueError) as exc:
        passed, reason = False, f"CI evidence unavailable ({type(exc).__name__})."
    print(reason)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
