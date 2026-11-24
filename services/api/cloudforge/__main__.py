"""Run `python -m cloudforge init-db` before starting the API."""

import argparse

from .config import database_url
from .database import SCHEMA_VERSION, initialize, make_engine


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init-db"])
    parser.parse_args()
    engine = make_engine(database_url())
    initialize(engine)
    engine.dispose()
    print(f"CloudForge schema initialized (version {SCHEMA_VERSION}). Existing learning data preserved; no owner credentials created.")


if __name__ == "__main__":
    main()
