"""Reopen synthetic learner work through an API restored from a fresh backup."""
import argparse
from dataclasses import dataclass
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

import httpx

if __package__:
    from . import backup_recovery, recovery_browser, recovery_postgres
else:  # Also support direct invocation of this script.
    import backup_recovery
    import recovery_browser
    import recovery_postgres


ROOT = Path(__file__).resolve().parents[1]
LEARNER = "cloudforge.sqlite3"
REGISTRY = "certification-packages.sqlite3"
EDITION = ("microsoft", "ai-103", "2026-04-16")
EDITION_FIELDS = ("vendor_id", "certification_id", "exam_version")
LESSON = "evaluate-grounded-answers"


class RehearsalError(Exception):
    """A diagnostic safe to print."""


def require(condition):
    if not condition:
        raise ValueError("Required recovery evidence was absent or different")


@contextmanager
def stage(label, *, report=True):
    try:
        yield
    except Exception:
        # HTTP responses, child errors and assessment evidence can be private.
        raise RehearsalError(label) from None
    if report:
        print(f"PASS {label}", flush=True)


def environment(workspace, data):
    return {
        "PATH": os.defpath,
        "HOME": str(workspace),
        "TMPDIR": str(workspace),
        "CLOUDFORGE_DATABASE_URL": f"sqlite:///{data / LEARNER}",
        "CLOUDFORGE_PACKAGE_REGISTRY": str(data / REGISTRY),
        "KUBECONFIG": os.devnull,
    }


def command(args, cwd, env):
    # The backup CLI may be waiting on git archive. On timeout or interrupt,
    # stop the entire private process group before removing its workspace.
    with subprocess.Popen([sys.executable, "-B", *args], cwd=cwd, env=env, start_new_session=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as child:
        try:
            status = child.wait(timeout=150)
        except BaseException:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait(timeout=5)
            raise
        require(status == 0)


# Isolated mode excludes the calling checkout from the import path. Check the
# resolved module too, since installed dependencies may include editable packages.
SERVE = """
import os
from pathlib import Path
import sys
import uvicorn
api = Path.cwd()
sys.path.insert(0, str(api))
from cloudforge.main import app
if Path(sys.modules['cloudforge.main'].__file__).resolve() != api / 'cloudforge/main.py':
    raise RuntimeError('Unexpected application source')
if expected := os.environ.get("PGDATABASE"):
    with app.state.engine.connect() as db:
        if db.exec_driver_sql("SELECT current_database()").scalar_one() != expected:
            raise RuntimeError("Unexpected PostgreSQL database")
uvicorn.run(app, fd=int(sys.argv[1]), access_log=False, log_level='critical')
"""


@contextmanager
def api(app_root, env):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        fd = listener.fileno()
        origins = [origin]
        if web_origin := env.get("CLOUDFORGE_ALLOWED_ORIGINS"):
            origins.append(web_origin)
        proc = subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", SERVE, str(fd)],
            cwd=app_root / "services/api", pass_fds=(fd,),
            env={**env, "CLOUDFORGE_ALLOWED_ORIGINS": ",".join(origins)}, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            with httpx.Client(base_url=origin, headers={"Origin": origin},
                              trust_env=False, timeout=3) as client:
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and proc.poll() is None:
                    try:
                        if client.get("/health", timeout=0.3).raise_for_status().json() == {"status": "ok"}:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.05)
                else:
                    raise ValueError("API startup failed")
                yield client
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


def get(client, path):
    return client.get(path).raise_for_status().json()


def authenticate(client, credentials, *, setup=False):
    session = get(client, "/v1/auth/session")
    require(session["user"] is None and session["setup_required"] is setup)
    client.headers["X-CSRF-Token"] = session["csrf_token"]
    if setup:
        response = client.post("/v1/auth/setup", json={**credentials, "display_name": "Rehearsal"})
    else:
        response = client.post("/v1/auth/login", json=credentials)
    authenticated = response.raise_for_status().json()
    client.headers["X-CSRF-Token"] = authenticated["csrf_token"]
    return authenticated["user"]


def release(course):
    return tuple(course[key] for key in (*EDITION_FIELDS, "enrolled_revision", "enrollment_id"))


def evidence(attempt):
    # Health checks and reads advance the server clock. Only compare saved fields.
    fields = ("id", "pack_id", "pack_revision", "lesson_id", "lesson_revision", "status",
              "revision", "started_at", "deadline_at", "submitted_at", "score", "total",
              "questions", "review")
    return {key: attempt[key] for key in fields}


@dataclass(frozen=True)
class Coaching:
    coach_link: str
    plan_link: str
    activity: dict
    session_revision: int
    weekly_minutes: int
    block: dict
    plan_revision: int


COACH_SCOPE = "planning"


def book_coaching(client, base):
    coach_link = f"{base}/coach?scope={COACH_SCOPE}"
    plan_link = base + "/study-plan"

    def choose(view, action, **values):
        payload = dict(command=action, decision_key=view["decision_key"],
                       session_revision=view["session_revision"], **values)
        return client.post(coach_link, json=payload).raise_for_status().json()

    first = get(client, coach_link)
    require(first["active"] is None and not first["blocks"])
    started = choose(first, "start")
    budget = choose(started, "budget", weekly_minutes=30)
    day = min(budget["dates"])
    accepted = choose(budget, "plan", scheduled_date=day)

    coach = get(client, coach_link)
    plan = get(client, plan_link)
    block, = accepted["blocks"]
    require(block["id"] and block["scheduled_date"] == day)
    require(block["activity"] == first["recommendation"] == started["active"] == coach["active"])
    require(coach["blocks"] == plan["coach_blocks"] == [block])
    require(coach["session_revision"] == accepted["session_revision"] > 0
            and coach["weekly_minutes"] == 30 and plan["revision"] > 0)
    return Coaching(coach_link, plan_link, coach["active"], coach["session_revision"],
                    coach["weekly_minutes"], block, plan["revision"])


def stored_session(data, pg, database):
    # The learner API exposes the saved activity and revision but omits the internal ID and scope.
    query = "SELECT id, enrollment_id, state ->> 'scope' FROM coach_sessions WHERE status = 'active'"
    if pg:
        rows = pg.cli("exec", "--user", "postgres", pg.container, "psql", "-XAt",
                      "-v", "ON_ERROR_STOP=1", "-d", database, "-c", query).splitlines()
        row, = rows
        return tuple(row.split("|"))
    with backup_recovery.sqlite_read(data / LEARNER) as db:
        row, = db.execute(query)
        return row


def verify_coaching(client, saved):
    # Read both views before repeating either, so cross-view changes are detectable.
    for repeated in (False, True):
        with stage("API coach continuity", report=repeated):
            coach = get(client, saved.coach_link)
            require(coach["active"] == saved.activity and coach["session_revision"] == saved.session_revision
                    and coach["weekly_minutes"] == saved.weekly_minutes)
        with stage("API study-plan continuity", report=repeated):
            plan = get(client, saved.plan_link)
            require(plan["revision"] == saved.plan_revision
                    and plan.get("coach_blocks") == coach["blocks"] == [saved.block])


def seed(client, *, lesson_id=LESSON):
    course = next(c for c in get(client, "/v1/certifications")["courses"]
                  if tuple(c[k] for k in EDITION_FIELDS) == EDITION)
    fields = (*EDITION_FIELDS, "package_revision", "generation")
    enrolled = client.post("/v1/enrollments", json={k: course[k] for k in fields}).raise_for_status().json()
    enrollment_id = enrolled["enrollment_id"]
    base = f"/v1/enrollments/{enrollment_id}"
    coaching = book_coaching(client, base)
    lesson_link = f"{base}/lessons/{lesson_id}"
    lesson = get(client, lesson_link)
    attempts = []
    for submit in (True, False):
        attempt = client.post(base + "/attempts", json={"lesson_id": lesson_id},
                              headers={"Idempotency-Key": secrets.token_hex(16)}).raise_for_status().json()
        link = base + "/attempts/" + attempt["id"]
        question = attempt["questions"][0]
        option = question["options"][0]["id"]
        updated = client.put(link + "/responses/" + question["id"],
                             json={"option_id": option, "revision": attempt["revision"]}).raise_for_status().json()
        require(updated["questions"][0]["selected_option_id"] == option)
        if submit:
            client.post(link + "/submit", json={"revision": updated["revision"]}).raise_for_status()
        attempts.append(link)

    result, draft = [(link, evidence(get(client, link))) for link in attempts]
    progress_link = base + "/progress"
    pinned = release(get(client, progress_link)["course"])
    require(pinned == (*EDITION, 3, enrollment_id))
    require(result[0] != draft[0] and result[1]["status"] == "submitted"
            and isinstance(result[1]["score"], int) and result[1]["total"] > 0)
    require(draft[1]["status"] == "in_progress" and draft[1]["questions"][0]["selected_option_id"]
            and draft[1]["deadline_at"])
    return progress_link, pinned, lesson_link, lesson, result, draft, coaching


def backup(env, *args):
    command([str(ROOT / "scripts/backup_recovery.py"), *args], ROOT, env)


def rehearse(browser=False, postgres=False):
    with tempfile.TemporaryDirectory(prefix="cloudforge-rehearsal-") as temporary, ExitStack() as lifetime:
        workspace = Path(temporary).resolve()
        data = workspace / "source"
        data.mkdir(mode=0o700)
        env = environment(workspace, data)
        pg = lifetime.enter_context(recovery_postgres.disposable_server(workspace)) if postgres else None
        if pg:
            env.update(pg.environment(pg.source))
        credentials = {"email": "owner@example.test", "password": secrets.token_urlsafe(32)}
        with ExitStack() as source:
            if browser:
                web = source.enter_context(recovery_browser.listener())
                env["CLOUDFORGE_ALLOWED_ORIGINS"] = recovery_browser.origin(web)
            with stage("Synthetic owner, enrollment, result and draft"):
                command(["-m", "cloudforge", "init-db"], ROOT / "services/api", env)
                command(["scripts/install-ai103-pilot.py", "--revision", "3", "--registry", data / REGISTRY], ROOT, env)
                client = source.enter_context(api(ROOT, env))
                owner = authenticate(client, credentials, setup=True)
                progress, pinned, lesson_link, lesson, result, draft, coaching = seed(client)
                session = stored_session(data, pg, pg.source if pg else None)
                require(session[0] and session[1:] == (pinned[-1], COACH_SCOPE))
            if browser:
                expected = recovery_browser.expectations(pinned, result, draft)
                bookmarks = recovery_browser.visit(ROOT, workspace, web, str(client.base_url).rstrip("/"),
                                                   credentials, expected)
                print("PASS Original result and draft bookmarks captured from the website", flush=True)
        # The source API has exited and both one-shot writers have completed.
        bundle = workspace / "bundle"
        with stage("Bundle integrity"):
            engine_args = ["--postgres"] if pg else ["--sqlite", data / LEARNER]
            backup(env, "create", bundle, *engine_args, "--registry", data / REGISTRY,
                   "--app-root", ROOT, "--writers-stopped")
            backup(env, "verify", bundle)
        destination = workspace / "restored"
        app = destination / "application"
        restored = app / ".data"
        with stage("Restore"):
            backup(env, "restore", bundle, destination)
            shutil.rmtree(data)
            learner_file = "learner.dump" if pg else LEARNER
            require((restored / learner_file).is_file() and (restored / REGISTRY).is_file())
        if pg:
            with stage("PostgreSQL dump restored into a new empty database"):
                pg.restore(restored / "learner.dump")
            with stage("Source PostgreSQL database and registry unavailable"):
                pg.retire_source()
                require(not data.exists())

        with ExitStack() as resources:
            restored_env = environment(workspace, restored)
            if pg:
                restored_env.update(pg.environment(pg.target))
            if browser:
                web = resources.enter_context(recovery_browser.listener())
                restored_env["CLOUDFORGE_ALLOWED_ORIGINS"] = recovery_browser.origin(web)
            with stage("Archived API and fresh sign-in"):
                client = resources.enter_context(api(app, restored_env))
                require(authenticate(client, credentials) == owner)
            with stage("Enrollment and pinned registry lesson"):
                require(release(get(client, progress)["course"]) == pinned)
                require(get(client, lesson_link) == lesson)
            with stage("Historical result"):
                require(evidence(get(client, result[0])) == result[1])
            with stage("Draft continuity"):
                require(evidence(get(client, draft[0])) == draft[1])
            verify_coaching(client, coaching)
            with stage("Stored active coach session ID, enrollment and scope"):
                require(stored_session(restored, pg, pg.target if pg else None) == session)
            if browser:
                recovery_browser.visit(app, workspace, web, str(client.base_url).rstrip("/"),
                                       credentials, expected, bookmarks)
                print("PASS Browser sign-in, submitted grade and selected draft answer on open and reload", flush=True)
                with stage("After browsing, API enrollment, release and both saved attempts match the originals"):
                    require(release(get(client, progress)["course"]) == pinned)
                    for link, original in (result, draft):
                        require(evidence(get(client, link)) == original)


def interrupt(_signum, _frame):
    raise KeyboardInterrupt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", action="store_true", help="Use disposable PostgreSQL 16 instead of SQLite")
    parser.add_argument("--browser", action="store_true", help="Also reopen both bookmarks in installed Chromium")
    args = parser.parse_args(argv)
    engine = "PostgreSQL" if args.postgres else "SQLite"
    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        rehearse(browser=args.browser, postgres=args.postgres)
    except (RehearsalError, recovery_browser.BrowserError, recovery_postgres.PostgresError) as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(f"Interrupted {engine} rehearsal", file=sys.stderr)
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous)
    scope = "API and browser" if args.browser else "API"
    print(f"{engine} {scope} recovery passed using synthetic data.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
