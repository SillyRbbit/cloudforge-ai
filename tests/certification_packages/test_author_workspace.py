"""The operator's offline workspace has independent process, version and ownership boundaries."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "author-course.py"


def invoke(workspace, *args, content=None, succeeds=True):
    run = subprocess.run([sys.executable, SCRIPT, "--workspace", workspace, *args],
                         cwd=ROOT, text=True, input=content, capture_output=True, timeout=20)
    if succeeds:
        assert run.returncode == 0, run.stderr
        return json.loads(run.stdout)
    assert run.returncode != 0, run.stdout
    return run.stderr


def test_revision_custody_and_reopen(tmp_path):
    path = tmp_path / "author"
    first = invoke(path, "init")
    assert first["revision"] == 1 and invoke(path, "init") == first
    assert invoke(path, "show", "--content-only") == first["content"]
    original = invoke(path, "export")
    second = invoke(path, "edit", "--expected-revision", "1", "--body-variant", "2")
    assert second["revision"] == 2 and second["provenance"] == first["provenance"]
    assert invoke(path, "edit", "--expected-revision", "2", "--body-variant", "2") == second
    assert invoke(path, "show", "--revision", "1") == first
    assert "Reopen" in invoke(path, "edit", "--expected-revision", "1", "--body-variant", "1", succeeds=False)
    edited = invoke(path, "export")
    assert edited["digest"] != original["digest"]
    assert invoke(path, "export") == edited
    third = invoke(path, "edit", "--expected-revision", "2", "--json-stdin",
                   content=json.dumps(first["content"]))
    assert third["revision"] == 3
    assert invoke(path, "export")["digest"] not in (original["digest"], edited["digest"])
    assert [r["revision"] for r in invoke(path, "history")] == [1, 2, 3]
    assert invoke(path, "export", "--revision", "1") == original
    assert path.stat().st_mode & 0o077 == 0
    assert all(f.stat().st_mode & 0o077 == 0 for f in path.rglob("*"))


def test_unsupported_edit_can_be_saved_and_repaired(tmp_path):
    path = tmp_path / "author"
    invoke(path, "init")
    invoke(path, "edit", "--expected-revision", "1", "--body-stdin", content="An unrelated factual claim.")
    assert "unrelated" in invoke(path, "show")["content"]["lesson"]["body"]
    invoke(path, "export", succeeds=False)
    assert not (path / "export-r2").exists()
    invoke(path, "edit", "--expected-revision", "2", "--body-variant", "2")
    out = Path(invoke(path, "export")["bundle"])
    (out / "descriptor.json").write_text("{}")
    assert "different bytes" in invoke(path, "export", succeeds=False)
    assert (out / "descriptor.json").read_text() == "{}"


def test_reject_shared_foreign_and_linked_workspaces(tmp_path):
    directory = tmp_path / "shared"
    directory.mkdir()
    directory.chmod(0o755)
    invoke(directory, "init", succeeds=False)
    directory.chmod(0o700)
    db = directory / "drafts.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE unrelated(x)")
    db.chmod(0o600)
    original = db.read_bytes()
    assert "different application" in invoke(directory, "init", succeeds=False)
    assert db.read_bytes() == original
    link = tmp_path / "link"
    link.symlink_to(directory)
    invoke(link, "init", succeeds=False)
    assert db.read_bytes() == original
