"""Tests for store."""

from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from cyii import config
from cyii.consumption import HourlyReading, Reading, parse_csv
from cyii.store import (
    SCHEMA_VERSION,
    SchemaError,
    connect,
    gaps,
    upsert_invoices,
    upsert_contract,
    upsert_readings,
)

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "consumo_diario.csv"


def _open(tmp_path: Path):
    return connect(tmp_path / "cyii.db")


def test_the_archive_directory_is_private(tmp_path):
    data = tmp_path / "cyii-data"

    connect(data / "cyii.db").close()

    assert (data.stat().st_mode & 0o777) == config.DIR_MODE


def test_connect_creates_schema_with_version(tmp_path):
    conn = _open(tmp_path)

    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }

    assert {"contracts", "readings", "invoices"} <= tables
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_connect_twice_keeps_existing_rows(tmp_path):
    path = tmp_path / "cyii.db"
    first = connect(path)
    upsert_readings(first, "999999999", [Reading(datetime.date(2027, 1, 1), 0.25)], "day")
    first.close()

    second = connect(path)

    assert second.execute("SELECT COUNT(*) FROM readings").fetchone()[0] == 1
    assert second.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_connect_refuses_a_newer_schema(tmp_path):
    path = tmp_path / "cyii.db"
    conn = connect(path)
    conn.execute("PRAGMA user_version = %d" % (SCHEMA_VERSION + 1))
    conn.commit()
    conn.close()

    with pytest.raises(SchemaError):
        connect(path)


def test_importing_the_same_csv_twice_keeps_the_same_row_count(tmp_path):
    readings = parse_csv(FIXTURE.read_text(encoding="utf-8"))
    conn = _open(tmp_path)

    first = upsert_readings(conn, "999999999", readings, "day")
    second = upsert_readings(conn, "999999999", readings, "day")

    assert first.inserted == 30
    assert first.updated == 0
    assert second.inserted == 0
    assert second.unchanged == 30
    assert conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0] == 30


def test_upsert_does_not_overwrite_a_stored_value_without_force(tmp_path):
    conn = _open(tmp_path)
    day = datetime.date(2027, 1, 1)
    upsert_readings(conn, "999999999", [Reading(day, 0.25)], "day")

    result = upsert_readings(conn, "999999999", [Reading(day, 9.75)], "day")

    stored = conn.execute("SELECT m3 FROM readings").fetchone()[0]
    assert stored == pytest.approx(0.25)
    assert result.inserted == 0
    assert result.unchanged == 1


def test_force_overwrites_a_stored_value(tmp_path):
    conn = _open(tmp_path)
    day = datetime.date(2027, 1, 1)
    upsert_readings(conn, "999999999", [Reading(day, 0.25)], "day")

    result = upsert_readings(conn, "999999999", [Reading(day, 9.75)], "day", force=True)

    stored = conn.execute("SELECT m3 FROM readings").fetchone()[0]
    assert stored == pytest.approx(9.75)
    assert result.inserted == 0
    assert result.updated == 1
    assert conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0] == 1


def test_upsert_keeps_granularities_apart(tmp_path):
    conn = _open(tmp_path)
    day = datetime.date(2027, 1, 1)
    hour = datetime.datetime(2027, 1, 1, 3, 0)

    upsert_readings(conn, "999999999", [Reading(day, 0.5)], "day")
    upsert_readings(conn, "999999999", [HourlyReading(hour, 0.125)], "hour")

    assert conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0] == 2


def test_hourly_timestamps_are_stored_as_iso_text(tmp_path):
    conn = _open(tmp_path)
    hour = datetime.datetime(2027, 1, 1, 3, 0)

    upsert_readings(conn, "999999999", [HourlyReading(hour, 0.125)], "hour")

    row = conn.execute("SELECT ts, granularity FROM readings").fetchone()
    assert tuple(row) == ("2027-01-01T03:00:00", "hour")


def test_unknown_granularity_is_rejected(tmp_path):
    conn = _open(tmp_path)

    with pytest.raises(ValueError):
        upsert_readings(conn, "999999999", [Reading(datetime.date(2027, 1, 1), 0.5)], "week")


def test_gaps_lists_days_without_readings(tmp_path):
    conn = _open(tmp_path)
    upsert_readings(
        conn,
        "999999999",
        [
            Reading(datetime.date(2027, 1, 1), 0.5),
            Reading(datetime.date(2027, 1, 2), 0.5),
            Reading(datetime.date(2027, 1, 4), 0.5),
        ],
        "day",
    )

    missing = gaps(conn, "999999999", datetime.date(2027, 1, 1), datetime.date(2027, 1, 5))

    assert missing == [datetime.date(2027, 1, 3), datetime.date(2027, 1, 5)]


def test_gaps_is_empty_when_the_range_is_complete(tmp_path):
    conn = _open(tmp_path)
    upsert_readings(
        conn,
        "999999999",
        [
            Reading(datetime.date(2027, 1, 1), 0.5),
            Reading(datetime.date(2027, 1, 2), 0.5),
        ],
        "day",
    )

    missing = gaps(conn, "999999999", datetime.date(2027, 1, 1), datetime.date(2027, 1, 2))

    assert missing == []


def test_gaps_ignores_other_contracts(tmp_path):
    conn = _open(tmp_path)
    upsert_readings(conn, "999999999", [Reading(datetime.date(2027, 1, 1), 0.5)], "day")

    missing = gaps(conn, "111111111", datetime.date(2027, 1, 1), datetime.date(2027, 1, 2))

    assert missing == [datetime.date(2027, 1, 1), datetime.date(2027, 1, 2)]


def test_gaps_rejects_a_reversed_range(tmp_path):
    conn = _open(tmp_path)

    with pytest.raises(ValueError):
        gaps(conn, "999999999", datetime.date(2027, 1, 2), datetime.date(2027, 1, 1))


def test_upsert_contract_sets_and_keeps_known_fields(tmp_path):
    conn = _open(tmp_path)

    upsert_contract(conn, "999999999", alias="Casa", meter_diameter_mm=20)
    upsert_contract(conn, "999999999", alias="Piso")

    row = conn.execute(
        "SELECT alias, meter_diameter_mm FROM contracts WHERE id = '999999999'"
    ).fetchone()
    assert tuple(row) == ("Piso", 20)


def test_database_path_lives_under_the_home_data_directory():
    assert config.db_path() == Path.home() / "cyii-data" / "cyii.db"
    assert config.invoices_dir() == Path.home() / "cyii-data" / "invoices"


def _invoice(**overrides):
    from cyii.invoices import Invoice

    fields = dict(
        id="270000000001",
        contract_id="999999999",
        issued_on=datetime.date(2027, 3, 3),
        amount_eur=21.45,
        m3=8.0,
        period_start=datetime.date(2027, 1, 1),
        period_end=datetime.date(2027, 3, 2),
        estimated_read=False,
        pdf_url="https://portal.example/factura.pdf",
    )
    fields.update(overrides)
    return Invoice(**fields)


def _invoice_row(invoice, pdf_path=None, downloaded_at=None):
    return {
        "id": invoice.id,
        "contract_id": invoice.contract_id,
        "period_start": invoice.period_start.isoformat(),
        "period_end": invoice.period_end.isoformat(),
        "issued_on": invoice.issued_on.isoformat(),
        "amount_eur": invoice.amount_eur,
        "m3": invoice.m3,
        "estimated_read": int(invoice.estimated_read),
        "pdf_path": pdf_path,
        "downloaded_at": downloaded_at,
    }


def test_upsert_invoices_inserts_and_counts(tmp_path):
    conn = _open(tmp_path)
    rows = [
        _invoice_row(_invoice(), "/tmp/a.pdf", "2027-03-04T10:00:00+01:00"),
        _invoice_row(_invoice(id="270000000002", estimated_read=True)),
    ]

    result = upsert_invoices(conn, rows)

    assert result.inserted == 2
    stored = conn.execute(
        "SELECT id, m3, estimated_read, pdf_path FROM invoices ORDER BY id"
    ).fetchall()
    assert [row["id"] for row in stored] == ["270000000001", "270000000002"]
    assert stored[0]["m3"] == pytest.approx(8.0)
    assert stored[0]["pdf_path"] == "/tmp/a.pdf"
    assert stored[1]["estimated_read"] == 1


def test_upsert_invoices_keeps_a_stored_pdf_path_when_none_is_given(tmp_path):
    conn = _open(tmp_path)
    invoice = _invoice()
    upsert_invoices(conn, [_invoice_row(invoice, "/tmp/a.pdf", "2027-03-04T10:00:00+01:00")])

    result = upsert_invoices(conn, [_invoice_row(invoice)])

    assert result.inserted == 0
    assert conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0] == 1
    assert conn.execute("SELECT pdf_path FROM invoices").fetchone()[0] == "/tmp/a.pdf"


def test_upsert_invoices_requires_an_id(tmp_path):
    conn = _open(tmp_path)

    with pytest.raises(ValueError):
        upsert_invoices(conn, [{"contract_id": "999999999"}])