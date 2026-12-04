"""Tests for the sync orchestration."""

from __future__ import annotations

import datetime
import json
from pathlib import Path

import pytest

from cyii import auth, cli, config, portal
from cyii.consumption import FetchError, Reading, parse_csv
from cyii.store import upsert_readings
from cyii.http import Response
from cyii.store import connect
from cyii.sync import SyncSummary, run_sync

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
PDF_BYTES = b"%PDF-1.4 fake invoice\n"


class FakePortal:
    """Transport stand-in: serves the synthetic fixtures without network."""

    def __init__(self, daily_csv: str = None, page_status: int = 200) -> None:
        self.consumo_page = (FIXTURES / "consumo_page.html").read_text(encoding="utf-8")
        self.invoices_page = (FIXTURES / "facturas_page.html").read_text(encoding="utf-8")
        if daily_csv is None:
            daily_csv = (FIXTURES / "consumo_diario.csv").read_text(encoding="utf-8")
        self.daily_csv = daily_csv
        self.hourly_csv = (FIXTURES / "consumo_horario.csv").read_text(encoding="utf-8")
        self.page_status = page_status
        self.periodicity = "Diaria"
        self.calls = []

    def get(self, url: str, **kwargs) -> Response:
        self.calls.append(("GET", url, None))
        if url == portal.CONSUMPTION_URL:
            return self._text(self.consumo_page, "text/html", self.page_status)
        if url == portal.INVOICES_URL:
            return self._text(self.invoices_page, "text/html", self.page_status)
        if "export-csv" in url:
            body = self.hourly_csv if self.periodicity == "Horaria" else self.daily_csv
            return self._text(body, "text/csv;charset=UTF-8")
        if "SYNTHFORMAT" in url:
            return Response(
                status=200,
                url=url,
                headers={"content-type": "application/pdf"},
                body=PDF_BYTES,
            )
        raise AssertionError("unexpected GET " + url)

    def post(self, url: str, fields, **kwargs) -> Response:
        self.calls.append(("POST", url, dict(fields)))
        for name, value in fields.items():
            if name.endswith("_periodicidad"):
                self.periodicity = value
        return self._text("<html></html>", "text/html")

    @staticmethod
    def _text(body: str, content_type: str, status: int = 200) -> Response:
        return Response(
            status=status,
            url="https://portal.example/x",
            headers={"content-type": content_type},
            body=body.encode("utf-8"),
        )


def _db(tmp_path):
    return connect(tmp_path / "cyii.db")


def _sync(tmp_path, transport, **options):
    options.setdefault("today", datetime.date(2027, 1, 6))
    return run_sync(transport, _db(tmp_path), invoices_dir=tmp_path / "invoices", **options)


def test_sync_stores_contracts_readings_and_new_invoices(tmp_path):
    transport = FakePortal()

    summary = _sync(tmp_path, transport)

    assert summary.contracts == 1
    assert summary.readings_new == 78
    assert summary.invoices_new == 4
    assert summary.invoices_downloaded == 4
    assert summary.gaps == 0
    assert len(list((tmp_path / "invoices").iterdir())) == 4


def test_sync_is_idempotent_on_a_second_run(tmp_path):
    first = _sync(tmp_path, FakePortal())
    second = _sync(tmp_path, FakePortal())

    assert first.readings_new == 78
    assert second.readings_new == 0
    assert second.invoices_new == 0
    assert second.invoices_downloaded == 0
    assert second.summary_line() == "1 contrato, 0 lecturas nuevas, 0 facturas nuevas, 0 huecos"


def test_sync_refreshes_a_reading_the_portal_widened(tmp_path):
    # A sync during the day stores a partial value for it; the archive must
    # accept the complete one later instead of freezing the first read.
    today = datetime.date(2027, 1, 6)
    conn = _db(tmp_path)
    upsert_readings(conn, "999999999", [Reading(today, 0.0001)], "day")
    conn.close()
    expected = {r.date: r.m3 for r in parse_csv((FIXTURES / "consumo_diario.csv").read_text(encoding="utf-8"))}[today]

    summary = _sync(tmp_path, FakePortal())

    conn = _db(tmp_path)
    stored = conn.execute(
        "SELECT m3 FROM readings WHERE granularity = 'day' AND ts = ?", (today.isoformat(),)
    ).fetchone()[0]
    assert stored == expected
    assert stored != 0.0001
    assert summary.readings_updated == 1
    assert summary.readings_new == 77


def test_sync_does_not_rewrite_a_settled_day(tmp_path):
    # Days outside the open window are not the portal's to change any more.
    settled = datetime.date(2027, 1, 1)
    conn = _db(tmp_path)
    upsert_readings(conn, "999999999", [Reading(settled, 9.99)], "day")
    conn.close()

    _sync(tmp_path, FakePortal())

    conn = _db(tmp_path)
    stored = conn.execute(
        "SELECT m3 FROM readings WHERE granularity = 'day' AND ts = ?", (settled.isoformat(),)
    ).fetchone()[0]
    assert stored == 9.99


def test_sync_records_where_each_pdf_went(tmp_path):
    _sync(tmp_path, FakePortal())
    conn = _db(tmp_path)

    rows = conn.execute(
        "SELECT id, contract_id, pdf_path, downloaded_at FROM invoices ORDER BY id"
    ).fetchall()

    assert [row["id"] for row in rows] == [
        "270000000001",
        "270000000002",
        "270000000003",
        "270000000004",
    ]
    assert all(row["contract_id"] == "999999999" for row in rows)
    assert all(Path(row["pdf_path"]).is_file() for row in rows)
    assert all(row["downloaded_at"] for row in rows)


def test_sync_reports_the_days_the_portal_has_no_daily_reading(tmp_path):
    lines = (FIXTURES / "consumo_diario.csv").read_text(encoding="utf-8").splitlines()
    without_sixth = "\n".join(line for line in lines if "06/01/2027" not in line) + "\n"

    summary = _sync(tmp_path, FakePortal(daily_csv=without_sixth))

    assert summary.readings_new == 77
    assert summary.gaps == 1
    assert "1 hueco" in summary.summary_line()


def test_sync_maps_an_expired_session_to_exit_code_3(tmp_path):
    with pytest.raises(FetchError) as excinfo:
        _sync(tmp_path, FakePortal(page_status=302))

    assert excinfo.value.exit_code == 3


def test_summary_line_uses_plural_forms():
    summary = SyncSummary(
        contracts=3, readings_new=48, invoices_new=1, invoices_downloaded=1, gaps=0
    )

    assert summary.summary_line() == "3 contratos, 48 lecturas nuevas, 1 factura nueva, 0 huecos"
    assert SyncSummary().summary_line() == "0 contratos, 0 lecturas nuevas, 0 facturas nuevas, 0 huecos"


def test_summary_json_shape():
    summary = SyncSummary(contracts=1, readings_new=2, invoices_new=1, gaps=3)

    assert summary.as_dict() == {
        "contracts": 1,
        "readings_new": 2,
        "readings_updated": 0,
        "invoices_new": 1,
        "invoices_downloaded": 0,
        "gaps": 3,
    }


def _cli(monkeypatch, tmp_path, transport):
    monkeypatch.setattr(cli.auth, "load_session", lambda: auth.Session(cookies={"JSESSIONID": "x"}))
    monkeypatch.setattr(cli, "Transport", lambda *args, **kwargs: transport)
    monkeypatch.setattr(cli.config, "db_path", lambda: tmp_path / "cyii.db")
    monkeypatch.setattr(cli.config, "invoices_dir", lambda: tmp_path / "invoices")


def test_cli_sync_prints_the_human_summary(monkeypatch, tmp_path, capsys):
    _cli(monkeypatch, tmp_path, FakePortal())

    code = cli.main(["sync", "--days", "2"])

    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("1 contrato, 78 lecturas nuevas, 4 facturas nuevas, ")
    assert out.rstrip().endswith("huecos")


def test_cli_sync_json_output(monkeypatch, tmp_path, capsys):
    _cli(monkeypatch, tmp_path, FakePortal())

    code = cli.main(["sync", "--days", "2", "--json"])

    payload = json.loads(capsys.readouterr().out)["data"]
    assert code == 0
    assert payload["contracts"] == 1
    assert payload["readings_new"] == 78
    assert payload["invoices_new"] == 4


def test_cli_sync_quiet_is_silent_when_nothing_is_new(monkeypatch, tmp_path, capsys):
    _cli(monkeypatch, tmp_path, FakePortal())
    assert cli.main(["sync", "--days", "2"]) == 0
    capsys.readouterr()

    code = cli.main(["sync", "--days", "2", "--quiet"])

    assert code == 0
    assert capsys.readouterr().out == ""


def test_cli_sync_rejects_zero_days(monkeypatch, tmp_path, capsys):
    _cli(monkeypatch, tmp_path, FakePortal())

    code = cli.main(["sync", "--days", "0"])

    assert code == 2
    assert "días" in capsys.readouterr().err
