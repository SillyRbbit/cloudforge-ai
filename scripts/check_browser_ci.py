"""The stable browser check succeeds only with complete browser evidence."""
import os
import subprocess

from scripts.ci_checks import browser_revision, github_api, run_jobs, successful_job


def check_browser(jobs, mode, sha, matrix_result):
    if matrix_result != "success":
        return False
    if mode == "full":
        return browser_revision(jobs) == sha
    if mode == "smoke":
        job = successful_job(jobs, "browser smoke")
        return job is not None and any(
            step["name"] == "Start the merged app and sign in"
            and step["status"] == "completed" and step["conclusion"] == "success"
            for step in job["steps"])
    return False


def main():
    try:
        jobs = run_jobs({"id": os.environ["GITHUB_RUN_ID"], "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"]},
                        lambda path: github_api(os.environ["GITHUB_REPOSITORY"], path))
        passed = check_browser(jobs, os.environ["BROWSER_MODE"], os.environ["GITHUB_SHA"],
                               os.environ["BROWSER_MATRIX_RESULT"])
    except (subprocess.SubprocessError, OSError, KeyError, TypeError, ValueError) as exc:
        print(f"Browser evidence unavailable ({type(exc).__name__}).")
        return 1
    print("All required browser checks passed." if passed else "Browser checks are incomplete or unsuccessful.")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
