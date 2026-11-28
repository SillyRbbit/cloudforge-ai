"""Disposable PostgreSQL server and matching dump clients for the recovery rehearsal."""
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import shlex
import shutil
import signal
import subprocess
import time
from uuid import uuid4


IMAGE = "postgres:16"
LABEL = "cloudforge.recovery.run"


class PostgresError(Exception):
    """An operator-facing diagnostic containing no database or Docker output."""


@contextmanager
def finish_resource_change():
    # A terminal interrupt during create/remove must not race the Docker
    # daemon. Let the bounded CLI operation finish before unwinding.
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


class Server:
    def __init__(self, workspace, docker, socket):
        self.workspace = workspace
        self.container = None
        self.docker = docker
        self.token = uuid4().hex
        self.name = "cloudforge-rehearsal-" + self.token
        self.source = "cloudforge_test_backup_" + self.token
        self.target = self.source + "_copy"  # Keep the full identifier within PostgreSQL’s 63 bytes.
        self.password = secrets.token_urlsafe(32)
        self.docker_env = {"HOME": str(workspace), "PATH": os.defpath, "DOCKER_HOST": "unix://" + str(socket)}

    def cli(self, *args, env=None, timeout=20):
        return subprocess.run([self.docker, *args], env=env or self.docker_env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              check=True, timeout=timeout).stdout.decode().strip()

    def start(self, image):
        with finish_resource_change():
            self.container = self.cli(
                "create", "--pull=never", "--name", self.name, "--label", f"{LABEL}={self.token}",
                "--publish", "127.0.0.1::5432", "--tmpfs", "/var/lib/postgresql/data",
                "--log-driver", "none", "--env", "POSTGRES_PASSWORD", image,
                env={**self.docker_env, "POSTGRES_PASSWORD": self.password})
        self.cli("start", self.container)
        binding = self.cli("port", self.container, "5432/tcp")
        host, port = binding.rsplit(":", 1)
        if host != "127.0.0.1" or not 1 <= int(port) <= 65535:
            raise PostgresError("PostgreSQL requires a run-owned loopback port")
        self.port = port
        # The host API uses TCP and a private libpq password file. The image's
        # own client tools use its local Unix socket as the postgres OS user.
        self.passfile = self.workspace / "pgpass"
        with os.fdopen(os.open(self.passfile, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
            stream.write(f"127.0.0.1:{port}:*:postgres:{self.password}\n")
        self.bin = self.workspace / "pg-bin"
        self.bin.mkdir(mode=0o700)
        for tool in ("pg_dump", "pg_restore"):
            wrapper = self.bin / tool
            wrapper.write_text("#!/bin/sh\nexec " + shlex.join([
                self.docker, "exec", "-i", "--user", "postgres", "--env", "PGDATABASE",
                self.container, tool]) + ' "$@"\n')
            wrapper.chmod(0o700)

        # The image starts a temporary socket-only server during initdb.
        # A TCP readiness check waits for the final server before creating data.
        deadline = time.monotonic() + 40
        while True:
            try:
                self.cli("exec", self.container, "pg_isready", "-q", "-h", "127.0.0.1", timeout=5)
                break
            except subprocess.CalledProcessError:
                if time.monotonic() >= deadline:
                    raise PostgresError("Disposable PostgreSQL did not become ready") from None
                time.sleep(0.2)
        self.create_database(self.source)

    def create_database(self, name):
        self.cli("exec", "--user", "postgres", self.container, "createdb", "--template=template0", name)

    def environment(self, database):
        return {
            "PATH": str(self.bin) + os.pathsep + os.defpath,
            "DOCKER_HOST": self.docker_env["DOCKER_HOST"],
            "PGHOST": "127.0.0.1", "PGPORT": self.port, "PGUSER": "postgres",
            "PGDATABASE": database, "PGPASSFILE": str(self.passfile), "PGCONNECT_TIMEOUT": "3",
            "CLOUDFORGE_DATABASE_URL": f"postgresql+psycopg://postgres@127.0.0.1:{self.port}/{database}",
        }

    def restore(self, dump):
        self.create_database(self.target)
        env = {**self.docker_env, **self.environment(self.target)}
        with dump.open("rb") as stream:
            subprocess.run([self.bin / "pg_restore", "--no-password", "--single-transaction",
                            "--exit-on-error", "--no-owner", "--no-acl", "--dbname", self.target],
                           env=env, stdin=stream, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True, timeout=90)

    def retire_source(self):
        # Without --force this also refuses a remaining source connection.
        self.cli("exec", "--user", "postgres", self.container, "dropdb", self.source)

    def cleanup(self):
        # Also handles an interrupt between Docker creating the container and
        # Python receiving its ID. Always remove by immutable ID after discovery.
        with finish_resource_change():
            selector = f"id={self.container}" if self.container else f"name=^/{self.name}$"
            owned = self.cli("ps", "-aq", "--no-trunc", "--filter", f"label={LABEL}={self.token}",
                             "--filter", selector)
            if owned:
                self.cli("rm", "-fv", owned)


@contextmanager
def disposable_server(workspace):
    docker = shutil.which("docker")
    sockets = (Path("/var/run/docker.sock"), Path.home() / ".docker/run/docker.sock",
               Path(f"/run/user/{os.getuid()}/docker.sock"))
    endpoint = next((path for path in sockets if path.is_socket()), None)
    if not docker or endpoint is None:
        raise PostgresError("PostgreSQL prerequisites require a local Docker Unix socket and CLI")
    server = Server(workspace, docker, endpoint)
    try:
        import psycopg
        image = server.cli("image", "inspect", "--format", "{{.Id}}", IMAGE)
    except (ImportError, OSError, subprocess.SubprocessError):
        raise PostgresError("PostgreSQL prerequisites require psycopg, local Docker and cached postgres:16") from None
    try:
        try:
            server.start(image)
        except (OSError, ValueError, psycopg.Error, subprocess.SubprocessError):
            raise PostgresError("Could not start the disposable PostgreSQL source") from None
        yield server
    finally:
        try:
            server.cleanup()
        except (OSError, subprocess.SubprocessError):
            raise PostgresError(f"Could not confirm cleanup of run-owned container {server.name}") from None
