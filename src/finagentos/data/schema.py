"""SQLite schema and hand-rolled migrations.

The schema is small and hand-written SQL is auditable (ARCHITECTURE.md §3),
so no ORM or migration framework is used: migrations are an ordered tuple of
SQL scripts, each identified by a version and the SHA-256 of its SQL.

Invariants:

* the applied version and checksums are recorded in ``schema_migrations``;
  a database whose recorded checksum differs from the code's SQL is refused
  with :class:`~finagentos.data.errors.SchemaVersionError`, because two
  databases with the same version number must behave identically;
* a database newer than the code is refused, never silently downgraded;
* money is stored as ``INTEGER`` minor units and unrounded computed values
  as ``TEXT`` canonical decimal strings — **no ``REAL``/``FLOAT`` column
  may exist** (AGENTS.md rule 7), enforced by :func:`assert_no_real_columns`.
"""

from __future__ import annotations

import sqlite3
from typing import Final

from finagentos.data.errors import SchemaVersionError
from finagentos.domain.serialization import sha256_hexdigest

__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "MIGRATIONS",
    "apply_migrations",
    "assert_no_real_columns",
    "migration_checksum",
    "read_schema_version",
]

#: The schema version this code knows how to read and write.
CURRENT_SCHEMA_VERSION: Final[int] = 4

_MIGRATION_1: Final[str] = """
CREATE TABLE schema_migrations (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    checksum   TEXT NOT NULL
);

CREATE TABLE workspace (
    name                    TEXT    NOT NULL,
    currency                TEXT    NOT NULL,
    currency_exponent       INTEGER NOT NULL,
    fiscal_year_start_month INTEGER NOT NULL,
    model_version           TEXT    NOT NULL,
    created_at              TEXT    NOT NULL
);

CREATE TABLE account (
    id               TEXT PRIMARY KEY,
    code             TEXT NOT NULL UNIQUE,
    name             TEXT NOT NULL,
    type             TEXT NOT NULL,
    category         TEXT,
    sign_rule        TEXT NOT NULL,
    ordinal          INTEGER NOT NULL,
    derived          INTEGER NOT NULL,
    parent_account_id TEXT REFERENCES account(id)
);

CREATE TABLE period (
    id                TEXT PRIMARY KEY,
    start_date        TEXT NOT NULL,
    end_date          TEXT NOT NULL,
    fiscal_year_label TEXT NOT NULL,
    is_closed         INTEGER NOT NULL
);

CREATE TABLE import_batch (
    id              TEXT PRIMARY KEY,
    workspace_id    TEXT NOT NULL,
    kind            TEXT NOT NULL,
    source_path     TEXT NOT NULL,
    source_sha256   TEXT NOT NULL,
    format          TEXT NOT NULL,
    mapping_version TEXT NOT NULL,
    mapping_digest  TEXT NOT NULL,
    row_count       INTEGER NOT NULL,
    imported_at     TEXT NOT NULL,
    status          TEXT NOT NULL
);

CREATE TABLE import_row (
    id                TEXT PRIMARY KEY,
    batch_id          TEXT NOT NULL REFERENCES import_batch(id),
    row_id            TEXT NOT NULL,
    account_id        TEXT NOT NULL REFERENCES account(id),
    period_id         TEXT NOT NULL REFERENCES period(id),
    amount_minor      INTEGER NOT NULL,
    currency          TEXT NOT NULL,
    dimension_json    TEXT NOT NULL,
    raw_json          TEXT NOT NULL,
    row_status        TEXT NOT NULL,
    reason_codes_json TEXT NOT NULL
);

CREATE TABLE driver_assumption (
    id             TEXT PRIMARY KEY,
    account_id     TEXT NOT NULL REFERENCES account(id),
    period_scope   TEXT NOT NULL,
    driver_key     TEXT NOT NULL,
    quantity_text  TEXT NOT NULL,
    rate_minor     INTEGER,
    unit           TEXT,
    effective_from TEXT NOT NULL
);

CREATE TABLE model_snapshot (
    id                  TEXT PRIMARY KEY,
    workspace_id        TEXT NOT NULL,
    model_version       TEXT NOT NULL,
    schema_versions_json TEXT NOT NULL,
    input_digest        TEXT NOT NULL,
    mapping_digest      TEXT NOT NULL,
    state_digest        TEXT NOT NULL,
    created_at          TEXT NOT NULL,
    manifest_json       TEXT NOT NULL
);

CREATE TABLE model_cell (
    snapshot_id      TEXT NOT NULL REFERENCES model_snapshot(id),
    cell_key         TEXT NOT NULL,
    metric_identity  TEXT NOT NULL,
    account_id       TEXT REFERENCES account(id),
    period_id        TEXT REFERENCES period(id),
    currency         TEXT NOT NULL,
    unit_kind        TEXT NOT NULL,
    unit_scale       INTEGER NOT NULL,
    comparison_basis TEXT NOT NULL,
    direction        TEXT NOT NULL,
    value_text       TEXT NOT NULL,
    value_minor      INTEGER,
    formula          TEXT,
    lineage_json     TEXT NOT NULL,
    ordinal          INTEGER NOT NULL,
    PRIMARY KEY (snapshot_id, cell_key)
);

CREATE TABLE claim (
    id                    TEXT PRIMARY KEY,
    snapshot_id           TEXT NOT NULL REFERENCES model_snapshot(id),
    claim_type            TEXT NOT NULL,
    text                  TEXT NOT NULL,
    typed_json            TEXT NOT NULL,
    evidence_json         TEXT NOT NULL,
    status                TEXT NOT NULL,
    reason_code           TEXT,
    model_id              TEXT,
    prompt_version        TEXT,
    fact_pack_digest      TEXT,
    tool_registry_version TEXT,
    created_at            TEXT NOT NULL
);

CREATE TABLE claim_review (
    id         TEXT PRIMARY KEY,
    claim_id   TEXT NOT NULL REFERENCES claim(id),
    reviewer   TEXT NOT NULL,
    decision   TEXT NOT NULL,
    reason     TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE agent_run (
    id                    TEXT PRIMARY KEY,
    question              TEXT NOT NULL,
    model_id              TEXT,
    prompt_version        TEXT,
    tool_registry_version TEXT NOT NULL,
    status                TEXT NOT NULL,
    budget_json           TEXT NOT NULL,
    used_json             TEXT NOT NULL,
    started_at            TEXT,
    finished_at           TEXT,
    error_code            TEXT
);

CREATE TABLE agent_tool_call (
    id             TEXT PRIMARY KEY,
    run_id         TEXT NOT NULL REFERENCES agent_run(id),
    seq            INTEGER NOT NULL,
    tool           TEXT NOT NULL,
    args_json      TEXT NOT NULL,
    result_summary TEXT NOT NULL,
    duration_ms    INTEGER,
    outcome        TEXT NOT NULL,
    violation_kind TEXT,
    payload_bytes  INTEGER NOT NULL
);

CREATE TABLE prompt_record (
    id              TEXT PRIMARY KEY,
    run_id          TEXT REFERENCES agent_run(id),
    model_id        TEXT,
    prompt_version  TEXT,
    prompt_text     TEXT NOT NULL,
    response_text   TEXT NOT NULL,
    secret_redacted INTEGER NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE TABLE change_log (
    seq              INTEGER PRIMARY KEY AUTOINCREMENT,
    actor            TEXT NOT NULL,
    ts               TEXT NOT NULL,
    operation        TEXT NOT NULL,
    entity           TEXT NOT NULL,
    entity_ids_json  TEXT NOT NULL,
    payload_digest   TEXT NOT NULL
);

CREATE TRIGGER change_log_no_update
BEFORE UPDATE ON change_log
BEGIN
    SELECT RAISE(ABORT, 'change log is append-only');
END;

CREATE TRIGGER change_log_no_delete
BEFORE DELETE ON change_log
BEGIN
    SELECT RAISE(ABORT, 'change log is append-only');
END;
"""

#: Migration 2 makes the claim ledger self-contained and append-only.
#:
#: * ``verification_version`` records the verifier/registry version that
#:   produced the stored verdict (``tool_registry_version`` is kept for the
#:   tool-registry metadata documented in ARCHITECTURE.md §6);
#: * ``reasons_json`` records every reason code, not only the first one, so
#:   a verification result can be replayed verbatim;
#: * update/delete triggers make the durable ledger append-only, exactly
#:   like ``change_log``.  Reviewer actions append to ``claim_review`` and
#:   never overwrite the original verification result.
_MIGRATION_2: Final[str] = """
ALTER TABLE claim ADD COLUMN reasons_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE claim ADD COLUMN verification_version TEXT;

CREATE TRIGGER claim_no_update
BEFORE UPDATE ON claim
BEGIN
    SELECT RAISE(ABORT, 'claim ledger is append-only');
END;

CREATE TRIGGER claim_no_delete
BEFORE DELETE ON claim
BEGIN
    SELECT RAISE(ABORT, 'claim ledger is append-only');
END;

CREATE TRIGGER claim_review_no_update
BEFORE UPDATE ON claim_review
BEGIN
    SELECT RAISE(ABORT, 'claim review ledger is append-only');
END;

CREATE TRIGGER claim_review_no_delete
BEFORE DELETE ON claim_review
BEGIN
    SELECT RAISE(ABORT, 'claim review ledger is append-only');
END;
"""

#: Migration 3 records *why* a computed value is unavailable.
#:
#: Before v3 a persisted cell stored an empty ``value_text`` for every
#: unavailable fact, so a ``zero_budget`` percentage read back as the generic
#: ``missing_value``.  ``value_reason`` now carries the exact kernel reason
#: (``zero_budget``, ``missing_actual``, ``missing_budget``, ``undefined_margin``
#: and the other documented reason strings) verbatim.  Legacy rows keep
#: ``NULL``: the column is nullable on purpose, because inventing a historical
#: reason that was never recorded would be worse than a documented neutral
#: fallback at the read boundary.
_MIGRATION_3: Final[str] = """
ALTER TABLE model_cell ADD COLUMN value_reason TEXT;
"""

#: Migration 4 persists derived advanced window results and the B15 audit
#: trail.
#:
#: * ``advanced_window_result`` is a *derived* artefact: it is bound to one
#:   verified snapshot and stores the canonical result digest of the window
#:   calculation.  It never replaces or mutates a model cell, and a window
#:   result can be independently recomputed from the snapshot inputs.
#: * ``audit_run`` records the controls that were evaluated, over which
#:   periods and with which control-set version.
#: * ``audit_finding`` stores the original deterministic finding.  It is
#:   append-only: a human review is a separate ``audit_review`` row and can
#:   never rewrite the control outcome.
#: * ``audit_review`` is append-only review history.  ``reviewer`` is a local
#:   label, not an authenticated identity; the API token authorises the
#:   operation.
_MIGRATION_4: Final[str] = """
CREATE TABLE advanced_window_result (
    snapshot_id       TEXT    NOT NULL REFERENCES model_snapshot(id),
    result_id         TEXT    NOT NULL,
    window_type       TEXT    NOT NULL,
    window_token      TEXT    NOT NULL,
    metric_identity   TEXT    NOT NULL,
    metric            TEXT    NOT NULL,
    kind              TEXT    NOT NULL,
    status            TEXT    NOT NULL,
    currency          TEXT    NOT NULL,
    actual_label      TEXT    NOT NULL,
    comparison_label  TEXT    NOT NULL,
    source_digest     TEXT    NOT NULL,
    result_digest     TEXT    NOT NULL,
    value_text        TEXT    NOT NULL,
    comparison_text   TEXT    NOT NULL,
    variation_text    TEXT    NOT NULL,
    ratio_text        TEXT    NOT NULL,
    created_at        TEXT    NOT NULL,
    PRIMARY KEY (snapshot_id, result_id),
    UNIQUE (snapshot_id, metric_identity)
);

CREATE TRIGGER advanced_window_result_no_update
BEFORE UPDATE ON advanced_window_result
BEGIN
    SELECT RAISE(ABORT, 'advanced window results are append-only');
END;

CREATE TRIGGER advanced_window_result_no_delete
BEFORE DELETE ON advanced_window_result
BEGIN
    SELECT RAISE(ABORT, 'advanced window results are append-only');
END;

CREATE TABLE audit_run (
    id                 TEXT PRIMARY KEY,
    workspace_id       TEXT NOT NULL,
    snapshot_id        TEXT NOT NULL REFERENCES model_snapshot(id),
    input_digest       TEXT NOT NULL,
    model_version      TEXT NOT NULL,
    periods_json       TEXT NOT NULL,
    dimension          TEXT,
    control_set_version TEXT NOT NULL,
    counts_json        TEXT NOT NULL,
    created_at         TEXT NOT NULL
);

CREATE TABLE audit_finding (
    finding_id       TEXT PRIMARY KEY,
    run_id           TEXT NOT NULL REFERENCES audit_run(id),
    snapshot_id      TEXT NOT NULL,
    input_digest     TEXT NOT NULL,
    control_id       TEXT NOT NULL,
    control_version  TEXT NOT NULL,
    period_id        TEXT NOT NULL,
    account_code     TEXT,
    classification   TEXT NOT NULL,
    status           TEXT NOT NULL,
    observed         TEXT,
    expected         TEXT,
    reason           TEXT NOT NULL,
    currency         TEXT NOT NULL,
    evidence_json    TEXT NOT NULL,
    dimensions_json  TEXT NOT NULL
);

CREATE TRIGGER audit_finding_no_update
BEFORE UPDATE ON audit_finding
BEGIN
    SELECT RAISE(ABORT, 'audit findings are append-only');
END;

CREATE TRIGGER audit_finding_no_delete
BEFORE DELETE ON audit_finding
BEGIN
    SELECT RAISE(ABORT, 'audit findings are append-only');
END;

CREATE TABLE audit_review (
    id             TEXT PRIMARY KEY,
    finding_id     TEXT NOT NULL REFERENCES audit_finding(finding_id),
    reviewer       TEXT NOT NULL,
    decision       TEXT NOT NULL,
    reason         TEXT NOT NULL,
    previous_state TEXT NOT NULL,
    created_at     TEXT NOT NULL
);

CREATE TRIGGER audit_review_no_update
BEFORE UPDATE ON audit_review
BEGIN
    SELECT RAISE(ABORT, 'audit review history is append-only');
END;

CREATE TRIGGER audit_review_no_delete
BEFORE DELETE ON audit_review
BEGIN
    SELECT RAISE(ABORT, 'audit review history is append-only');
END;
"""

#: Ordered migrations.  Each entry is ``(version, sql)``; the checksum of the
#: SQL is recorded and re-verified on every open.
MIGRATIONS: Final[tuple[tuple[int, str], ...]] = (
    (1, _MIGRATION_1),
    (2, _MIGRATION_2),
    (3, _MIGRATION_3),
    (4, _MIGRATION_4),
)


def migration_checksum(sql: str) -> str:
    """Return the SHA-256 hex digest of a migration's SQL text."""
    return sha256_hexdigest(sql.encode("utf-8"))


def read_schema_version(connection: sqlite3.Connection) -> int:
    """Return the applied schema version, or ``0`` for a fresh database."""
    has_table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    if has_table is None:
        return 0
    row = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    if row is None or row[0] is None:
        raise SchemaVersionError("schema_migrations holds no applied version")
    version = row[0]
    if not isinstance(version, int):
        raise SchemaVersionError(f"schema version is not an integer: {version!r}")
    return version


def apply_migrations(
    connection: sqlite3.Connection,
    *,
    applied_at: str,
) -> None:
    """Apply every pending migration inside one transaction.

    Args:
        connection: the SQLite connection to migrate.
        applied_at: the recorded timestamp; injected by the caller so the
            migrations remain deterministic in tests.

    Raises:
        SchemaVersionError: the database is newer than the code, or a stored
            checksum does not match the SQL shipped in this version.
    """
    current = read_schema_version(connection)
    if current > CURRENT_SCHEMA_VERSION:
        raise SchemaVersionError(
            f"workspace schema version {current} is newer than the supported "
            f"version {CURRENT_SCHEMA_VERSION}"
        )
    for version, sql in MIGRATIONS:
        if version <= current:
            _verify_checksum(connection, version, sql)
            continue
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.executescript(sql)
            connection.execute(
                "INSERT INTO schema_migrations (version, applied_at, checksum) VALUES (?, ?, ?)",
                (version, applied_at, migration_checksum(sql)),
            )
            connection.commit()
        except sqlite3.Error as error:
            connection.rollback()
            raise SchemaVersionError(f"migration {version} failed: {error}") from error


def _verify_checksum(connection: sqlite3.Connection, version: int, sql: str) -> None:
    row = connection.execute(
        "SELECT checksum FROM schema_migrations WHERE version = ?", (version,)
    ).fetchone()
    if row is None:
        raise SchemaVersionError(f"migration {version} is recorded without a checksum")
    stored = row[0]
    if stored != migration_checksum(sql):
        raise SchemaVersionError(
            f"migration {version} checksum mismatch: the SQL of an applied "
            "migration changed in the code"
        )


def assert_no_real_columns(connection: sqlite3.Connection) -> None:
    """Refuse any ``REAL``/``FLOAT``/``DOUBLE`` column in the schema.

    Binary floating point is not allowed for financial values (AGENTS.md
    rule 7); this walk over ``PRAGMA table_info`` turns the rule into a test.
    """
    tables = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    for (table,) in tables:
        for column in connection.execute(f'PRAGMA table_info("{table}")'):
            column_type = str(column[2]).upper()
            if column_type in {"REAL", "FLOAT", "DOUBLE"}:
                raise SchemaVersionError(
                    f"table {table} declares binary-float column {column[1]!r}"
                )
