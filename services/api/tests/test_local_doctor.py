"""Local diagnostic checks use disposable files, listeners and subprocess fixtures."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts import local_doctor as doctor


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "services/api/cloudforge").mkdir(parents=True)
    (root / "apps/web").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "package.json").write_text(json.dumps({"engines": {"node": ">=20.9.0"}, "devDependencies": {}}))
    (root / "apps/web/package.json").write_text(json.dumps({"dependencies": {"next": "16.4.6"}}))
    (root / "services/api/pyproject.toml").write_text('''[project]
requires-python = ">=3.11"
dependencies = ["fixture-dependency==1.2.3"]
[project.optional-dependencies]
postgres = ["psycopg[binary]==3.3.9"]
''')
    (root / "services/api/cloudforge/database.py").write_text("SCHEMA_VERSION = 28\nraise RuntimeError('Do not import app code')\n")
    (root / "services/api/cloudforge/package_store.py").write_text("APPLICATION_ID = 0x4346504B\nSTORE_VERSION = 1\n")
    (root / "services/api/cloudforge/overlay.py").write_text("def tool():\n    return '/missing/application/bin/kubectl'\n")
    (root / "scripts/dev.mjs").write_text('const apiPort = Number(process.env.CLOUDFORGE_API_PORT || 8000);\n'
                                          'const webPort = Number(process.env.CLOUDFORGE_WEB_PORT || 3000);\n')
    (root / "node_modules/next").mkdir(parents=True)
    (root / "node_modules/next/package.json").write_text('{"version":"16.4.6"}')
    return root


@pytest.fixture
def probes(monkeypatch):
    observed = {"version": "3.12.4", "packages": {"fixture-dependency": "1.2.3", "psycopg": "3.3.9"}}
    calls = []
    def probe(command, *, timeout):
        calls.append(command)
        return "v24.1.0\n" if command[-1] == "--version" else json.dumps(observed)
    monkeypatch.setattr(doctor, "run_probe", probe)
    monkeypatch.setattr(doctor.shutil, "which", lambda name, **kw: "/synthetic/node" if name == "node" else None)
    monkeypatch.setattr(doctor, "port_state", lambda port: "free")
    return observed, calls


def check(report, ident):
    return next(row for row in report["checks"] if row["id"] == ident)


def report(project, **kwargs):
    return doctor.build_report(project, env={}, python=sys.executable, **kwargs)


def test_fresh_checkout_is_observed_without_creating_databases(project, probes):
    result = report(project)
    assert result["format_version"] == 1
    assert result["exit_code"] == 0
    assert check(result, "runtime.python")["status"] == "passed"
    assert check(result, "runtime.node")["status"] == "passed"
    assert check(result, "database.sqlite")["status"] == "advisory"
    assert check(result, "registry")["status"] == "advisory"
    assert check(result, "disk")["details"]["free_bytes"] >= 0
    assert check(result, "lab.az")["status"] == "advisory"
    assert not (project / ".data").exists()
    assert len(probes[1]) == 2  # Python metadata and Node version only; no lab commands.


@pytest.mark.parametrize("version,status", [("3.10.9", "failed"), ("3.11.0", "passed"), ("3.12.4", "passed")])
def test_python_requirement_comes_from_repository(project, probes, version, status):
    probes[0]["version"] = version
    assert check(report(project), "runtime.python")["status"] == status
    path = project / "services/api/pyproject.toml"
    path.write_text(path.read_text().replace(">=3.11", ">=3.13"))
    assert check(report(project), "runtime.python")["status"] == "failed"


def test_missing_and_incompatible_dependencies_are_distinguished(project, probes):
    probes[0]["packages"]["fixture-dependency"] = None
    missing = check(report(project), "dependency.python.fixture-dependency")
    assert missing["status"] == "failed" and missing["details"]["installed_version"] is None
    probes[0]["packages"]["fixture-dependency"] = "1.2.2"
    assert check(report(project), "dependency.python.fixture-dependency")["status"] == "failed"
    (project / "node_modules/next/package.json").unlink()
    assert check(report(project), "dependency.web.next")["status"] == "failed"


def sqlite_fixture(project, version=28):
    path = project / ".data/cloudforge.sqlite3"
    path.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE schema_version (id INTEGER PRIMARY KEY, version INTEGER)")
        db.execute("INSERT INTO schema_version VALUES (1, ?)", (version,))
        db.execute("CREATE TABLE private_records (id TEXT, grade INTEGER, deadline INTEGER, snapshot TEXT)")
        db.execute("INSERT INTO private_records VALUES ('exact-link-id', 4, 9999999999, 'PRIVATE ANSWERS')")
        db.commit()
    return path


@pytest.mark.parametrize("version,status", [(28, "passed"), (27, "advisory"), (29, "failed"), (0, "failed")])
def test_schema_check_preserves_database_bytes_and_saved_records(project, probes, version, status):
    path = sqlite_fixture(project, version)
    before = path.read_bytes()
    result = report(project)
    assert check(result, "database.sqlite")["status"] == status
    assert path.read_bytes() == before
    assert "PRIVATE ANSWERS" not in json.dumps(result)
    assert not Path(str(path) + "-journal").exists()


def test_postgres_configuration_never_connects_or_discloses_credentials(project, probes, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Database connection is forbidden")
    monkeypatch.setattr(doctor.sqlite3, "connect", forbidden)
    result = doctor.build_report(project, python=sys.executable, env={
        "CLOUDFORGE_DATABASE_URL": "postgresql+psycopg://PRIVATE_USER:PRIVATE_PASSWORD@private-host/account",
        "AZURE_CLIENT_SECRET": "PRIVATE_AZURE", "KUBECONFIG": "/private/credentials",
    })
    assert check(result, "database.postgresql")["status"] == "not_checked"
    assert result["exit_code"] == 2
    assert "PRIVATE" not in json.dumps(result) and "private-host" not in json.dumps(result)
    assert all("psycopg.connect" not in " ".join(c) for c in probes[1])


def test_live_loopback_listener_is_reported_without_identifying_or_stopping_it():
    with closing(socket.socket()) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert doctor.port_state(port) == "occupied"
        assert listener.fileno() >= 0
    assert doctor.port_state(port) == "free"


def test_invalid_ports_are_reported_without_echoing_configuration(project, probes):
    result = doctor.build_report(project, python=sys.executable, env={
        "CLOUDFORGE_API_PORT": "PRIVATE CONFIGURATION", "CLOUDFORGE_WEB_PORT": "1024",
    })
    assert check(result, "port.api")["status"] == "failed"
    assert check(result, "port.web")["status"] == "failed"
    assert result["exit_code"] == 1 and "PRIVATE" not in json.dumps(result)


@pytest.mark.parametrize("value,expected", [("3000.0", 3000), ("3e3", 3000), ("0xBB8", 3000),
                                            ("3_000", None), ("Infinity", None), ("3000.1", None),
                                            ("٣٠٠٠", None), ("0x" + "F" * 1000, None)])
def test_port_numbers_match_launcher_number_semantics(value, expected):
    if expected is None:
        with pytest.raises(ValueError):
            doctor.configured_port(value)
    else:
        assert doctor.configured_port(value) == expected


def test_subprocess_timeout_and_diagnostics_are_sanitized():
    with pytest.raises(doctor.ProbeError, match="timed out"):
        doctor.run_probe([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.05)
    with pytest.raises(doctor.ProbeError) as error:
        doctor.run_probe([sys.executable, "-c", "import sys; sys.stderr.write('PRIVATE TOKEN'); sys.exit(1)"], timeout=2)
    assert "PRIVATE" not in str(error.value)


def test_missing_interpreters_do_not_run_fallback_commands(project, probes, monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda *args, **kw: None)
    result = doctor.build_report(project, env={})
    assert check(result, "runtime.python")["status"] == "failed"
    assert check(result, "runtime.node")["status"] == "failed"
    assert check(result, "dependency.python.fixture-dependency")["status"] == "not_checked"
    assert probes[1] == []


@pytest.mark.parametrize("constraint,status", [(">=25.0.0", "failed"), (">=20.9.0", "passed"), ("^24 || >=26", "not_checked")])
def test_node_requirement_changes_and_unsupported_syntax(project, probes, constraint, status):
    (project / "package.json").write_text(json.dumps({"engines": {"node": constraint}}))
    assert check(report(project), "runtime.node")["status"] == status


def test_workspace_dependency_resolution_checks_nearest_installation(project, probes):
    nearest = project / "apps/web/node_modules/next"
    nearest.mkdir(parents=True)
    (nearest / "package.json").write_text('{"version":"16.4.5"}')
    assert check(report(project), "dependency.web.next")["status"] == "failed"


def test_failed_metadata_probes_are_not_reported_as_verified(project, probes, monkeypatch):
    def timeout(*args, **kwargs):
        raise doctor.ProbeError("PRIVATE DIAGNOSTIC")
    monkeypatch.setattr(doctor, "run_probe", timeout)
    result = report(project)
    assert check(result, "runtime.python")["status"] == "not_checked"
    assert check(result, "runtime.node")["status"] == "not_checked"
    assert result["exit_code"] == 2 and "PRIVATE" not in json.dumps(result)


def test_child_environment_excludes_credentials_and_preload_hooks(monkeypatch):
    for key in ("AZURE_CLIENT_SECRET", "PGPASSWORD", "CLOUDFORGE_DATABASE_URL", "NODE_OPTIONS", "PYTHONPATH", "KUBECONFIG"):
        monkeypatch.setenv(key, "PRIVATE ENVIRONMENT VALUE")
    output = doctor.run_probe([sys.executable, "-I", "-B", "-c", "import json, os; print(json.dumps(dict(os.environ)))"], timeout=2)
    assert "PRIVATE" not in output


def test_occupied_port_is_advisory_and_duplicate_ports_fail(project, probes, monkeypatch):
    monkeypatch.setattr(doctor, "port_state", lambda port: "occupied")
    result = report(project)
    assert check(result, "port.api")["status"] == "advisory"
    assert result["exit_code"] == 0
    result = doctor.build_report(project, python=sys.executable, env={"CLOUDFORGE_API_PORT": "42000", "CLOUDFORGE_WEB_PORT": "42000"})
    assert check(result, "ports.configuration")["status"] == "failed"


def test_bound_but_not_listening_socket_is_also_occupied():
    with closing(socket.socket()) as reserved:
        reserved.bind(("127.0.0.1", 0))
        assert doctor.port_state(reserved.getsockname()[1]) == "occupied"


def test_unavailable_filesystem_does_not_disclose_os_diagnostics(project, probes, monkeypatch):
    def denied(*args):
        raise PermissionError("PRIVATE PATH")
    monkeypatch.setattr(doctor.shutil, "disk_usage", denied)
    result = report(project)
    assert check(result, "disk")["status"] == "not_checked"
    assert result["exit_code"] == 2 and "PRIVATE" not in json.dumps(result)


def test_absent_project_produces_a_report_without_creating_directories(tmp_path, probes):
    missing = tmp_path / "absent"
    result = report(missing)
    assert result["exit_code"] == 1
    assert check(result, "project.declarations")["status"] == "failed"
    assert not missing.exists()


def test_wal_schema_reads_committed_wal_and_preserves_data(project, probes):
    path = sqlite_fixture(project)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("UPDATE schema_version SET version=27")
        writer.commit()
        before = {p: p.read_bytes() for p in (path, Path(str(path) + "-wal"))}
        result = report(project)
        assert check(result, "database.sqlite")["details"]["schema_version"] == 27
        assert all(p.read_bytes() == value for p, value in before.items())
        assert writer.execute("PRAGMA journal_mode").fetchone() == ("wal",)


def test_missing_wal_sidecars_are_not_created(project, probes):
    path = sqlite_fixture(project)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
    assert not Path(str(path) + "-wal").exists()
    before = path.read_bytes()
    assert check(report(project), "database.sqlite")["status"] == "not_checked"
    assert path.read_bytes() == before
    assert not Path(str(path) + "-wal").exists() and not Path(str(path) + "-shm").exists()


def test_locked_database_remains_unverified_and_untouched(project, probes):
    path = sqlite_fixture(project)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        assert check(report(project), "database.sqlite")["status"] == "not_checked"
        assert writer.in_transaction
        writer.rollback()


@pytest.mark.parametrize("value", ["sqlite:///:memory:", "sqlite:///file:/PRIVATE?mode=ro", "mysql://PRIVATE_PASSWORD@host/db"])
def test_unsupported_database_configuration_is_not_opened(project, probes, monkeypatch, value):
    def forbidden(*args, **kwargs):
        raise AssertionError("Unexpected connection")
    monkeypatch.setattr(doctor.sqlite3, "connect", forbidden)
    result = doctor.build_report(project, python=sys.executable, env={"CLOUDFORGE_DATABASE_URL": value})
    assert check(result, "database.unsupported")["status"] == "not_checked"
    assert "PRIVATE" not in json.dumps(result)


@pytest.mark.parametrize("kind", ["symlink", "invalid", "view"])
def test_unsafe_or_unrecognized_database_is_rejected(project, probes, kind):
    path = sqlite_fixture(project)
    if kind == "symlink":
        target = path.with_name("original.sqlite3")
        path.rename(target)
        path.symlink_to(target)
    elif kind == "invalid":
        path.write_bytes(b"PRIVATE NON DATABASE CONTENT")
    else:
        with closing(sqlite3.connect(path)) as db:
            db.execute("DROP TABLE schema_version")
            db.execute("CREATE VIEW schema_version AS SELECT id, snapshot AS version FROM private_records")
    result = report(project)
    assert check(result, "database.sqlite")["status"] == "failed"
    assert "PRIVATE" not in json.dumps(result)


@pytest.mark.parametrize("kind,status", [("valid", "passed"), ("public", "failed"), ("future", "failed"), ("foreign", "failed")])
def test_registry_read_is_private_format_scoped_and_does_not_mutate(project, probes, kind, status):
    path = project / ".data/certification-packages.sqlite3"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE private_content (payload TEXT)")
        db.execute("INSERT INTO private_content VALUES ('PRIVATE GRADING KEYS')")
        db.execute("PRAGMA application_id=" + str(0x4346504B if kind != "foreign" else 0))
        db.execute("PRAGMA user_version=" + str(1 if kind != "future" else 999))
        db.commit()
    path.chmod(0o644 if kind == "public" else 0o600)
    before = path.read_bytes(), path.stat().st_mode
    result = report(project)
    assert check(result, "registry")["status"] == status
    assert (path.read_bytes(), path.stat().st_mode) == before
    assert "PRIVATE" not in json.dumps(result)


def test_kubectl_override_and_application_fallback_are_located_but_never_run(project, probes):
    tool = project / "bin/kubectl"
    tool.parent.mkdir()
    tool.write_text("#!/bin/sh\nexit 99\n")
    tool.chmod(0o700)
    result = doctor.build_report(project, python=sys.executable, env={"CLOUDFORGE_KUBECTL": str(tool)})
    assert check(result, "lab.kubectl")["status"] == "passed"
    (project / "services/api/cloudforge/overlay.py").write_text(f"def tool():\n    return {str(tool)!r}\n")
    result = report(project)
    assert check(result, "lab.kubectl")["details"]["lookup"] == "application fallback"
    assert check(result, "lab.kubectl")["status"] == "passed"
    assert all(command[0] != str(tool) for command in probes[1])


def test_json_and_human_output_have_consistent_statuses(project, probes, capsys, monkeypatch):
    monkeypatch.setattr(doctor.os, "environ", {})
    code = doctor.main(["--project", str(project), "--python", sys.executable, "--json"])
    machine = json.loads(capsys.readouterr().out)
    assert code == machine["exit_code"] == 0
    assert set(machine["counts"]) == set(doctor.STATUSES)
    assert doctor.main(["--project", str(project), "--python", sys.executable]) == 0
    human = capsys.readouterr().out
    assert "[ADVISORY] database.sqlite" in human
    assert "zero exit does not verify" in human
    assert "docs/LOCAL_DOCTOR.md" in human


def test_real_python_metadata_probe_can_run_without_importing_cloudforge():
    output = json.loads(doctor.run_probe([sys.executable, "-I", "-B", "-c", doctor.PYTHON_PROBE,
                                        json.dumps(["pytest", "cloudforge-definitely-absent-fixture"])], timeout=3))
    assert output["version"].startswith(f"{sys.version_info.major}.{sys.version_info.minor}.")
    assert output["packages"]["pytest"]
    assert output["packages"]["cloudforge-definitely-absent-fixture"] is None


def test_real_learner_saved_assessment_and_registry_survive_inspection(project, probes, tmp_path):
    from cloudforge.database import initialize, SCHEMA_VERSION
    from cloudforge.main import create_app
    from conftest import anonymous_client, ORIGIN, PASSWORD
    from test_enrolled_courses import publish
    from cloudforge.package_store import PackageStore
    from test_package_validation import POLICY
    database = tmp_path / "learner.sqlite3"
    (project / "services/api/cloudforge/database.py").write_text(f"SCHEMA_VERSION = {SCHEMA_VERSION}\n")
    registry = PackageStore(tmp_path / "packages.sqlite3", POLICY)
    publish(tmp_path, registry, "north")
    app = create_app(f"sqlite:///{database}", {ORIGIN})
    initialize(app.state.engine)
    client = anonymous_client(app)
    try:
        account = client.post("/v1/auth/setup", json={"email": "doctor@fixture.test", "password": PASSWORD,
                                                    "display_name": "Doctor fixture"}).raise_for_status().json()
        client.headers["X-CSRF-Token"] = account["csrf_token"]
        attempt = client.post("/v1/attempts", json={}, headers={"Idempotency-Key": "doctor-preservation"}).raise_for_status().json()
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (database, registry.path)}
        result = doctor.build_report(project, python=sys.executable, env={
            "CLOUDFORGE_DATABASE_URL": f"sqlite:///{database}", "CLOUDFORGE_PACKAGE_REGISTRY": str(registry.path),
        })
        assert check(result, "database.sqlite")["status"] == "passed"
        assert check(result, "registry")["status"] == "passed"
        assert all(hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in before.items())
        reopened = client.get("/v1/attempts/" + attempt["id"]).raise_for_status().json()
        assert reopened["id"] == attempt["id"] and reopened["deadline_at"] == attempt["deadline_at"]
        assert "doctor@fixture.test" not in json.dumps(result)
    finally:
        client.close()
        app.state.engine.dispose()


def test_malformed_metadata_and_unavailable_inputs_keep_json_sanitized(project, probes, monkeypatch, capsys):
    def denied(*args, **kwargs):
        raise PermissionError("PRIVATE FILE LOCATION")
    monkeypatch.setattr(doctor, "build_report", denied)
    assert doctor.main(["--project", str(project), "--json"]) == 2
    output = capsys.readouterr().out
    assert json.loads(output)["checks"][0]["status"] == "not_checked"
    assert "PRIVATE" not in output and "Traceback" not in output


def test_doctor_bootstrap_does_not_require_installed_application_dependencies(project, tmp_path):
    root = Path(__file__).resolve().parents[3]
    environment = {**os.environ, "CLOUDFORGE_DATABASE_URL": f"sqlite:///{tmp_path / 'absent.sqlite3'}",
                   "CLOUDFORGE_PACKAGE_REGISTRY": str(tmp_path / "absent-registry.sqlite3"),
                   "CLOUDFORGE_API_PORT": "43121", "CLOUDFORGE_WEB_PORT": "43122",
                   "AZURE_CLIENT_SECRET": "PRIVATE AUTH MATERIAL", "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([sys.executable, "-B", str(root / "scripts/local_doctor.py"), "--project", str(project),
                             "--python", sys.executable, "--json"], capture_output=True, text=True, timeout=10, env=environment)
    machine = json.loads(result.stdout)
    assert result.returncode == machine["exit_code"] == 1  # Synthetic dependency is intentionally missing.
    assert "PRIVATE" not in result.stdout + result.stderr
    assert not (tmp_path / "absent.sqlite3").exists() and not (tmp_path / "absent-registry.sqlite3").exists()


def test_profile_and_credential_files_are_never_read(project, probes, monkeypatch):
    guarded = {project / ".env", project / ".npmrc", project / ".data/live-lab-operator.json", project / "kubeconfig"}
    for path in guarded:
        path.parent.mkdir(exist_ok=True)
        path.write_text("PRIVATE CREDENTIAL MATERIAL")
    original = Path.open
    def safe_open(path, *args, **kwargs):
        assert path not in guarded, "Doctor tried to read private configuration"
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "open", safe_open)
    result = doctor.build_report(project, python=sys.executable, env={"KUBECONFIG": str(project / "kubeconfig")})
    assert "PRIVATE" not in json.dumps(result)


def test_oversized_version_is_unverified_without_echoing_value(project, probes):
    probes[0]["packages"]["fixture-dependency"] = "9" * 6000 + ".0"
    result = report(project)
    assert check(result, "dependency.python.fixture-dependency")["status"] == "not_checked"
    assert "9" * 100 not in json.dumps(result)


def test_old_python_without_metadata_still_reports_version_incompatibility(project, probes):
    probes[0].update(version="3.7.9", packages=None)
    result = report(project)
    assert check(result, "runtime.python")["status"] == "failed"
    assert check(result, "dependency.python.fixture-dependency")["status"] == "not_checked"


def test_unsupported_bootstrap_python_reports_a_clear_failure(project, probes, monkeypatch):
    monkeypatch.setattr(doctor, "tomllib", None)
    result = report(project)
    assert result["exit_code"] == 1
    assert "Python 3.11+" in check(result, "project.declarations")["guidance"]
