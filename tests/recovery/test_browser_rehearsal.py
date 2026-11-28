"""Opt-in fault injections using the real restored site and installed Chromium."""
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time

import pytest

from scripts import rehearse_recovery as rehearsal
from scripts import recovery_browser


@pytest.mark.parametrize(("fault", "failure"), [
    ("broken bookmark", "Original browser bookmarks"),
    ("unreachable API", "Visible browser sign-in"),
    ("wrong grade", "Visible submitted grade on open and reload"),
])
def test_browser_evidence_required(fault, failure, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    original_visit = recovery_browser.visit

    def inject(app, workspace, sock, api_url, credentials, expected, bookmarks=None):
        if bookmarks is not None:
            assert not (workspace / "source").exists()
            if fault == "broken bookmark":
                bookmarks = {**bookmarks, "result": bookmarks["draft"]}
            elif fault == "unreachable API":
                # A reserved, non-listening TCP port makes the restored API
                # unreachable through the frontend without risking another server.
                with socket.socket() as offline:
                    offline.bind(("127.0.0.1", 0))
                    return original_visit(app, workspace, sock, recovery_browser.origin(offline),
                                          credentials, expected, bookmarks)
            else:
                expected = {**expected, "score": expected["score"] + 1}
        return original_visit(app, workspace, sock, api_url, credentials, expected, bookmarks)

    monkeypatch.setattr(recovery_browser, "visit", inject)
    assert rehearsal.main(["--browser"]) == 1
    output = capsys.readouterr()
    assert output.err == f"FAIL {failure}\n"
    assert "PASS Draft continuity" in output.out  # All direct API checks passed before injection.
    assert "SQLite API and browser recovery passed" not in output.out
    assert list(tmp_path.iterdir()) == []


def test_absent_chromium_is_actionable(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    cache = tmp_path / "empty-browser-cache"
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(cache))
    assert rehearsal.main(["--browser"]) == 1
    output = capsys.readouterr()
    assert output.err == f"FAIL {recovery_browser.STAGES[0]}\n"
    assert "PASS Bundle integrity" not in output.out
    assert not list(tmp_path.iterdir())


def test_browser_interrupt_releases_workspace_and_listener(tmp_path):
    # The private web listener and Chromium profile exist before Next finishes its
    # production build. Signal only the coordinator while both children are live.
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    port_file = tmp_path / "port"
    harness = """
from pathlib import Path
import sys
from scripts import rehearse_recovery as r
original = r.recovery_browser.visit
port_file = Path(sys.argv.pop())
def report_port(app, workspace, sock, *args, **kwargs):
    port_file.write_text(str(sock.getsockname()[1]))
    return original(app, workspace, sock, *args, **kwargs)
r.recovery_browser.visit = report_port
sys.exit(r.main(['--browser']))
"""
    with subprocess.Popen([sys.executable, "-B", "-c", harness, str(port_file)],
                          cwd=rehearsal.ROOT, env={**os.environ, "TMPDIR": str(scratch)},
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) as child:
        try:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline and child.poll() is None:
                if list(scratch.glob("cloudforge-rehearsal-*/capture/playwright_chromiumdev_profile-*")):
                    break
                time.sleep(0.05)
            else:
                pytest.fail("Disposable Chromium profile did not appear")
            child.send_signal(signal.SIGTERM)
            _, stderr = child.communicate(timeout=20)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
    assert child.returncode == 130 and stderr.strip() == "Interrupted SQLite rehearsal"
    with socket.socket() as probe:
        probe.settimeout(1)
        assert probe.connect_ex(("127.0.0.1", int(port_file.read_text()))) != 0
    assert not list(scratch.iterdir())
