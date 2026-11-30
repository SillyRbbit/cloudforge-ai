"""Wait quietly for one CloudForge CI result using read-only GitHub requests."""
import argparse
from functools import cache
import json
import re
import subprocess
import time
from urllib.parse import urlencode

from scripts.check_browser_ci import check_browser
from scripts.check_pr_ci import MAIN
from scripts.ci_checks import SHA, full_run_revision, github_api, run_jobs, successful_job
from scripts.ci_timing import REPO, WORKFLOW, positive
from scripts.merge_plan import receipts

EXIT_CODES = {"passed": 0, "failed": 1, "head_changed": 2, "base_changed": 2,
              "unavailable": 3, "timeout": 3, "interrupted": 130}
API_ERRORS = (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError)


class EvidenceError(ValueError):
    """A known mismatch in the GitHub evidence."""


class Watch:
    def __init__(self, api, repo, head, pr=None, base=None):
        self.api = api
        self.repo = repo
        self.head = head
        self.pr = pr
        self.base = base
        self.event = "pull_request" if pr is not None else "push"
        self.scope = {"repo": repo, "pr": pr, "expected_head": head, "expected_base": base}
        self.details = self.scope.copy()
        query = urlencode({"event": self.event, "head_sha": head, "per_page": 1})
        self.run_path = f"actions/workflows/ci.yml/runs?{query}"
        # A synthetic commit's parents are immutable. Reuse only this evidence.
        self.commit = cache(lambda sha: api(f"git/commits/{sha}"))

    def result(self, status, reason):
        return {"event": status, **self.details, "reason": reason}

    def pr_refs(self):
        pr = self.api(f"pulls/{self.pr}")
        head, base = pr["head"], pr["base"]
        if (pr["state"] != "open" or (head["repo"] or {}).get("full_name") != self.repo
                or base["repo"]["full_name"] != self.repo or base["ref"] != "main"):
            raise EvidenceError("Expected an open same-repository pull request targeting main.")
        if not SHA.fullmatch(head["sha"]) or not SHA.fullmatch(base["sha"]):
            raise EvidenceError("GitHub did not return valid PR refs.")
        self.details.update(pr_head=head["sha"], pr_base=base["sha"])
        if head["sha"] != self.head:
            return self.result("head_changed", "The PR head changed."), head["ref"]

        ref = self.api(MAIN)
        live = ref["object"]["sha"]
        if ref["ref"] != "refs/heads/main" or ref["object"]["type"] != "commit" or not SHA.fullmatch(live):
            raise EvidenceError("GitHub did not return a valid main ref.")
        self.details["live_base"] = live
        if live != self.base or base["sha"] != self.base:
            return self.result("base_changed", "The base differs from the expected main commit."), head["ref"]
        return None, head["ref"]

    def latest_run(self, branch):
        runs = self.api(self.run_path)["workflow_runs"]
        if not runs:
            return None
        run = runs[0]
        associations = run["pull_requests"]
        if (run["event"] != self.event or run["path"] != WORKFLOW or run["head_sha"] != self.head
                or (run["head_repository"] or {}).get("full_name") != self.repo
                or run["head_branch"] != branch
                or (self.pr is not None and associations
                    and not any(pr["number"] == self.pr for pr in associations))):
            raise EvidenceError("The latest workflow does not match the requested PR or main push.")
        return run

    def tested_refs(self, revision):
        tested = self.commit(revision)
        parents = [parent["sha"] for parent in tested["parents"]]
        if tested["sha"] != revision or len(parents) != 2 or not all(SHA.fullmatch(sha) for sha in parents):
            raise EvidenceError("The shard receipt does not identify a two-parent PR merge commit.")
        tested_base, tested_head = parents
        self.details.update(tested_commit=revision, tested_base=tested_base, tested_head=tested_head)
        if tested_head != self.head:
            return self.result("head_changed", "The shard tested a different PR head.")
        if tested_base != self.base:
            return self.result("base_changed", "The shard tested a different base commit.")
        return None

    def poll(self):
        self.details = self.scope.copy()
        branch = "main"
        if self.pr is not None:
            change, branch = self.pr_refs()
            if change:
                return change
        run = self.latest_run(branch)
        if run is None:
            return None
        self.details.update(run_id=run["id"], attempt=run["run_attempt"],
                            run_url=f"https://github.com/{self.repo}/actions/runs/{run['id']}",
                            conclusion=run["conclusion"])
        completed = run["status"] == "completed"
        jobs = []
        if self.pr is not None or (completed and run["conclusion"] == "success"):
            jobs = run_jobs(run, self.api)
            if any(job.get("run_attempt", run["run_attempt"]) != run["run_attempt"] for job in jobs):
                raise EvidenceError("GitHub returned jobs from a different workflow attempt.")
        if self.pr is not None:
            revisions = receipts(jobs)
            if len(revisions) > 1:
                raise EvidenceError("The browser shards report conflicting tested commits.")
            if revisions:
                change = self.tested_refs(revisions.pop())
                if change:
                    return change
        if not completed:
            return None

        # A newer run or rerun can appear while we read the jobs for this one.
        latest = self.latest_run(branch)
        if latest is None or any(latest[key] != run[key] for key in ("id", "run_attempt", "status", "conclusion")):
            return None
        if self.pr is not None:
            change, _ = self.pr_refs()
            if change:
                return change
        if run["conclusion"] != "success":
            return self.result("failed", "The selected workflow completed without success.")
        if self.pr is not None:
            revision = full_run_revision(jobs)
            if revision is None:
                return self.result("failed", "Required verification or browser receipts are incomplete.")
            change = self.tested_refs(revision)
            if change:
                return change
        elif not successful_job(jobs, "post-merge") or not (
                full_run_revision(jobs) == self.head
                or (successful_job(jobs, "browser") and check_browser(jobs, "smoke", self.head, "success"))):
            return self.result("failed", "Required post-merge and browser receipts are incomplete.")
        return self.result("passed", "The selected CI workflow passed.")


def wait_for_result(watch, interval, timeout, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + timeout
    failures = 0
    while True:
        try:
            result = watch.poll()
            if result is not None:
                return result
            failures = 0
        except API_ERRORS as exc:
            failures += 1
            if failures == 3:
                reason = str(exc) if isinstance(exc, EvidenceError) else f"GitHub evidence unavailable ({type(exc).__name__})."
                return watch.result("unavailable", reason)
        remaining = deadline - clock()
        if remaining <= 0:
            return watch.result("timeout", "The watcher reached its time limit.")
        sleep(min(interval, remaining))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--pr", type=positive, metavar="NUMBER", help="watch an open PR targeting main")
    target.add_argument("--post-merge", metavar="SHA", help="watch a main push for this exact merge commit")
    parser.add_argument("--head", metavar="SHA", help="expected full PR head SHA")
    parser.add_argument("--base", metavar="SHA", help="expected full main SHA")
    parser.add_argument("--repo", default=REPO)
    parser.add_argument("--poll-seconds", type=positive, default=45)
    parser.add_argument("--timeout-seconds", type=positive, default=7200)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo, re.ASCII):
        parser.error("--repo must be owner/repository")
    if args.pr is not None:
        if not SHA.fullmatch(args.head or "") or not SHA.fullmatch(args.base or ""):
            parser.error("--pr requires full --head and --base SHAs")
    elif not SHA.fullmatch(args.post_merge) or args.head is not None or args.base is not None:
        parser.error("--post-merge requires a full SHA and takes neither --head nor --base")
    watch = Watch(lambda path: github_api(args.repo, path), args.repo, args.head or args.post_merge, args.pr, args.base)
    try:
        result = wait_for_result(watch, args.poll_seconds, args.timeout_seconds)
    except KeyboardInterrupt:
        result = watch.result("interrupted", "The watcher was interrupted.")
    print(json.dumps(result, separators=(",", ":")), flush=True)
    return EXIT_CODES[result["event"]]


if __name__ == "__main__":
    raise SystemExit(main())
