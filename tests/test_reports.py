"""Tests for reports."""

from __future__ import annotations

import datetime
import json
from pathlib import Path

import pytest

from cyii import cli, contract, reports
from cyii.consumption import HourlyReading, Reading, parse_csv
from cyii.invoices import parse_invoices
from cyii.store import (
    connect,
    set_alias,
    upsert_contract,
    upsert_invoices,
    upsert_readings,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
CONTRACT = "999999999"


def _open(tmp_path):
    return connect(tmp_path / "cyii.db")


def _invoice_row(invoice_id, start, end, m3, contract=CONTRACT, estimated=False):
    return {
        "id": invoice_id,
        "contract_id": contract,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "issued_on": end.isoformat(),
        "amount_eur": 20.0,
        "m3": m3,
        "estimated_read": 1 if estimated else 0,
    }


def _days(start, count, m3):
    return [
        Reading(start + datetime.timedelta(days=offset), m3)
        for offset in range(count)
    ]


def _hourly(day, m3=0.02):
    return [
        HourlyReading(datetime.datetime.combine(day, datetime.time(hour)), m3)
        for hour in range(24)
    ]


def _audit_one(tmp_path, invoice, readings, granularity="day"):
    conn = _open(tmp_path)
    upsert_invoices(conn, [invoice])
    if readings:
        upsert_readings(conn, invoice["contract_id"], readings, granularity)
    return reports.audit_invoices(conn)[0]


def test_audit_compares_billed_m3_with_measured_consumption(tmp_path):
    start = datetime.date(2027, 1, 1)
    invoice = _invoice_row("A1", start, start + datetime.timedelta(days=9), 2.0)

    audit = _audit_one(tmp_path, invoice, _days(start, 10, 0.2))

    assert audit.billed_m3 == 2.0
    assert audit.measured_m3 == pytest.approx(2.0)
    assert audit.deviation_pct == pytest.approx(0.0)
    assert audit.days_measured == 10
    assert audit.days_expected == 10
    assert audit.complete is True
    assert audit.flagged is False
    assert audit.estimated is False


def test_audit_flags_a_deviation_above_the_tolerance(tmp_path):
    start = datetime.date(2027, 1, 1)
    invoice = _invoice_row("A1", start, start + datetime.timedelta(days=9), 2.0)

    audit = _audit_one(tmp_path, invoice, _days(start, 10, 0.22))

    assert audit.deviation_pct == pytest.approx(10.0)
    assert audit.flagged is True


def test_audit_flags_underbilling_too(tmp_path):
    start = datetime.date(2027, 1, 1)
    invoice = _invoice_row("A1", start, start + datetime.timedelta(days=9), 2.0)

    audit = _audit_one(tmp_path, invoice, _days(start, 10, 0.18))

    assert audit.deviation_pct == pytest.approx(-10.0)
    assert audit.flagged is True


def test_audit_does_not_flag_a_deviation_at_the_tolerance(tmp_path):
    start = datetime.date(2027, 1, 1)
    invoice = _invoice_row("A1", start, start + datetime.timedelta(days=9), 2.0)

    audit = _audit_one(tmp_path, invoice, _days(start, 10, 0.21))

    assert round(audit.deviation_pct, 1) == 5.0
    assert audit.flagged is False


def test_audit_reports_whether_the_reading_was_estimated(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_invoices(
        conn,
        [
            _invoice_row("A1", start, start + datetime.timedelta(days=4), 1.0),
            _invoice_row(
                "A2",
                start + datetime.timedelta(days=5),
                start + datetime.timedelta(days=9),
                1.0,
                estimated=True,
            ),
        ],
    )
    upsert_readings(conn, CONTRACT, _days(start, 10, 0.1), "day")

    audits = reports.audit_invoices(conn)

    assert [audit.invoice_id for audit in audits] == ["A2", "A1"]
    assert [audit.estimated for audit in audits] == [True, False]


def test_audit_withholds_the_deviation_when_the_period_has_gaps(tmp_path):
    start = datetime.date(2027, 1, 1)
    invoice = _invoice_row("A1", start, start + datetime.timedelta(days=9), 2.0)

    audit = _audit_one(tmp_path, invoice, _days(start, 5, 0.2))

    assert audit.days_measured == 5
    assert audit.complete is False
    assert audit.deviation_pct is None
    assert audit.flagged is False


def test_audit_flags_provable_overbilling_when_the_period_has_gaps(tmp_path):
    start = datetime.date(2027, 1, 1)
    invoice = _invoice_row("A1", start, start + datetime.timedelta(days=9), 1.0)

    audit = _audit_one(tmp_path, invoice, _days(start, 5, 0.3))

    assert audit.complete is False
    assert audit.deviation_lower_bound is True
    assert audit.deviation_pct == pytest.approx(50.0)
    assert audit.flagged is True


def test_audit_does_not_flag_a_small_surplus_when_the_period_has_gaps(tmp_path):
    start = datetime.date(2027, 1, 1)
    invoice = _invoice_row("A1", start, start + datetime.timedelta(days=9), 1.0)

    audit = _audit_one(tmp_path, invoice, _days(start, 5, 0.205))

    assert audit.complete is False
    assert audit.deviation_pct is None
    assert audit.deviation_lower_bound is False
    assert audit.flagged is False


def test_audit_falls_back_to_hourly_readings(tmp_path):
    day = datetime.date(2027, 1, 5)
    invoice = _invoice_row("A1", day, day + datetime.timedelta(days=1), 0.96)

    readings = _hourly(day) + _hourly(day + datetime.timedelta(days=1))
    audit = _audit_one(tmp_path, invoice, readings, "hour")

    assert audit.measured_m3 == pytest.approx(0.96)
    assert audit.days_measured == 2
    assert audit.complete is True
    assert audit.flagged is False


def test_audit_does_not_add_daily_and_hourly_readings_together(tmp_path):
    day = datetime.date(2027, 1, 5)
    invoice = _invoice_row("A1", day, day + datetime.timedelta(days=1), 1.0)
    conn = _open(tmp_path)
    upsert_invoices(conn, [invoice])
    upsert_readings(conn, CONTRACT, _days(day, 2, 0.5), "day")
    upsert_readings(
        conn,
        CONTRACT,
        _hourly(day) + _hourly(day + datetime.timedelta(days=1)),
        "hour",
    )

    audit = reports.audit_invoices(conn)[0]

    assert audit.measured_m3 == pytest.approx(1.0)


def test_audit_can_be_limited_to_one_contract(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_invoices(
        conn,
        [
            _invoice_row("A1", start, start, 0.5),
            _invoice_row("B1", start, start, 0.5, contract="888888888"),
        ],
    )

    audits = reports.audit_invoices(conn, contract_id="888888888")

    assert [audit.invoice_id for audit in audits] == ["B1"]


def test_audit_skips_invoices_without_a_period_or_billed_volume(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_invoices(
        conn,
        [
            {"id": "X1"},
            _invoice_row("A1", start, start, 0.5),
        ],
    )

    assert [audit.invoice_id for audit in reports.audit_invoices(conn)] == ["A1"]


def test_audit_as_dict_is_machine_readable(tmp_path):
    start = datetime.date(2027, 1, 1)
    invoice = _invoice_row("A1", start, start + datetime.timedelta(days=9), 2.0)

    payload = _audit_one(tmp_path, invoice, _days(start, 10, 0.22)).as_dict()

    assert payload["invoice"] == "A1"
    assert payload["contract"] == CONTRACT
    assert payload["period_start"] == "2027-01-01"
    assert payload["period_end"] == "2027-01-10"
    assert payload["billed_m3"] == 2.0
    assert payload["measured_m3"] == 2.2
    assert payload["deviation_pct"] == 10.0
    assert payload["estimated"] is False
    assert payload["complete"] is True
    assert payload["deviation_lower_bound"] is False
    assert payload["flagged"] is True


def _populate(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_invoices(
        conn,
        [
            _invoice_row(
                "A1", start, start + datetime.timedelta(days=9), 2.0, estimated=True
            )
        ],
    )
    upsert_readings(conn, CONTRACT, _days(start, 10, 0.22), "day")
    conn.close()


def _use_archive(monkeypatch, tmp_path):
    monkeypatch.setattr(cli.config, "db_path", lambda: tmp_path / "cyii.db")


def test_cli_audit_marks_a_lower_bound_with_the_ge_sign(monkeypatch, tmp_path, capsys):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_invoices(
        conn, [_invoice_row("A1", start, start + datetime.timedelta(days=9), 1.0)]
    )
    upsert_readings(conn, CONTRACT, _days(start, 5, 0.3), "day")
    conn.close()
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["audit"])

    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert "≥ +50,0 %" in lines[1]
    assert lines[2] == "1 factura, 1 con desviación > 5,0 %"


def test_cli_audit_prints_the_table(monkeypatch, tmp_path, capsys):
    _populate(tmp_path)
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["audit"])

    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert "m³ facturados" in lines[0]
    assert "01/01/2027 - 10/01/2027" in lines[1]
    assert "2,00" in lines[1]
    assert "2,20" in lines[1]
    assert "+10,0 %" in lines[1]
    assert lines[1].rstrip().endswith("sí")
    assert lines[2] == "1 factura, 1 con desviación > 5,0 %"


def test_cli_audit_json_output(monkeypatch, tmp_path, capsys):
    _populate(tmp_path)
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["audit", "--json"])

    payload = json.loads(capsys.readouterr().out)["data"]
    assert code == 0
    assert payload["tolerance_pct"] == 5.0
    assert len(payload["invoices"]) == 1
    assert payload["invoices"][0]["flagged"] is True


def test_cli_audit_without_an_archive_fails_with_a_hint(monkeypatch, tmp_path, capsys):
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["audit"])

    assert code == 1
    assert "cyii sync primero" in capsys.readouterr().err


def test_cli_audit_says_so_when_there_are_no_invoices(monkeypatch, tmp_path, capsys):
    _open(tmp_path).close()
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["audit"])

    assert code == 1
    assert "no hay facturas que auditar" in capsys.readouterr().err


def test_cli_audit_shows_a_dash_without_measurements(monkeypatch, tmp_path, capsys):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_invoices(
        conn, [_invoice_row("A1", start, start + datetime.timedelta(days=9), 2.0)]
    )
    conn.close()
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["audit"])

    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert "—" in lines[1]
    assert "0,00" not in lines[1]


def test_cli_audit_reports_the_incomplete_periods(monkeypatch, tmp_path, capsys):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_invoices(
        conn, [_invoice_row("A1", start, start + datetime.timedelta(days=9), 2.0)]
    )
    upsert_readings(conn, CONTRACT, _days(start, 5, 0.2), "day")
    conn.close()
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["audit"])

    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert "s/d" in lines[1]
    assert lines[2] == "1 factura, 0 con desviación > 5,0 %, 1 sin lecturas suficientes"


def test_audit_reads_the_synthetic_portal_fixtures(tmp_path):
    conn = _open(tmp_path)
    page = (FIXTURES / "facturas_page.html").read_text(encoding="utf-8")
    rows = []
    for invoice in parse_invoices(page):
        rows.append(
            {
                "id": invoice.id,
                "contract_id": invoice.contract_id,
                "period_start": invoice.period_start.isoformat(),
                "period_end": invoice.period_end.isoformat(),
                "issued_on": invoice.issued_on.isoformat(),
                "amount_eur": invoice.amount_eur,
                "m3": invoice.m3,
                "estimated_read": 1 if invoice.estimated_read else 0,
            }
        )
    upsert_invoices(conn, rows)

    readings = parse_csv((FIXTURES / "consumo_diario.csv").read_text(encoding="utf-8"))
    upsert_readings(conn, CONTRACT, readings, "day")

    audits = {
        audit.invoice_id: audit for audit in reports.audit_invoices(conn, CONTRACT)
    }

    january = audits["270000000001"]
    assert january.billed_m3 == 8.0
    assert january.measured_m3 == pytest.approx(
        sum(reading.m3 for reading in readings)
    )
    assert january.complete is False
    assert january.deviation_lower_bound is True
    assert january.deviation_pct == pytest.approx(
        (january.measured_m3 - 8.0) / 8.0 * 100.0
    )
    assert january.flagged is True
    assert audits["270000000002"].estimated is True
    assert audits["270000000003"].estimated is False


def _night(day, m3=0.01):
    return [
        HourlyReading(datetime.datetime.combine(day, datetime.time(hour)), m3)
        for hour in (2, 3, 4)
    ]


def _nights(start, count, m3=0.01):
    readings = []
    for offset in range(count):
        readings.extend(_night(start + datetime.timedelta(days=offset), m3))
    return readings


def test_consumption_sums_the_window_and_counts_the_gaps(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _days(start, 5, 0.1), "day")

    summary = reports.consumption_summary(
        conn, CONTRACT, days=7, today=start + datetime.timedelta(days=7 - 1)
    )

    assert summary.period_start == start
    assert summary.period_end == start + datetime.timedelta(days=6)
    assert summary.total_m3 == 0.5
    assert summary.days_with_data == 5
    assert summary.days_without_data == 2
    assert summary.complete is False
    assert summary.daily_avg_m3 == 0.1


def test_consumption_prefers_daily_and_falls_back_to_hourly(tmp_path):
    start = datetime.date(2027, 1, 1)
    second = start + datetime.timedelta(days=1)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _days(start, 1, 0.2), "day")
    upsert_readings(
        conn,
        CONTRACT,
        [HourlyReading(datetime.datetime.combine(start, datetime.time(hour)), 0.9) for hour in (2, 3)],
        "hour",
    )
    upsert_readings(
        conn,
        CONTRACT,
        [HourlyReading(datetime.datetime.combine(second, datetime.time(hour)), 0.05) for hour in range(4)],
        "hour",
    )

    summary = reports.consumption_summary(conn, CONTRACT, days=2, today=second)

    assert [(d.day, d.m3, d.granularity) for d in summary.days] == [
        (start, 0.2, "day"),
        (second, 0.2, "hour"),
    ]
    assert summary.total_m3 == 0.4
    assert summary.complete is True


def test_consumption_as_dict_shape(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _days(start, 2, 0.1), "day")

    payload = reports.consumption_summary(
        conn, CONTRACT, days=2, today=start + datetime.timedelta(days=1)
    ).as_dict(alias="casa")

    assert payload == {
        "contract": CONTRACT,
        "alias": "casa",
        "period_start": "2027-01-01",
        "period_end": "2027-01-02",
        "days_requested": 2,
        "days_with_data": 2,
        "days_without_data": 0,
        "complete": True,
        "total_m3": 0.2,
        "daily_avg_m3": 0.1,
    }


def _seed_one_contract(tmp_path, days_with_data=10, m3=0.05):
    start = datetime.date.today() - datetime.timedelta(days=days_with_data - 1)
    conn = _open(tmp_path)
    upsert_contract(conn, CONTRACT)
    set_alias(conn, CONTRACT, "casa")
    upsert_readings(conn, CONTRACT, _days(start, days_with_data, m3), "day")
    conn.close()


def test_cli_consumption_reports_the_total(tmp_path, monkeypatch, capsys):
    _seed_one_contract(tmp_path)
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["consumption", "--json"])

    payload = json.loads(capsys.readouterr().out)["data"]
    assert code == 0
    assert payload["total_m3"] == 0.5
    assert payload["alias"] == "casa"
    assert payload["days_with_data"] == 10
    assert payload["days_without_data"] == 20
    assert payload["complete"] is False


def test_cli_consumption_without_an_archive_is_no_data(tmp_path, monkeypatch, capsys):
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["consumption", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["error"]["type"] == contract.NO_DATA


def test_cli_consumption_needs_a_contract_when_several(tmp_path, monkeypatch, capsys):
    _seed_one_contract(tmp_path)
    conn = _open(tmp_path)
    upsert_contract(conn, "888888888")
    upsert_readings(conn, "888888888", _days(datetime.date.today(), 1, 0.1), "day")
    conn.close()
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["consumption", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 2
    assert payload["error"]["type"] == contract.USAGE


def test_cli_consumption_accepts_an_alias(tmp_path, monkeypatch, capsys):
    _seed_one_contract(tmp_path)
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["consumption", "--days", "10", "--contract", "casa", "--json"])

    payload = json.loads(capsys.readouterr().out)["data"]
    assert code == 0
    assert payload["days_without_data"] == 0
    assert payload["complete"] is True


def test_cli_consumption_breakdown_lists_the_days(tmp_path, monkeypatch, capsys):
    _seed_one_contract(tmp_path)
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["consumption", "--days", "3", "--breakdown", "--json"])

    payload = json.loads(capsys.readouterr().out)["data"]
    assert code == 0
    assert len(payload["days"]) == 3
    assert set(payload["days"][0]) == {"day", "m3", "granularity"}


def test_cli_consumption_human_output_hides_the_contract_number(tmp_path, monkeypatch, capsys):
    _seed_one_contract(tmp_path)
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["consumption"])

    out = capsys.readouterr().out
    assert code == 0
    assert "m³" in out
    assert CONTRACT not in out


def test_cli_consumption_rejects_an_absurd_window(tmp_path, monkeypatch, capsys):
    _seed_one_contract(tmp_path)
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["consumption", "--days", "999999999999", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 2
    assert payload["error"]["type"] == contract.USAGE


def test_leaks_flag_seven_consecutive_nights(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _nights(start, 7), "hour")

    leaks = reports.detect_leaks(
        conn, days=14, today=start + datetime.timedelta(days=6)
    )

    assert len(leaks) == 1
    leak = leaks[0]
    assert leak.contract_id == CONTRACT
    assert leak.days_flagged == 7
    assert leak.night_avg_m3 == pytest.approx(0.01)
    assert leak.first_day == start
    assert leak.last_day == start + datetime.timedelta(days=6)


def test_leaks_need_seven_consecutive_nights(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _nights(start, 6), "hour")

    leaks = reports.detect_leaks(
        conn, days=14, today=start + datetime.timedelta(days=6)
    )

    assert len(leaks) == 1
    assert leaks[0].insufficient is True
    assert leaks[0].nights_with_data == 6
    assert leaks[0].nights_consecutive == 6


def test_leaks_use_the_lowest_night_hour(tmp_path):
    start = datetime.date(2027, 1, 1)
    readings = []
    for offset in range(7):
        day = start + datetime.timedelta(days=offset)
        readings.extend(
            [
                HourlyReading(datetime.datetime.combine(day, datetime.time(1)), 0.5),
                HourlyReading(datetime.datetime.combine(day, datetime.time(2)), 0.001),
                HourlyReading(datetime.datetime.combine(day, datetime.time(3)), 0.5),
                HourlyReading(datetime.datetime.combine(day, datetime.time(4)), 0.5),
                HourlyReading(datetime.datetime.combine(day, datetime.time(5)), 0.5),
            ]
        )
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, readings, "hour")

    leaks = reports.detect_leaks(
        conn, days=14, today=start + datetime.timedelta(days=6)
    )

    assert leaks == []


def test_leaks_do_not_flag_the_threshold_itself(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_readings(
        conn, CONTRACT, _nights(start, 7, reports.LEAK_THRESHOLD_M3), "hour"
    )

    assert (
        reports.detect_leaks(conn, days=14, today=start + datetime.timedelta(days=6))
        == []
    )


def test_leaks_break_the_streak_on_a_day_without_night_readings(tmp_path):
    start = datetime.date(2027, 1, 1)
    readings = _nights(start, 4) + _nights(start + datetime.timedelta(days=5), 4)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, readings, "hour")

    leaks = reports.detect_leaks(
        conn, days=14, today=start + datetime.timedelta(days=8)
    )

    assert leaks[0].insufficient is True
    assert leaks[0].nights_with_data == 8
    assert leaks[0].nights_consecutive == 4


def test_leaks_report_the_longest_run(tmp_path):
    start = datetime.date(2027, 1, 1)
    readings = _nights(start, 7) + _nights(start + datetime.timedelta(days=8), 10)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, readings, "hour")

    leaks = reports.detect_leaks(
        conn, days=14, today=start + datetime.timedelta(days=17)
    )

    assert leaks[0].days_flagged == 10
    assert leaks[0].first_day == start + datetime.timedelta(days=8)
    assert leaks[0].last_day == start + datetime.timedelta(days=17)


def test_leaks_ignore_daily_readings(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _days(start, 7, 0.5), "day")

    leaks = reports.detect_leaks(
        conn, days=14, today=start + datetime.timedelta(days=6)
    )

    assert leaks[0].insufficient is True
    assert leaks[0].nights_with_data == 0


def test_leaks_only_look_inside_the_window(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _nights(start, 7), "hour")

    leaks = reports.detect_leaks(
        conn, days=14, today=start + datetime.timedelta(days=30)
    )

    assert leaks[0].insufficient is True
    assert leaks[0].nights_with_data == 0


def test_leaks_cover_every_contract(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_readings(conn, "888888888", _nights(start, 7), "hour")
    upsert_readings(conn, CONTRACT, _nights(start, 7), "hour")

    leaks = reports.detect_leaks(
        conn, days=14, today=start + datetime.timedelta(days=6)
    )

    assert [leak.contract_id for leak in leaks] == ["888888888", CONTRACT]


def test_leaks_reject_a_window_shorter_than_the_streak(tmp_path):
    conn = _open(tmp_path)

    with pytest.raises(ValueError):
        reports.detect_leaks(conn, days=6)


def test_leak_as_dict_is_machine_readable(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _nights(start, 7, 0.012), "hour")

    payload = reports.detect_leaks(
        conn, days=14, today=start + datetime.timedelta(days=6)
    )[0].as_dict()

    assert payload == {
        "contract": CONTRACT,
        "alias": None,
        "days_flagged": 7,
        "night_avg_m3": 0.012,
        "first_day": "2027-01-01",
        "last_day": "2027-01-07",
        "insufficient": False,
    }


def test_leak_as_dict_for_insufficient_data(tmp_path):
    start = datetime.date(2027, 1, 1)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _days(start, 3, 0.1), "day")

    payload = reports.detect_leaks(
        conn, days=14, today=start + datetime.timedelta(days=2)
    )[0].as_dict()

    assert payload == {
        "contract": CONTRACT,
        "alias": None,
        "insufficient": True,
        "nights_with_data": 0,
        "nights_consecutive": 0,
    }


def _populate_leaks(tmp_path):
    end = datetime.date.today()
    start = end - datetime.timedelta(days=13)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _nights(start, 7), "hour")
    conn.close()


def test_cli_leaks_prints_json(monkeypatch, tmp_path, capsys):
    _populate_leaks(tmp_path)
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["leaks"])

    payload = json.loads(capsys.readouterr().out)["data"]
    assert code == 0
    assert len(payload) == 1
    assert payload[0]["contract"] == CONTRACT
    assert payload[0]["days_flagged"] == 7


def test_cli_leaks_prints_an_empty_list_when_clean(monkeypatch, tmp_path, capsys):
    start = datetime.date.today() - datetime.timedelta(days=6)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _nights(start, 7, 0.0), "hour")
    conn.close()
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["leaks"])

    assert code == 0
    assert json.loads(capsys.readouterr().out)["data"] == []


def test_cli_leaks_with_an_empty_archive_is_not_clean(monkeypatch, tmp_path, capsys):
    _open(tmp_path).close()
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["leaks", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["error"]["type"] == "no_data"


def test_cli_leaks_says_when_there_is_not_enough_data(monkeypatch, tmp_path, capsys):
    start = datetime.date.today() - datetime.timedelta(days=2)
    conn = _open(tmp_path)
    upsert_readings(conn, CONTRACT, _days(start, 3, 0.1), "day")
    conn.close()
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["leaks"])

    payload = json.loads(capsys.readouterr().out)["data"]
    assert code == 0
    assert payload == [
        {
            "contract": CONTRACT,
            "alias": None,
            "insufficient": True,
            "nights_with_data": 0,
            "nights_consecutive": 0,
        }
    ]


def test_cli_leaks_rejects_short_windows(monkeypatch, tmp_path, capsys):
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["leaks", "--days", "6"])

    assert code == 2
    assert "7" in capsys.readouterr().err


def test_cli_leaks_without_an_archive_fails_with_a_hint(monkeypatch, tmp_path, capsys):
    _use_archive(monkeypatch, tmp_path)

    code = cli.main(["leaks"])

    assert code == 1
    assert "cyii sync primero" in capsys.readouterr().err
