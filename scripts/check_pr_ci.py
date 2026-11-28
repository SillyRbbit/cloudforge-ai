"""Read-only pre-merge guard. A watcher exiting is not proof of a full pass."""
import argparse
import subprocess

from scripts.ci_checks import SHA, full_run_revision, github_api, latest_pr_run, run_jobs


MAIN = "git/ref/heads/main"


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
    parents = [p["sha"] for p in tested["parents"]]
    if tested["sha"] != revision or len(parents) != 2 or parents[1] != head or not SHA.fullmatch(parents[0]):
        return False, "The tested merge does not establish a base and the expected PR head."
    tested_base = parents[0]
    try:
        ref = api(MAIN)
        live_base = ref["object"]["sha"]
        if ref["ref"] != "refs/heads/main" or ref["object"]["type"] != "commit" or not SHA.fullmatch(live_base):
            return False, "GitHub did not return a valid commit for refs/heads/main."
    except (subprocess.SubprocessError, OSError, KeyError, TypeError, ValueError) as exc:
        return False, f"Cannot verify refs/heads/main ({type(exc).__name__})."
    if tested_base != live_base:
        return False, (f"CI tested base {tested_base}, but main is now {live_base}. "
                       "Update the PR branch with the latest main, wait for fresh full PR CI, "
                       "then run the guard with the new full head SHA.")
    if tested_base != pr["base"]["sha"]:
        return False, "The tested merge does not match the base reported by the PR."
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
