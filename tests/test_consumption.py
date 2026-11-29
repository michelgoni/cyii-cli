"""Tests for consumption."""

from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from cyii.consumption import ParseError, Reading, parse_csv

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "consumo_diario.csv"

HEADER = [
    "Contrato",
    "Direcci\u00f3n",
    "Contador",
    "Frecuencia",
    "Periodo",
    "Fecha/Hora",
    "Consumo (litros)",
]


def _csv_row(*cells: str) -> str:
    return ",".join('"%s"' % cell for cell in cells)


def _csv(header: list, rows: list) -> str:
    lines = [_csv_row(*header)] + [_csv_row(*row) for row in rows]
    return "\n".join(lines) + "\n"


def test_fixture_parses_30_readings_first_and_last_day():
    readings = parse_csv(FIXTURE.read_text(encoding="utf-8"))

    assert len(readings) == 30
    assert all(isinstance(r, Reading) for r in readings)
    assert readings[0].date == datetime.date(2027, 1, 1)
    assert readings[-1].date == datetime.date(2027, 1, 30)


def test_fixture_total_is_9_30625_m3():
    readings = parse_csv(FIXTURE.read_text(encoding="utf-8"))

    assert sum(r.m3 for r in readings) == pytest.approx(9.30625)


def test_bom_and_junk_lines_before_header():
    text = (
        "\ufeffjunk line one\n"
        "another junk line\n"
        + _csv(HEADER, [["999999999", "X", "Y", "DIARIA", "P", "01/01/2027", "559.47"]])
    )

    readings = parse_csv(text)

    assert len(readings) == 1
    assert readings[0].m3 == pytest.approx(0.55947)


def test_comma_and_mixed_decimals():
    rows = [
        ["999999999", "X", "Y", "DIARIA", "P", "01/01/2027", "559,47"],
        ["999999999", "X", "Y", "DIARIA", "P", "02/01/2027", "1.234,56"],
        ["999999999", "X", "Y", "DIARIA", "P", "03/01/2027", "1,234.56"],
        ["999999999", "X", "Y", "DIARIA", "P", "04/01/2027", "1 234,56"],
    ]

    readings = parse_csv(_csv(HEADER, rows))

    assert [r.m3 for r in readings] == pytest.approx(
        [0.55947, 1.23456, 1.23456, 1.23456]
    )


def test_hourly_row_raises_parse_error_mentioning_hourly():
    rows = [
        ["999999999", "X", "Y", "DIARIA", "P", "05/01/2027 00", "10.5"],
    ]

    with pytest.raises(ParseError, match="hourly"):
        parse_csv(_csv(HEADER, rows))


def test_hourly_frequency_raises_parse_error():
    rows = [
        ["999999999", "X", "Y", "HORARIA", "P", "05/01/2027 00", "10.5"],
    ]

    with pytest.raises(ParseError, match="hourly"):
        parse_csv(_csv(HEADER, rows))


def test_missing_consumption_column_names_the_column():
    header = [c for c in HEADER if c != "Consumo (litros)"]

    with pytest.raises(ParseError, match=r"Consumo \(litros\)"):
        parse_csv(_csv(header, []))


def test_unparsable_date_names_the_line_number():
    rows = [
        ["999999999", "X", "Y", "DIARIA", "P", "01/01/2027", "100.0"],
        ["999999999", "X", "Y", "DIARIA", "P", "not-a-date", "100.0"],
    ]

    with pytest.raises(ParseError, match="line 3"):
        parse_csv(_csv(HEADER, rows))


def test_row_with_fewer_cells_than_header_raises():
    rows = [
        ["999999999", "X", "Y", "DIARIA", "P", "01/01/2027"],
    ]

    with pytest.raises(ParseError, match="cells"):
        parse_csv(_csv(HEADER, rows))


def test_no_header_raises():
    with pytest.raises(ParseError):
        parse_csv("totally unrelated content\n")


def test_error_message_does_not_echo_contract_or_address():
    rows = [
        ["999999999", "CALLE FICTICIA 001", "Y", "DIARIA", "P", "bad", "100.0"],
    ]

    with pytest.raises(ParseError) as excinfo:
        parse_csv(_csv(HEADER, rows))

    assert "999999999" not in str(excinfo.value)
    assert "CALLE FICTICIA" not in str(excinfo.value)
