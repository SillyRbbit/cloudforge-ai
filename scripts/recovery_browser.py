"""Private loopback resources for the opt-in Chromium recovery journey."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
STAGES = (
    "Browser prerequisites (requires installed Node.js, Next.js, Playwright and matching Chromium)",
    "Isolated production build and API rewrite",
    "Visible browser sign-in",
    "Original browser bookmarks",
    "Visible submitted grade on open and reload",
    "Visible unfinished draft on open and reload",
)


class BrowserError(Exception):
    """Only stage labels from STAGES may reach the terminal."""


@contextmanager
def listener():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        yield sock


def origin(sock):
    return f"http://127.0.0.1:{sock.getsockname()[1]}"


def expectations(pinned, result, draft):
    question = draft[1]["questions"][0]
    answer = next(o["text"] for o in question["options"] if o["id"] == question["selected_option_id"])
    return {
        "enrollment": pinned[-1], "result": result[1]["id"], "draft": draft[1]["id"],
        "score": result[1]["score"], "total": result[1]["total"],
        "question": question["prompt"], "answer": answer, "deadline": draft[1]["deadline_at"],
    }


def visit(app, workspace, sock, api_url, credentials, expected, bookmarks=None):
    mode = "capture" if bookmarks is None else "reopen"
    run = workspace / mode
    run.mkdir(mode=0o700)
    node = shutil.which("node")
    if not node:
        raise BrowserError(STAGES[0])
    cache = Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache")
    if sys.platform != "darwin":
        cache = Path(os.environ.get("XDG_CACHE_HOME", cache))
    env = {
        "HOME": str(run), "TMPDIR": str(run), "TMP": str(run), "TEMP": str(run),
        "PATH": os.path.dirname(node) + os.pathsep + os.defpath,
        "NODE_ENV": "production", "CI": "1", "NEXT_TELEMETRY_DISABLED": "1",
        "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH", str(cache / "ms-playwright")),
        "CLOUDFORGE_API_URL": api_url,
    }
    command = [node, str(ROOT / "scripts/recovery-browser.mjs"), mode, str(app), str(run),
               str(sock.fileno()), origin(sock)]
    payload = json.dumps({"credentials": credentials, "expected": expected, "bookmarks": bookmarks})
    with subprocess.Popen(command, env=env, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, pass_fds=(sock.fileno(),), start_new_session=True) as child:
        try:
            child.communicate(payload.encode(), timeout=210)
        except BaseException as error:
            # The worker closes Chromium on SIGTERM. Give it a bounded grace
            # period, then reap any outstanding build workers in its own group.
            try:
                os.killpg(child.pid, signal.SIGTERM)
                child.wait(timeout=5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                pass
            finally:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait(timeout=5)
            if isinstance(error, subprocess.TimeoutExpired):
                raise BrowserError("Browser build or journey timed out") from None
            raise
    if child.returncode:
        index = child.returncode - 10
        raise BrowserError(STAGES[index] if 0 <= index < len(STAGES) else "Browser worker")
    if mode == "capture":
        paths = json.loads((run / "bookmarks.json").read_text())
        for key in ("result", "draft"):
            if paths[key] != f"/#enrollments/{expected['enrollment']}/attempts/{expected[key]}":
                raise BrowserError(STAGES[3])
        return paths
