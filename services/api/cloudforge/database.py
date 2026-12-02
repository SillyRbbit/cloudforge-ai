"""Explicit initialization and transactional serialization for SQLite and PostgreSQL."""

from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from . import enrollment_migration, followups
from .models import FoundryDelayedClaimCheck, FoundryDelayedClaimReview, FoundryFreshClaimCheck, FoundryFreshClaimPractice, FoundryClaimPracticeRetry, FoundryClaimPracticeLink, FoundryLabRun, PolicyPracticeCheck, PolicyPracticeLink, StoragePracticeLink, LivePractical, LiveLabBacking, LiveLabPreparation, LiveLabRun, LiveLabEvent, OverlayRun, OverlayResult, CourseFinal, CoursePosition, PolicyConnectionComparison, FollowupReview, Base, CoachBlock, CoachSession, ExerciseDraft, ExerciseResult, SchemaVersion, ServiceCaseProgress, StudyPlan, SelectorNote, NotePractice, NotePracticeResult, NoteSuggestionDismissal, OutageRun, OutageCheckedResult, OutageReview

from .models import BetaInvitation, BetaRecovery, MockExam, CriterionAssignment, CriterionPractice, ServicePracticeLink

SCHEMA_VERSION = 33


def make_engine(url: str):
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    options = {}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False, "timeout": 15}
    engine = create_engine(url, **options)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
            cursor.close()
    return engine


def initialize(engine) -> None:
    url = make_url(str(engine.url))
    sqlite_path = None
    if engine.dialect.name == "sqlite" and url.database and url.database != ":memory:":
        sqlite_path = Path(url.database)
        sqlite_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with engine.connect() as connection:
        sqlite = engine.dialect.name == "sqlite"
        try:
            if sqlite:
                # SQLite's documented table rebuild requires suspending FK enforcement
                # on this connection outside the transaction. Check every FK before commit.
                connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                connection.begin()
                connection.execute(text("SELECT pg_advisory_xact_lock(80432102)"))
            tables = set(inspect(connection).get_table_names())
            if "schema_version" not in tables:
                if tables.intersection(Base.metadata.tables):
                    raise RuntimeError("Unversioned application tables found; refusing to modify them")
                Base.metadata.create_all(connection)
                connection.execute(SchemaVersion.__table__.insert().values(id=1, version=SCHEMA_VERSION))
            else:
                lock_clause = " FOR UPDATE" if engine.dialect.name == "postgresql" else ""
                version = connection.execute(text("SELECT version FROM schema_version WHERE id = 1" + lock_clause)).scalar_one_or_none()
                # Check before any CREATE/ALTER/UPDATE, including on future schemas.
                if version not in range(1, SCHEMA_VERSION + 1):
                    raise RuntimeError("Unsupported schema version; database left unchanged")
                if version < 20:
                    enrollment_migration.prepare_legacy_enrollments(connection)
                if version == 1:
                    columns = {column["name"] for column in inspect(connection).get_columns("attempts")}
                    if "lesson_id" not in columns:
                        connection.execute(text("ALTER TABLE attempts ADD COLUMN lesson_id VARCHAR(80) NOT NULL DEFAULT 'cka-service-selectors'"))
                    if "lesson_revision" not in columns:
                        connection.execute(text("ALTER TABLE attempts ADD COLUMN lesson_revision INTEGER NOT NULL DEFAULT 1"))
                    StudyPlan.__table__.create(connection, checkfirst=True)
                if version in (1, 2):
                    ExerciseDraft.__table__.create(connection)
                    ExerciseResult.__table__.create(connection)
                if version < 4:
                    CoachSession.__table__.create(connection)
                if version < 5:
                    FollowupReview.__table__.create(connection)
                if version < 6:
                    ServiceCaseProgress.__table__.create(connection, checkfirst=True)
                if version < 7:
                    OutageRun.__table__.create(connection, checkfirst=True)
                    OutageCheckedResult.__table__.create(connection, checkfirst=True)
                if version < 8:
                    OutageReview.__table__.create(connection, checkfirst=True)
                if version < 9:
                    CoachBlock.__table__.create(connection, checkfirst=True)
                if version < 10:
                    SelectorNote.__table__.create(connection, checkfirst=True)
                    NoteSuggestionDismissal.__table__.create(connection, checkfirst=True)
                if version < 11:
                    NotePractice.__table__.create(connection, checkfirst=True)
                    NotePracticeResult.__table__.create(connection, checkfirst=True)
                if version < 12:
                    PolicyConnectionComparison.__table__.create(connection, checkfirst=True)
                if version < 13:
                    CourseFinal.__table__.create(connection, checkfirst=True)
                    CoursePosition.__table__.create(connection, checkfirst=True)
                if version < 14:
                    OverlayRun.__table__.create(connection, checkfirst=True)
                    OverlayResult.__table__.create(connection, checkfirst=True)
                if version < 15:
                    LiveLabRun.__table__.create(connection, checkfirst=True)
                    LiveLabEvent.__table__.create(connection, checkfirst=True)
                if version < 16:
                    LiveLabPreparation.__table__.create(connection, checkfirst=True)
                if version < 17:
                    if "lab_type" not in {col["name"] for col in inspect(connection).get_columns("live_lab_runs")}:
                        connection.execute(text("ALTER TABLE live_lab_runs ADD COLUMN lab_type VARCHAR(16) NOT NULL DEFAULT 'service'"))
                    LiveLabBacking.__table__.create(connection, checkfirst=True)
                if version < 18:
                    LivePractical.__table__.create(connection, checkfirst=True)
                if version < 19:
                    StoragePracticeLink.__table__.create(connection, checkfirst=True)
                if version < 20:
                    enrollment_migration.transfer_legacy_records(connection)
                    if version == 4:
                        followups.migrate_offers(connection)
                    if sqlite:
                        violation = connection.exec_driver_sql("PRAGMA foreign_key_check").first()
                        if violation:
                            raise RuntimeError(f"Foreign key violation in {violation[0]}; migration rolled back")
                if version < 21:
                    # Every schema-20 practical used the same reviewed implementation.
                    # This historical binding must never follow the default for new runs.
                    columns = {c["name"] for c in inspect(connection).get_columns("live_practicals")}
                    if "adapter_id" not in columns:
                        connection.exec_driver_sql("ALTER TABLE live_practicals ADD COLUMN adapter_id VARCHAR(80) NOT NULL DEFAULT 'cka-kubernetes-practical'")
                    if "adapter_revision" not in columns:
                        connection.exec_driver_sql("ALTER TABLE live_practicals ADD COLUMN adapter_revision INTEGER NOT NULL DEFAULT 1")
                if version < 22:
                    PolicyPracticeLink.__table__.create(connection, checkfirst=True)
                    PolicyPracticeCheck.__table__.create(connection, checkfirst=True)
                if version < 23:
                    FoundryLabRun.__table__.create(connection, checkfirst=True)
                if version < 24:
                    FoundryClaimPracticeLink.__table__.create(connection, checkfirst=True)
                if version < 25:
                    FoundryClaimPracticeRetry.__table__.create(connection, checkfirst=True)
                if version < 26:
                    FoundryFreshClaimPractice.__table__.create(connection, checkfirst=True)
                    FoundryFreshClaimCheck.__table__.create(connection, checkfirst=True)
                if version < 27:
                    FoundryDelayedClaimReview.__table__.create(connection, checkfirst=True)
                    FoundryDelayedClaimCheck.__table__.create(connection, checkfirst=True)
                if version < 28:
                    CriterionPractice.__table__.create(connection, checkfirst=True)
                    CriterionAssignment.__table__.create(connection, checkfirst=True)
                if version < 29:
                    ServicePracticeLink.__table__.create(connection, checkfirst=True)
                if version < 30:
                    MockExam.__table__.create(connection, checkfirst=True)
                if version < 31:
                    BetaInvitation.__table__.create(connection, checkfirst=True)
                if version < 32:
                    columns = {column["name"] for column in inspect(connection).get_columns("beta_invitation")}
                    if "revoked_at" not in columns:
                        connection.exec_driver_sql("ALTER TABLE beta_invitation ADD COLUMN revoked_at FLOAT")
                if version < 33:
                    BetaRecovery.__table__.create(connection, checkfirst=True)
                    connection.execute(SchemaVersion.__table__.update().where(SchemaVersion.id == 1).values(version=SCHEMA_VERSION))
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            if sqlite:
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    if sqlite_path is not None:
        sqlite_path.chmod(0o600)


@contextmanager
def write_session(engine, *, info=None):
    with Session(engine, expire_on_commit=False, info={**(info or {}), "write_transaction": True}) as session:
        if engine.dialect.name == "sqlite":
            session.execute(text("BEGIN IMMEDIATE"))
        else:
            session.begin()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def lock_owner(session, owner_id: str):
    # PostgreSQL serializes a learner's create/save/submit operations here;
    # SQLite BEGIN IMMEDIATE already serializes writers across connections.
    from .models import Enrollment
    return session.scalar(select(Enrollment).where(Enrollment.id == owner_id).with_for_update())
