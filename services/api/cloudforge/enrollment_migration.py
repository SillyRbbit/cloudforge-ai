"""Schema 20. Transfer the original CKA roots to their owner's compatibility enrollment."""

from sqlalchemy import inspect, select, text, update

from .models import (Attempt, Base, CourseFinal, CriterionPractice, Enrollment, FoundryFreshClaimPractice,
                     FoundryLabRun, MockExam, User, cka_enrollment_values)


def prepare_legacy_enrollments(connection):
    if connection.dialect.name == "postgresql":
        # Old servers don't take the schema lock when saving work. Stabilize the
        # input graph while we check its ownership and transfer its foreign keys.
        tables = sorted(set(inspect(connection).get_table_names()) & Base.metadata.tables.keys())
        quoted = ", ".join(connection.dialect.identifier_preparer.quote(name) for name in tables)
        connection.exec_driver_sql(f"LOCK TABLE {quoted} IN ACCESS EXCLUSIVE MODE")

    Enrollment.__table__.create(connection, checkfirst=True)
    existing = select(Enrollment.id).where(Enrollment.id == User.id, Enrollment.owner_id == User.id,
                                            Enrollment.vendor_id == "cncf", Enrollment.certification_id == "cka",
                                            Enrollment.exam_version == "v1.37")
    missing = connection.scalars(select(User.id).where(~existing.exists())).all()
    if missing:
        from .catalog import ACTIVE_PACK_REVISION
        connection.execute(Enrollment.__table__.insert(),
                           [cka_enrollment_values(owner_id, ACTIVE_PACK_REVISION) for owner_id in missing])


def _rebuild_sqlite_root(connection, table, source_columns):
    # SQLite cannot retarget a foreign key in place. Keep the original SQLite
    # values in a transaction-local copy, including the exact JSON/text bytes.
    quote = connection.dialect.identifier_preparer.quote
    name = quote(table.name)
    mapping = {column.name: "owner_id" if column.name == "enrollment_id" else column.name for column in table.c}
    if "package_revision" not in source_columns:
        mapping.pop("package_revision", None)
    # Recreating a table would remove local indexes or triggers outside the
    # supported schema. Leave these intact and identify the conflicting object.
    expected_indexes = {index.name.replace("_enrollment_id", "_owner_id") for index in table.indexes}
    objects = connection.execute(text(
        "SELECT type, name FROM sqlite_master WHERE tbl_name = :name AND sql IS NOT NULL "
        "AND type IN ('trigger', 'index')"
    ), {"name": table.name})
    for kind, object_name in objects:
        if kind == "trigger" or object_name not in expected_indexes:
            raise RuntimeError(f"Unrecognized {kind} {object_name} on {table.name}; migration rolled back")
    connection.exec_driver_sql(f"CREATE TEMP TABLE enrollment_migration_rows AS SELECT * FROM {name}")
    connection.exec_driver_sql(f"DROP TABLE {name}")
    table.create(connection)
    destination = ", ".join(quote(column) for column in mapping)
    source = ", ".join(quote(column) for column in mapping.values())
    connection.exec_driver_sql(f"INSERT INTO {name} ({destination}) SELECT {source} FROM temp.enrollment_migration_rows")
    connection.exec_driver_sql("DROP TABLE temp.enrollment_migration_rows")


def _retarget_postgres_root(connection, table, source_columns, owner_fk):
    quote = connection.dialect.identifier_preparer.quote
    name = quote(table.name)
    connection.exec_driver_sql(f"ALTER TABLE {name} DROP CONSTRAINT {quote(owner_fk['name'])}")
    connection.exec_driver_sql(f"ALTER TABLE {name} RENAME COLUMN owner_id TO enrollment_id")
    connection.exec_driver_sql(f"ALTER TABLE {name} ADD FOREIGN KEY (enrollment_id) REFERENCES enrollments (id)")
    for index in table.indexes:
        if index.name.endswith("_enrollment_id"):
            previous = index.name.removesuffix("_enrollment_id") + "_owner_id"
            connection.exec_driver_sql(f"ALTER INDEX IF EXISTS {quote(previous)} RENAME TO {quote(index.name)}")
    if "package_revision" in table.c and "package_revision" not in source_columns:
        connection.exec_driver_sql(f"ALTER TABLE {name} ADD COLUMN package_revision INTEGER")


def _bind_saved_releases(connection, table, release_from_snapshot):
    for result in connection.execute(select(table.c.id, table.c.snapshot)).mappings().partitions(256):
        for row in result:
            try:
                revision = release_from_snapshot(row["snapshot"])
            except ValueError as exc:
                raise RuntimeError(f"Inconsistent package provenance in {table.name} {row['id']}: {exc}") from exc
            if revision is not None:
                connection.execute(update(table).where(table.c.id == row["id"]).values(package_revision=revision))


def transfer_legacy_records(connection):
    from .enrollment_edges import validate_legacy_edges
    from .enrollment_provenance import final_release, quiz_release

    validate_legacy_edges(connection)
    inspector = inspect(connection)
    for table in Base.metadata.sorted_tables:
        # These records were introduced after enrollment-scoped persistence.
        if (table in (MockExam.__table__, FoundryLabRun.__table__, FoundryFreshClaimPractice.__table__, CriterionPractice.__table__)
                or "enrollment_id" not in table.c):
            continue
        columns = {column["name"] for column in inspector.get_columns(table.name)}
        foreign_keys = inspector.get_foreign_keys(table.name)
        if "enrollment_id" in columns:
            # An earlier upgrade step can create a table at its current definition.
            scoped = any(fk["constrained_columns"] == ["enrollment_id"] and fk["referred_table"] == "enrollments"
                         and fk["referred_columns"] == ["id"] for fk in foreign_keys)
            if columns != set(table.c.keys()) or not scoped:
                raise RuntimeError(f"Incomplete enrollment schema in {table.name}; migration rolled back")
            continue
        expected = set(table.c.keys()) - {"enrollment_id", "package_revision"} | {"owner_id"}
        if columns != expected:
            raise RuntimeError(f"Unrecognized historical columns in {table.name}; migration rolled back")
        owner_fks = [fk for fk in foreign_keys
                     if fk["constrained_columns"] == ["owner_id"] and fk["referred_table"] == "users"
                     and fk["referred_columns"] == ["id"]]
        if len(owner_fks) != 1:
            raise RuntimeError(f"Missing historical owner foreign key in {table.name}; migration rolled back")
        if connection.dialect.name == "sqlite":
            _rebuild_sqlite_root(connection, table, columns)
        else:
            _retarget_postgres_root(connection, table, columns, owner_fks[0])
        if table is Attempt.__table__:
            _bind_saved_releases(connection, table, quiz_release)
        elif table is CourseFinal.__table__:
            _bind_saved_releases(connection, table, final_release)
