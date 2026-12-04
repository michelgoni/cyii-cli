"""SQLite storage: schema migrations and idempotent upserts."""

from __future__ import annotations

import datetime
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from . import config

SCHEMA_VERSION = 1

GRANULARITIES = ("hour", "day")
DEFAULT_GRANULARITY = "day"

DB_MODE = 0o600

_SCHEMA = """
CREATE TABLE IF NOT EXISTS contracts (
  id TEXT PRIMARY KEY,
  alias TEXT,
  meter_diameter_mm INTEGER
);
CREATE TABLE IF NOT EXISTS readings (
  contract_id TEXT NOT NULL,
  ts TEXT NOT NULL,
  m3 REAL NOT NULL,
  granularity TEXT NOT NULL CHECK (granularity IN ('hour', 'day')),
  source TEXT NOT NULL DEFAULT 'portal',
  PRIMARY KEY (contract_id, ts, granularity)
);
CREATE TABLE IF NOT EXISTS invoices (
  id TEXT PRIMARY KEY,
  contract_id TEXT,
  period_start TEXT,
  period_end TEXT,
  issued_on TEXT,
  amount_eur REAL,
  m3 REAL,
  estimated_read INTEGER,
  pdf_path TEXT,
  downloaded_at TEXT
);
"""

_UPSERT_READING = (
    "INSERT INTO readings (contract_id, ts, m3, granularity, source)"
    " VALUES (?, ?, ?, ?, ?)"
    " ON CONFLICT (contract_id, ts, granularity) DO NOTHING"
)

_UPSERT_READING_FORCED = (
    "INSERT INTO readings (contract_id, ts, m3, granularity, source)"
    " VALUES (?, ?, ?, ?, ?)"
    " ON CONFLICT (contract_id, ts, granularity)"
    " DO UPDATE SET m3 = excluded.m3, source = excluded.source"
)

_UPSERT_CONTRACT = (
    "INSERT INTO contracts (id, alias, meter_diameter_mm) VALUES (?, ?, ?)"
    " ON CONFLICT (id) DO UPDATE SET"
    " alias = COALESCE(excluded.alias, contracts.alias),"
    " meter_diameter_mm = COALESCE(excluded.meter_diameter_mm,"
    " contracts.meter_diameter_mm)"
)


class SchemaError(RuntimeError):
    """The database was written by a newer version of this CLI."""


@dataclass(frozen=True)
class UpsertResult:
    """What one upsert batch changed, so a sync can report it."""

    inserted: int = 0
    updated: int = 0
    unchanged: int = 0


def connect(path) -> sqlite3.Connection:
    """Open (creating it if needed) the archive and bring its schema up to date.

    The file is created with mode 0600: it holds personal consumption data.
    """
    path = Path(path)
    config.ensure_private_dir(path.parent)

    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        _migrate(conn)
        _restrict_mode(path)
    except Exception:
        conn.close()
        raise
    return conn


def _restrict_mode(path: Path) -> None:
    try:
        if (path.stat().st_mode & 0o777) != DB_MODE:
            os.chmod(path, DB_MODE)
    except OSError:  # pragma: no cover - only on filesystems without modes
        pass


def _migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise SchemaError(
            "the database was written by a newer cyii (schema version %d,"
            " this build knows %d); upgrade cyii" % (version, SCHEMA_VERSION)
        )
    if version == SCHEMA_VERSION:
        return
    with conn:
        conn.executescript(_SCHEMA)
        conn.execute("PRAGMA user_version = %d" % SCHEMA_VERSION)


def _check_granularity(granularity: str) -> None:
    if granularity not in GRANULARITIES:
        raise ValueError(
            "granularity is %r, expected one of %s"
            % (granularity, ", ".join(repr(item) for item in GRANULARITIES))
        )


def _timestamp(reading, granularity: str) -> str:
    """ISO 8601 text for a daily or hourly reading, as the schema stores it."""
    if granularity == "day":
        day = getattr(reading, "date", None)
        if day is None:
            raise TypeError("daily readings need a .date attribute, got %r" % (reading,))
        return day.isoformat()
    stamp = getattr(reading, "ts", None)
    if stamp is None:
        raise TypeError("hourly readings need a .ts attribute, got %r" % (reading,))
    return stamp.isoformat()


def upsert_contract(
    conn: sqlite3.Connection,
    contract_id: str,
    alias: str = None,
    meter_diameter_mm: int = None,
) -> None:
    """Insert a contract or fill in the fields that are known this time."""
    with conn:
        conn.execute(_UPSERT_CONTRACT, (contract_id, alias, meter_diameter_mm))


def list_contracts(conn: sqlite3.Connection) -> List[Tuple[str, Optional[str]]]:
    """Every archived contract as (id, alias), ordered by id."""
    return [
        (row[0], row[1])
        for row in conn.execute("SELECT id, alias FROM contracts ORDER BY id")
    ]


def alias_map(conn: sqlite3.Connection) -> Dict[str, str]:
    """Only the contracts that have a name, as id -> alias."""
    return {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT id, alias FROM contracts WHERE alias IS NOT NULL ORDER BY id"
        )
    }


def contracts_matching(conn: sqlite3.Connection, value: str) -> List[str]:
    """Contract ids whose id or alias is exactly the given value."""
    return [
        row[0]
        for row in conn.execute(
            "SELECT id FROM contracts WHERE id = ? OR alias = ? ORDER BY id",
            (value, value),
        )
    ]


def has_invoices_for(conn: sqlite3.Connection, contract_id: str) -> bool:
    """Whether any archived invoice belongs to that contract id."""
    row = conn.execute(
        "SELECT 1 FROM invoices WHERE contract_id = ? LIMIT 1", (contract_id,)
    ).fetchone()
    return row is not None


def set_alias(
    conn: sqlite3.Connection, contract_id: str, alias: Optional[str]
) -> bool:
    """Name one contract, or clear the name with None; False if unknown."""
    with conn:
        cursor = conn.execute(
            "UPDATE contracts SET alias = ? WHERE id = ?", (alias, contract_id)
        )
    return cursor.rowcount > 0


def upsert_readings(
    conn: sqlite3.Connection,
    contract_id: str,
    readings: Iterable,
    granularity: str = DEFAULT_GRANULARITY,
    force: bool = False,
    source: str = "portal",
) -> UpsertResult:
    """Store readings for one contract, ignoring the keys already present.

    Running the same export twice is a no-op: a stored value is never
    overwritten unless ``force`` is true, because a value already in the
    archive may come from a better source. Repeated timestamps inside one
    batch keep the last value.
    """
    _check_granularity(granularity)

    values = {}
    for reading in readings:
        values[_timestamp(reading, granularity)] = reading.m3
    if not values:
        return UpsertResult()

    before = _reading_count(conn, contract_id, granularity)
    rows = [
        (contract_id, ts, values[ts], granularity, source) for ts in sorted(values)
    ]
    with conn:
        conn.executemany(_UPSERT_READING_FORCED if force else _UPSERT_READING, rows)
    inserted = _reading_count(conn, contract_id, granularity) - before
    rest = len(rows) - inserted
    if force:
        return UpsertResult(inserted=inserted, updated=rest)
    return UpsertResult(inserted=inserted, unchanged=rest)


def refresh_readings(
    conn: sqlite3.Connection,
    contract_id: str,
    readings: Iterable,
    granularity: str = DEFAULT_GRANULARITY,
    since: Optional[datetime.date] = None,
    source: str = "portal",
) -> UpsertResult:
    """Reconcile the readings the portal may still change.

    A day is archived while it is still running, so its first stored value is
    partial. ``upsert_readings`` never overwrites -- that protects the archive
    from a worse source -- but it would freeze that partial value forever.
    This updates only the timestamps at or after ``since``, and only when the
    value actually differs, so a repeated sync stays a no-op.
    """
    _check_granularity(granularity)
    if since is None:
        raise ValueError("refresh_readings needs the date from which the portal may still change")

    cutoff = since.isoformat()
    values = {}
    for reading in readings:
        ts = _timestamp(reading, granularity)
        if ts[:10] >= cutoff:
            values[ts] = reading.m3
    if not values:
        return UpsertResult()

    existing = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT ts, m3 FROM readings"
            " WHERE contract_id = ? AND granularity = ? AND ts >= ?",
            (contract_id, granularity, cutoff),
        )
    }
    inserted = updated = 0
    with conn:
        for ts in sorted(values):
            m3 = values[ts]
            if ts not in existing:
                conn.execute(
                    "INSERT INTO readings (contract_id, ts, m3, granularity, source)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (contract_id, ts, m3, granularity, source),
                )
                inserted += 1
            elif float(existing[ts]) != float(m3):
                conn.execute(
                    "UPDATE readings SET m3 = ?, source = ?"
                    " WHERE contract_id = ? AND ts = ? AND granularity = ?",
                    (m3, source, contract_id, ts, granularity),
                )
                updated += 1
    return UpsertResult(
        inserted=inserted, updated=updated, unchanged=len(values) - inserted - updated
    )


_INVOICE_COLUMNS = (
    "id",
    "contract_id",
    "period_start",
    "period_end",
    "issued_on",
    "amount_eur",
    "m3",
    "estimated_read",
    "pdf_path",
    "downloaded_at",
)

_UPSERT_INVOICE = (
    "INSERT INTO invoices (id, contract_id, period_start, period_end,"
    " issued_on, amount_eur, m3, estimated_read, pdf_path, downloaded_at)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    " ON CONFLICT (id) DO UPDATE SET"
    " pdf_path = COALESCE(excluded.pdf_path, invoices.pdf_path),"
    " downloaded_at = COALESCE(excluded.downloaded_at, invoices.downloaded_at)"
)


def _row_value(row, column: str):
    value = row.get(column)
    if column == "estimated_read" and value is not None:
        return 1 if value else 0
    return value


def upsert_invoices(conn: sqlite3.Connection, rows) -> UpsertResult:
    """Insert invoice rows, keeping the PDF path already stored for an id.

    Each row is a mapping with the invoice columns; only ``id`` is required.
    A repeated id inside one batch keeps the last row.
    """
    payload = {}
    for row in rows:
        invoice_id = row.get("id")
        if not invoice_id:
            raise ValueError("each invoice row needs an id")
        payload[str(invoice_id)] = tuple(
            _row_value(row, column) for column in _INVOICE_COLUMNS
        )
    if not payload:
        return UpsertResult()

    ids = sorted(payload)
    existing = set()
    chunk = 500
    for start in range(0, len(ids), chunk):
        part = ids[start:start + chunk]
        placeholders = ",".join("?" for _ in part)
        existing.update(
            row[0]
            for row in conn.execute(
                "SELECT id FROM invoices WHERE id IN (%s)" % placeholders, part
            )
        )

    with conn:
        conn.executemany(_UPSERT_INVOICE, [payload[invoice_id] for invoice_id in ids])

    inserted = len([invoice_id for invoice_id in ids if invoice_id not in existing])
    return UpsertResult(inserted=inserted, updated=len(ids) - inserted)

def _reading_count(
    conn: sqlite3.Connection, contract_id: str, granularity: str
) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM readings WHERE contract_id = ? AND granularity = ?",
        (contract_id, granularity),
    ).fetchone()
    return row[0]


def gaps(
    conn: sqlite3.Connection,
    contract_id: str,
    start: datetime.date,
    end: datetime.date,
    granularity: str = DEFAULT_GRANULARITY,
) -> List[datetime.date]:
    """Days in the inclusive range with no stored reading of that granularity."""
    _check_granularity(granularity)
    if end < start:
        raise ValueError("the end date is before the start date")

    stored = {
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT substr(ts, 1, 10) FROM readings"
            " WHERE contract_id = ? AND granularity = ?"
            " AND substr(ts, 1, 10) BETWEEN ? AND ?",
            (contract_id, granularity, start.isoformat(), end.isoformat()),
        )
    }

    missing = []
    cursor = start
    while cursor <= end:
        if cursor.isoformat() not in stored:
            missing.append(cursor)
        cursor += datetime.timedelta(days=1)
    return missing
