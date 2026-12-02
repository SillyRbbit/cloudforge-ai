"""Run the private beta bookmark browser test on a disposable PostgreSQL server."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .recovery_postgres import PostgresError, disposable_server

ROOT = Path(__file__).resolve().parents[1]
RUN = """
import { runTests } from './scripts/test-e2e.mjs';
process.exitCode = await runTests(
  ['--build', 'beta-invitation.spec.ts', '--grep', '@beta-bookmarks'], false,
  { url: process.env.CLOUDFORGE_DATABASE_URL, passfile: process.env.PGPASSFILE },
);
"""


def main():
    try:
        with TemporaryDirectory(prefix="cloudforge-beta-bookmarks-") as directory:
            with disposable_server(Path(directory)) as pg:
                settings = pg.environment(pg.source)
                env = {**os.environ, "CLOUDFORGE_DATABASE_URL": settings["CLOUDFORGE_DATABASE_URL"],
                       "PGPASSFILE": settings["PGPASSFILE"]}
                return subprocess.call(["node", "--input-type=module", "-e", RUN], cwd=ROOT, env=env)
    except (OSError, PostgresError) as exc:
        print(f"PostgreSQL bookmark rehearsal could not start or clean up. {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
