"""Observe local prerequisites without starting CloudForge or running lab preflights."""
import argparse
import ast
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import errno
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import time

try:
    import tomllib
except ImportError:  # A readable bootstrap failure even with an older Python launcher.
    tomllib = None

ROOT = Path(__file__).resolve().parents[1]
STATUSES = ("passed", "failed", "advisory", "not_checked")
VERSION = re.compile(r"\d+(?:\.\d+){1,2}")
SPECIFIER = re.compile(r"(>=|<=|==|!=|>|<)?\s*(\d+(?:\.\d+){0,2})")
PACKAGE = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[A-Za-z0-9_,.-]+\])?\s*(.*)")
JS_PACKAGE = re.compile(r"(?:@[a-z0-9_.-]+/)?[a-z0-9_.-]+")
SETUP = "Review README.md#start and install or update dependencies separately when you choose."
RECOVERY = "Review docs/BACKUP_RECOVERY.md before any separate initialization or migration."
PYTHON_PROBE = """
import json, sys
try:
    import importlib.metadata as metadata
except ImportError:
    metadata = None
packages = {} if metadata else None
if metadata:
    for name in json.loads(sys.argv[1]):
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            packages[name] = None
version = '.'.join(map(str, sys.version_info[:3]))
if sys.version_info.releaselevel != 'final':
    version += '-' + sys.version_info.releaselevel
print(json.dumps({'version': version, 'packages': packages}))
"""


class ProbeError(ValueError):
    """Safe diagnostic text; never include child output or exception details."""


def run_probe(command, *, timeout):
    # Isolated Python plus an allowlisted environment avoids cloud credentials,
    # PYTHONPATH, NODE_OPTIONS and user-supplied startup instrumentation.
    environment = {key: os.environ[key] for key in ("PATH", "SystemRoot", "WINDIR") if key in os.environ}
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=environment, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ProbeError("Local diagnostic command timed out; output withheld.") from exc
    except OSError as exc:
        raise ProbeError("Local diagnostic command could not run; details withheld.") from exc
    if result.returncode or len(result.stdout) > 131072:
        raise ProbeError("Local diagnostic command failed or returned excessive output; details withheld.")
    try:
        return result.stdout.decode("utf-8")
    except UnicodeError as exc:
        raise ProbeError("Local diagnostic command returned unrecognized output.") from exc


def read_text(path):
    with path.open("rb") as stream:
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError("Configuration exceeds diagnostic limit")
    return data.decode("utf-8")


def present(path):
    try:
        return path.exists() or path.is_symlink()
    except (OSError, ValueError):
        # An inaccessible path must reach the guarded inspection, not be
        # mistaken for an absent database in a fresh installation.
        return True


def executable(path):
    try:
        return Path(path).is_absolute() and Path(path).is_file() and os.access(path, os.X_OK)
    except (OSError, ValueError, TypeError):
        return False


def constant(path, name):
    for node in ast.parse(read_text(path)).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            value = ast.literal_eval(node.value)
            if type(value) is int:
                return value
    raise ValueError("Expected literal declaration is unavailable")


def numeric_version(value):
    if not isinstance(value, str) or len(value) > 64 or not VERSION.fullmatch(value):
        return None
    parts = tuple(map(int, value.split(".")))
    return parts + (0,) * (3 - len(parts))


def compatibility(installed, required):
    """Support the repository's numeric constraints; unknown syntax never passes."""
    observed = numeric_version(installed)
    terms = ([SPECIFIER.fullmatch(term.strip()) for term in required.split(",")]
             if isinstance(required, str) and len(required) <= 128 else [])
    if observed is None or not terms or not all(terms):
        return None
    outcomes = []
    for term in terms:
        operator, version = term.groups()
        parts = tuple(map(int, version.split(".")))
        target = parts + (0,) * (3 - len(parts))
        outcomes.append({">=": observed >= target, "<=": observed <= target, ">": observed > target,
                         "<": observed < target, "==": observed == target, "!=": observed != target}[operator or "=="])
    return all(outcomes)


def requirements(values):
    output = {}
    for value in values:
        match = PACKAGE.fullmatch(value) if isinstance(value, str) else None
        if not match or not match[2]:
            raise ValueError("Unsupported dependency declaration")
        output[match[1]] = match[2]
    return output


def port_state(port):
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as exc:
            return "occupied" if exc.errno == errno.EADDRINUSE else "unknown"
    return "free"


def configured_port(raw):
    value = str(raw).strip()
    if len(value) > 64:
        raise ValueError("Port representation exceeds diagnostic limit")
    if re.fullmatch(r"0(?:[xX][0-9a-fA-F]+|[oO][0-7]+|[bB][01]+)", value):
        number = int(value, 0)
    elif re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", value):
        number = float(value)
    else:
        raise ValueError("Invalid numeric port")
    if not math.isfinite(number) or number != int(number) or not 1024 < number < 65536:
        raise ValueError("Invalid port range")
    return int(number)


def header(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Not a regular file")
        data = os.read(descriptor, 100)
    finally:
        os.close(descriptor)
    if len(data) != 100 or data[:16] != b"SQLite format 3\x00":
        raise ValueError("Not an existing SQLite database")
    return info, data


@contextmanager
def sqlite_reader(path):
    _info, data = header(path)
    if 2 in data[18:20]:
        # Do not create absent WAL sidecars or pretend a live file is immutable.
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(path) + suffix)
            if not sidecar.exists() or not stat.S_ISREG(sidecar.lstat().st_mode) or not os.access(sidecar, os.R_OK):
                raise ProbeError("WAL sidecars are unavailable; schema was not checked. Use a separate consistent backup.")
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.25)) as db:
        deadline = time.monotonic() + 2
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        yield db


def build_report(root, *, env=None, python=None, timeout=3):
    root = Path(root).absolute()
    env = os.environ if env is None else env
    checks = []

    def add(ident, category, status, summary, *, details=None, guidance="", required=True, documentation=None):
        checks.append({"id": ident, "category": category, "required": required, "status": status,
                       "summary": summary, "details": details or {}, "guidance": guidance,
                       "documentation": documentation or ["docs/LOCAL_DOCTOR.md"]})

    def version_check(ident, category, installed, required, label):
        matches = compatibility(installed, required) if installed is not None else False
        safe_installed = installed if numeric_version(installed) is not None else None
        safe_required = required if compatibility("0.0.0", required) is not None else None
        status = "passed" if matches else "failed" if matches is False else "not_checked"
        description = (f"{label}: {safe_installed} satisfies {safe_required}." if matches else
                       f"{label}: missing or incompatible version." if matches is False else
                       f"{label}: version or requirement syntax is unsupported; compatibility not checked.")
        add(ident, category, status, description, details={"installed_version": safe_installed, "required_version": safe_required},
            guidance=SETUP if status != "passed" else "Metadata check only; no application or package imports were tested.",
            documentation=["README.md#start", "docs/LOCAL_DOCTOR.md#versions-and-dependencies"])

    try:
        if tomllib is None:
            raise ValueError("Doctor needs Python 3.11+ to read TOML declarations")
        package = json.loads(read_text(root / "package.json"))
        web = json.loads(read_text(root / "apps/web/package.json"))
        project = tomllib.loads(read_text(root / "services/api/pyproject.toml"))
        py_required = project["project"]["requires-python"]
        node_required = package["engines"]["node"]
        py_dependencies = requirements(project["project"]["dependencies"])
        if env.get("CLOUDFORGE_DATABASE_URL", "").startswith(("postgresql://", "postgresql+psycopg://")):
            py_dependencies.update(requirements(project["project"]["optional-dependencies"]["postgres"]))
        add("project.declarations", "local", "passed", "Read version and dependency declarations from this checkout.")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        package = web = None
        add("project.declarations", "local", "failed", "Cannot read supported repository declarations.",
            guidance="Run doctor with Python 3.11+ against a complete checkout. No configuration was changed.")

    if package is not None:
        interpreter = Path(python) if python else root / ".venv/bin/python"
        if not interpreter.is_absolute():
            interpreter = root / interpreter
        python_data = None
        if not executable(interpreter):
            add("runtime.python", "local", "failed", "Project Python interpreter is missing or not executable.", guidance=SETUP)
        else:
            try:
                python_data = json.loads(run_probe([str(interpreter), "-I", "-B", "-c", PYTHON_PROBE,
                                                   json.dumps(list(py_dependencies))], timeout=timeout))
                if (not isinstance(python_data, dict) or (python_data.get("packages") is not None and not isinstance(python_data["packages"], dict))
                        or not isinstance(python_data.get("version"), str)):
                    raise ValueError("Invalid metadata response")
                version_check("runtime.python", "local", python_data.get("version"), py_required, "Project Python")
            except (ProbeError, ValueError, TypeError):
                python_data = None
                add("runtime.python", "local", "not_checked", "Project Python metadata probe failed or timed out; details withheld.", guidance=SETUP)
        for name, required in py_dependencies.items():
            ident = "dependency.python." + re.sub(r"[-_.]+", "-", name).lower()
            if python_data is None or python_data.get("packages") is None:
                add(ident, "local", "not_checked", f"Python dependency {name}: interpreter metadata is unavailable.", guidance=SETUP)
            else:
                version_check(ident, "local", python_data["packages"].get(name), required, f"Python dependency {name}")

        node = shutil.which("node", path=env.get("PATH", os.defpath))
        if not node:
            add("runtime.node", "local", "failed", "Node executable was not found on PATH.", guidance=SETUP)
        else:
            try:
                observed = run_probe([node, "--version"], timeout=timeout).strip()
                version_check("runtime.node", "local", observed[1:] if observed.startswith("v") else observed, node_required, "Node")
            except ProbeError:
                add("runtime.node", "local", "not_checked", "Node version probe failed or timed out; details withheld.", guidance=SETUP)
        for scope, manifest, base in (("workspace", package, root), ("web", web, root / "apps/web")):
            try:
                declared = {**manifest.get("dependencies", {}), **manifest.get("devDependencies", {})}
                if not all(isinstance(name, str) and JS_PACKAGE.fullmatch(name) for name in declared):
                    raise ValueError("Invalid package name")
                for name, required in declared.items():
                    candidates = [base / "node_modules" / name / "package.json", root / "node_modules" / name / "package.json"]
                    location = next((p for p in candidates if p.exists()), None)
                    installed = json.loads(read_text(location)).get("version") if location else None
                    version_check(f"dependency.{scope}.{name}", "local", installed, required, f"{scope.title()} dependency {name}")
            except (OSError, ValueError, TypeError, AttributeError):
                add(f"dependency.{scope}.metadata", "local", "not_checked", "Installed package metadata is unavailable or unsupported.", guidance=SETUP)

    try:
        usage = shutil.disk_usage(root)
        add("disk", "local", "passed", f"Project filesystem has {usage.free / (1024 ** 3):.1f} GiB free; no minimum was assumed.",
            details={"free_bytes": usage.free, "used_bytes": usage.used, "total_bytes": usage.total},
            guidance="Space requirements depend on your chosen data, builds and backups.")
    except OSError:
        add("disk", "local", "not_checked", "Project filesystem space could not be measured.", guidance="Check the selected project path and mount availability.")

    ports = {}
    try:
        launcher = read_text(root / "scripts/dev.mjs")
        defaults = dict(re.findall(r"process\.env\.CLOUDFORGE_(API|WEB)_PORT \|\| (\d+)", launcher))
        for service in ("api", "web"):
            try:
                ports[service] = configured_port(env.get("CLOUDFORGE_" + service.upper() + "_PORT", defaults[service.upper()]))
            except (ValueError, KeyError, TypeError):
                add("port." + service, "local", "failed", f"{service.upper()} port must be an integer from 1025 through 65535.",
                    guidance="Review CLOUDFORGE_API_PORT and CLOUDFORGE_WEB_PORT. Values were not changed or printed.")
        if len(ports) == 2 and ports["api"] == ports["web"]:
            add("ports.configuration", "local", "failed", "API and web are configured to use the same port.", guidance="Choose distinct loopback ports before starting either service.")
        for service, port in ports.items():
            observed = port_state(port)
            status = {"free": "passed", "occupied": "advisory", "unknown": "not_checked"}[observed]
            description = {"free": "A temporary TCP bind succeeded", "occupied": "TCP bind was refused because the address is in use",
                           "unknown": "TCP bind availability could not be determined"}[observed]
            add("port." + service, "local", status, f"{description} at 127.0.0.1:{port}.",
                details={"host": "127.0.0.1", "port": port, "state": observed},
                guidance="The probe was closed without listening or connecting. This identifies no application and reserves no future availability.")
    except (OSError, ValueError):
        add("ports.configuration", "local", "not_checked", "Launcher port defaults could not be read.", guidance="Check scripts/dev.mjs in the selected checkout.")

    raw_url = env.get("CLOUDFORGE_DATABASE_URL")
    sqlite_path = root / ".data/cloudforge.sqlite3"
    engine = "sqlite"
    if raw_url is not None:
        if raw_url.startswith(("postgresql://", "postgresql+psycopg://")):
            engine = "postgresql"
        elif raw_url.startswith(("sqlite:///", "sqlite+pysqlite:///")):
            value = raw_url.split(":///", 1)[1]
            if not value or value == ":memory:" or "?" in value or "#" in value or value.startswith("file:"):
                engine = "unsupported"
            else:
                sqlite_path = Path(value)
                if not sqlite_path.is_absolute():
                    sqlite_path = root / sqlite_path
        else:
            engine = "unsupported"
    if engine != "sqlite":
        add("database." + engine, "local", "not_checked",
            "PostgreSQL connectivity and schema were not checked." if engine == "postgresql" else "Database configuration is not a supported local SQLite file URL.",
            guidance="No connection was attempted and no URL or credentials were printed. " + RECOVERY,
            documentation=["README.md#optional-local-postgresql", "docs/BACKUP_RECOVERY.md"])
    elif not present(sqlite_path):
        add("database.sqlite", "local", "advisory", "Learner database is absent; no file was created and schema is unverified.", guidance=RECOVERY)
    else:
        try:
            expected = constant(root / "services/api/cloudforge/database.py", "SCHEMA_VERSION")
            with sqlite_reader(sqlite_path) as db:
                if db.execute("SELECT type FROM sqlite_schema WHERE name='schema_version'").fetchall() != [("table",)]:
                    raise ValueError("Schema marker is missing or not a table")
                versions = db.execute("SELECT version FROM schema_version WHERE id=1 LIMIT 2").fetchall()
            if len(versions) != 1 or type(versions[0][0]) is not int or versions[0][0] < 1:
                raise ValueError("Invalid schema marker")
            observed = versions[0][0]
            status = "passed" if observed == expected else "advisory" if observed < expected else "failed"
            add("database.sqlite", "local", status, f"SQLite schema is {observed}; this checkout declares {expected}.",
                details={"schema_version": observed, "expected_schema_version": expected},
                guidance="Only the schema marker was read; integrity and learner content were not verified. " + RECOVERY,
                documentation=["docs/BACKUP_RECOVERY.md", "docs/ENROLLMENT_MIGRATION.md"])
        except (ProbeError, sqlite3.OperationalError):
            add("database.sqlite", "local", "not_checked", "SQLite schema could not be read: busy, inaccessible or missing readable WAL sidecars.", guidance=RECOVERY)
        except (OSError, ValueError, sqlite3.DatabaseError, SyntaxError):
            add("database.sqlite", "local", "failed", "SQLite file or schema declaration is unavailable, unsupported or invalid.", guidance=RECOVERY)

    registry = Path(env.get("CLOUDFORGE_PACKAGE_REGISTRY", str(root / ".data/certification-packages.sqlite3")))
    if not registry.is_absolute():
        registry = root / registry
    if not present(registry):
        add("registry", "local", "advisory", "Package registry is absent; portable course availability was not checked.",
            guidance="Built-in CKA content is separate. Review the configured registry path and publication guide.", documentation=["docs/CERTIFICATION_REGISTRY.md"])
    else:
        try:
            info, _data = header(registry)
            if info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_nlink != 1:
                raise ValueError("Registry permissions differ from the application contract")
            source = root / "services/api/cloudforge/package_store.py"
            expected = (constant(source, "APPLICATION_ID"), constant(source, "STORE_VERSION"))
            with sqlite_reader(registry) as db:
                observed = (db.execute("PRAGMA application_id").fetchone()[0], db.execute("PRAGMA user_version").fetchone()[0])
            if observed != expected:
                raise ValueError("Registry format mismatch")
            add("registry", "local", "passed", "Configured private registry is readable and its format matches this checkout.",
                details={"store_version": observed[1]}, guidance="Course activation, release contents and learner bindings were not verified.",
                documentation=["docs/CERTIFICATION_REGISTRY.md", "docs/BACKUP_RECOVERY.md"])
        except (ProbeError, sqlite3.OperationalError):
            add("registry", "local", "not_checked", "Registry could not be read: busy, inaccessible or missing readable WAL sidecars.", guidance=RECOVERY)
        except (OSError, ValueError, sqlite3.DatabaseError, SyntaxError):
            add("registry", "local", "failed", "Registry file, private permissions or declared format is invalid.", guidance="Review docs/CERTIFICATION_REGISTRY.md. No permissions or registry data were changed.")

    for name in ("kubectl", "helm", "az", "docker"):
        override = env.get("CLOUDFORGE_KUBECTL") if name == "kubectl" else None
        location = "configured override" if override is not None else "PATH"
        if override is not None:
            found = executable(override)
        else:
            found = shutil.which(name, path=env.get("PATH", os.defpath)) is not None
        if name == "kubectl" and not found and override is None:
            try:
                tree = ast.parse(read_text(root / "services/api/cloudforge/overlay.py"))
                function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "tool")
                defaults = [n.value for n in ast.walk(function) if isinstance(n, ast.Constant)
                            and isinstance(n.value, str) and n.value.endswith("/kubectl")]
                if len(defaults) != 1:
                    raise ValueError("Unknown kubectl fallback")
                found = executable(defaults[0])
                location = "application fallback"
            except (OSError, ValueError, SyntaxError, StopIteration):
                add("lab.kubectl", "optional_lab", "not_checked", "kubectl was not found on PATH and its application fallback could not be inspected.",
                    required=False, guidance="Review CLOUDFORGE_KUBECTL and the installed client separately.", documentation=["labs/cka-local/README.md"])
                continue
        add("lab." + name, "optional_lab", "passed" if found else "advisory",
            f"{name}: executable located; not run." if found else f"{name}: executable not found; optional for ordinary coursework.",
            details={"lookup": location}, required=False, guidance="Tool availability is not a practical preflight, permission check or execution approval.",
            documentation=["docs/LAB_SETUP.md", "docs/AI103_FOUNDRY_LAB.md" if name == "az" else "labs/cka-local/README.md"])
    add("lab.environment", "optional_lab", "not_checked", "Cluster, cloud, permissions, quota and GPU requirements were not checked.",
        required=False, guidance="Use reviewed release-specific setup guidance and separately authorized terminal preflights.", documentation=["docs/LAB_SETUP.md"])
    return finish_report(checks)


def finish_report(checks):
    code = 1 if any(c["status"] == "failed" for c in checks) else 2 if any(c["required"] and c["status"] == "not_checked" for c in checks) else 0
    return {"format_version": 1, "checked_at": datetime.now(timezone.utc).isoformat(), "scope": "local_observations_only",
            "exit_code": code, "counts": {status: sum(c["status"] == status for c in checks) for status in STATUSES}, "checks": checks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=ROOT, help="Checkout to inspect (defaults to this script's checkout)")
    parser.add_argument("--python", help="Explicit project Python interpreter; defaults to .venv/bin/python")
    parser.add_argument("--json", action="store_true", help="Emit only the versioned JSON report")
    args = parser.parse_args(argv)
    try:
        result = build_report(args.project, python=args.python)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, sqlite3.Error):
        # CLI diagnostics must stay machine-readable even for inaccessible or
        # malformed local inputs. Never echo exception strings or configuration.
        result = finish_report([{"id": "doctor.input", "category": "local", "required": True,
                                 "status": "not_checked", "summary": "Diagnostic could not complete; private details withheld.",
                                 "details": {}, "guidance": "Review the selected checkout, local configuration and permissions.",
                                 "documentation": ["docs/LOCAL_DOCTOR.md"]}])
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("CloudForge local doctor — observations only; no repairs or lab execution")
        for check in result["checks"]:
            print(f"[{check['status'].upper()}] {check['id']}: {check['summary']}")
            if check["status"] != "passed":
                print("  " + check["guidance"] + " See " + ", ".join(check["documentation"]))
        print(f"Exit {result['exit_code']}. A zero exit does not verify a running app or practical environment.")
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
