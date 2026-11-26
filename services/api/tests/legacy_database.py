"""Inspect disposable historical schemas without relying on the current ORM."""
from pathlib import Path

from sqlalchemy import JSON, MetaData, create_engine, select

V19_SCHEMA = Path(__file__).parent / "fixtures" / "learner-v19.sql"


def v19_metadata():
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.connection.driver_connection.executescript(V19_SCHEMA.read_text())
            metadata = MetaData()
            metadata.reflect(connection)
        # SQLAlchemy reflection drops this Python-side option on nullable JSON.
        metadata.tables["course_finals"].c.result.type = JSON(none_as_null=True)
        return metadata
    finally:
        engine.dispose()


def historical_rows(engine, metadata, *, include_version=False):
    """Read every old column, including unchanged owner identities after the rename."""
    with engine.connect() as connection:
        current = MetaData()
        current.reflect(connection, only=list(metadata.tables))
        rows = {}
        for name, old in metadata.tables.items():
            if name == "schema_version" and not include_version:
                continue
            physical = current.tables[name].c
            columns = [
                physical.enrollment_id.label("owner_id")
                if old_column.name == "owner_id" and "owner_id" not in physical
                else physical[old_column.name]
                for old_column in old.columns
            ]
            records = connection.execute(select(*columns)).mappings()
            keys = [c.name for c in old.primary_key.columns]
            rows[name] = sorted((dict(row) for row in records), key=lambda row: tuple(row[key] for key in keys))
        return rows
