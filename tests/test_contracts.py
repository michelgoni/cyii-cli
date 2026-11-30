"""Tests for naming contracts with an alias."""

from __future__ import annotations

import datetime
import json

from cyii import cli
from cyii.consumption import HourlyReading
from cyii.store import (
    alias_map,
    connect,
    contracts_matching,
    list_contracts,
    set_alias,
    upsert_contract,
    upsert_invoices,
    upsert_readings,
)

A = "999999999"
B = "888888888"


def _db(tmp_path):
    return connect(tmp_path / "cyii.db")


def _archive(monkeypatch, tmp_path):
    monkeypatch.setattr(cli.config, "db_path", lambda: tmp_path / "cyii.db")


def _nights(start, count):
    readings = []
    for offset in range(count):
        day = start + datetime.timedelta(days=offset)
        readings.extend(
            HourlyReading(datetime.datetime.combine(day, datetime.time(hour)), 0.01)
            for hour in (2, 3, 4)
        )
    return readings


def test_set_alias_names_and_clears_a_contract(tmp_path):
    conn = _db(tmp_path)
    upsert_contract(conn, A)

    assert set_alias(conn, A, "casa") is True
    assert alias_map(conn) == {A: "casa"}

    assert set_alias(conn, A, None) is True
    assert alias_map(conn) == {}


def test_set_alias_reports_an_unknown_contract(tmp_path):
    conn = _db(tmp_path)

    assert set_alias(conn, A, "casa") is False


def test_contracts_matching_looks_at_id_and_alias(tmp_path):
    conn = _db(tmp_path)
    upsert_contract(conn, A, "casa")
    upsert_contract(conn, B, "piso")

    assert contracts_matching(conn, A) == [A]
    assert contracts_matching(conn, "casa") == [A]
    assert contracts_matching(conn, "nada") == []


def test_list_contracts_returns_every_contract_in_order(tmp_path):
    conn = _db(tmp_path)
    upsert_contract(conn, B, "piso")
    upsert_contract(conn, A)

    assert list_contracts(conn) == [(B, "piso"), (A, None)]


def test_cli_alias_names_the_only_contract(monkeypatch, tmp_path, capsys):
    conn = _db(tmp_path)
    upsert_contract(conn, A)
    conn.close()
    _archive(monkeypatch, tmp_path)

    code = cli.main(["contract", "alias", "casa"])

    assert code == 0
    assert "alias guardado: casa" in capsys.readouterr().out
    assert alias_map(_db(tmp_path)) == {A: "casa"}


def test_cli_alias_needs_a_choice_with_two_contracts(monkeypatch, tmp_path, capsys):
    conn = _db(tmp_path)
    upsert_contract(conn, A)
    upsert_contract(conn, B)
    conn.close()
    _archive(monkeypatch, tmp_path)

    code = cli.main(["contract", "alias", "casa"])

    assert code == 2
    assert "2 contratos" in capsys.readouterr().err
    assert alias_map(_db(tmp_path)) == {}


def test_cli_alias_accepts_the_contract_id(monkeypatch, tmp_path, capsys):
    conn = _db(tmp_path)
    upsert_contract(conn, A)
    upsert_contract(conn, B)
    conn.close()
    _archive(monkeypatch, tmp_path)

    code = cli.main(["contract", "alias", "piso", "--contract", B])

    assert code == 0
    assert alias_map(_db(tmp_path)) == {B: "piso"}


def test_cli_alias_clears_the_name(monkeypatch, tmp_path, capsys):
    conn = _db(tmp_path)
    upsert_contract(conn, A, "casa")
    conn.close()
    _archive(monkeypatch, tmp_path)

    code = cli.main(["contract", "alias", "--clear"])

    assert code == 0
    assert "alias borrado" in capsys.readouterr().out
    assert alias_map(_db(tmp_path)) == {}


def test_cli_alias_rejects_an_unknown_contract(monkeypatch, tmp_path, capsys):
    conn = _db(tmp_path)
    upsert_contract(conn, A)
    conn.close()
    _archive(monkeypatch, tmp_path)

    code = cli.main(["contract", "alias", "casa", "--contract", "nada"])

    assert code == 2
    assert "nada" in capsys.readouterr().err


def test_cli_leaks_shows_the_alias(monkeypatch, tmp_path, capsys):
    start = datetime.date.today() - datetime.timedelta(days=6)
    conn = _db(tmp_path)
    upsert_contract(conn, A, "casa")
    upsert_readings(conn, A, _nights(start, 7), "hour")
    conn.close()
    _archive(monkeypatch, tmp_path)

    code = cli.main(["leaks"])

    payload = json.loads(capsys.readouterr().out)["data"]
    assert code == 0
    assert payload[0]["alias"] == "casa"
    assert payload[0]["days_flagged"] == 7


def test_cli_audit_accepts_an_alias(monkeypatch, tmp_path, capsys):
    start = datetime.date(2027, 1, 1)
    conn = _db(tmp_path)
    upsert_contract(conn, A, "casa")
    upsert_invoices(
        conn,
        [
            {
                "id": "F1",
                "contract_id": A,
                "period_start": start.isoformat(),
                "period_end": start.isoformat(),
                "m3": 1.0,
            }
        ],
    )
    conn.close()
    _archive(monkeypatch, tmp_path)

    code = cli.main(["audit", "--contract", "casa"])

    out = capsys.readouterr().out
    assert code == 0
    assert "01/01/2027 - 01/01/2027" in out
    assert "1 factura" in out
