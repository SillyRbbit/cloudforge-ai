"""Run `python -m cloudforge init-db` before starting the API."""

import argparse
import time

from sqlalchemy.exc import SQLAlchemyError

from .config import beta_invites_enabled, database_url
from .database import SCHEMA_VERSION, initialize, make_engine, write_session


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init-db", "validate-content", "publish-content", "issue-beta-invite", "cancel-beta-invite", "revoke-beta-learner", "issue-beta-recovery"])
    parser.add_argument("candidate", nargs="?")
    args = parser.parse_args()
    if args.command == "validate-content":
        from .content_registry import load_published
        packs, active = load_published()
        from .exercise_registry import load_exercises
        from .content_registry import load_curriculum
        selected = next(pack for pack in packs if pack["revision"] == active)
        from .course_final import load_bank
        from .overlay import freeze_inputs
        curriculum = load_curriculum()
        exercises = load_exercises(selected, curriculum)
        final_forms = load_bank(selected, curriculum)["forms"] if active >= 4 else {}
        if active >= 4:
            freeze_inputs()
        from .outage import RECHECK_CATALOG, load_cases
        cases = load_cases() if active >= 3 else {}
        rechecks = load_cases(RECHECK_CATALOG) if active >= 3 else {}
        if cases.keys() & rechecks.keys():
            raise ValueError("Original and recheck case IDs must be distinct")
        from .connection_comparisons import load_snapshot
        from .result_explanations import load_connection_passage, load_passages
        from .note_practice import load_fixtures
        passages = load_passages()
        predictions = load_fixtures()
        load_snapshot()
        load_connection_passage()
        print(f"Validated {len(passages) + 1} reviewed source passages, {len(packs)} immutable content packs, {len(exercises)} active exercises, "
              f"{len(cases)} outage cases, {len(rechecks)} outage recheck variants, {len(predictions)} selector prediction fixtures and 1 NetworkPolicy connection snapshot; "
              f"{len(final_forms)} final assessment forms, {int(active >= 4)} local render fixture; active pack revision {active}.")
        return
    if args.command == "publish-content":
        if not args.candidate:
            parser.error("publish-content requires a candidate JSON path")
        from .content_registry import publish_pack
        revision = publish_pack(args.candidate)
        print(f"Published content pack revision {revision}; restart the API to activate it.")
        return
    if args.command in ("issue-beta-invite", "cancel-beta-invite", "revoke-beta-learner", "issue-beta-recovery"):
        from . import beta_access

        if args.candidate:
            parser.error("Enter the learner's email at the terminal prompt.")
        if args.command != "revoke-beta-learner" and not beta_invites_enabled():
            parser.error("Enable beta invitations for this installation first.")
        engine = make_engine(database_url())
        try:
            if args.command == "issue-beta-invite":
                email = input("Learner email: ")
                with write_session(engine) as db:
                    code = beta_access.issue(db, email, time.time())
                print("Invitation code (expires in 24 hours): " + code)
            elif args.command == "cancel-beta-invite":
                with write_session(engine) as db:
                    canceled = beta_access.cancel(db)
                print("Invitation canceled." if canceled else "No unclaimed invitation to cancel.")
            elif args.command == "issue-beta-recovery":
                email = input("Beta learner email for recovery: ")
                with write_session(engine) as db:
                    code = beta_access.issue_recovery(db, email, clock=time.time)
                print(f"Recovery code (expires in {beta_access.RECOVERY_TTL // 60} minutes): {code}")
            else:
                email = input("Beta learner email to revoke: ")
                with write_session(engine) as db:
                    revoked = beta_access.revoke(db, email, clock=time.time)
                print("Beta access revoked." if revoked else "Beta access was already revoked.")
        except EOFError:
            parser.error("Enter a learner email.")
        except ValueError as exc:
            parser.error(str(exc))
        except SQLAlchemyError:
            parser.error("Could not manage beta access. Check the database and schema.")
        finally:
            engine.dispose()
        return
    engine = make_engine(database_url())
    initialize(engine)
    engine.dispose()
    print(f"CloudForge schema initialized (version {SCHEMA_VERSION}). Existing learning data preserved; no owner credentials created.")


if __name__ == "__main__":
    main()
