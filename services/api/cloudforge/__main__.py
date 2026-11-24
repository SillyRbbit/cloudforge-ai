"""Run `python -m cloudforge init-db` before starting the API."""

import argparse

from .config import database_url
from .database import SCHEMA_VERSION, initialize, make_engine


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init-db", "validate-content", "publish-content"])
    parser.add_argument("candidate", nargs="?")
    args = parser.parse_args()
    if args.command == "validate-content":
        from .content_registry import load_published
        packs, active = load_published()
        print(f"Validated {len(packs)} immutable content packs; active revision {active}.")
        return
    if args.command == "publish-content":
        if not args.candidate:
            parser.error("publish-content requires a candidate JSON path")
        from .content_registry import publish_pack
        revision = publish_pack(args.candidate)
        print(f"Published content pack revision {revision}; restart the API to activate it.")
        return
    engine = make_engine(database_url())
    initialize(engine)
    engine.dispose()
    print(f"CloudForge schema initialized (version {SCHEMA_VERSION}). Existing learning data preserved; no owner credentials created.")


if __name__ == "__main__":
    main()
