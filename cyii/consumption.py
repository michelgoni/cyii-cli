"""Download and parse consumption CSV exports (daily and hourly)."""

from __future__ import annotations

import csv
import datetime
import io
from dataclasses import dataclass
from typing import List


@dataclass(frozen=True)
class Reading:
    date: datetime.date
    m3: float


class ParseError(RuntimeError):
    """Raised when a consumption CSV export cannot be parsed."""


_REQUIRED_COLUMNS = ("Contrato", "Fecha/Hora", "Consumo (litros)", "Frecuencia")


def _normalize(cell: str) -> str:
    return " ".join(cell.split()).lower()


def _parse_number(raw: str) -> float:
    """Parse a decimal number accepting dot and comma decimal separators.

    Accepts "559.47", "559,47", "1.234,56" and "1,234.56"; spaces and
    non-breaking spaces inside the number are ignored.
    """
    s = raw.replace("\u00a0", " ").replace(" ", "").strip()
    if not s:
        raise ValueError("empty number")
    has_comma = "," in s
    has_dot = "." in s
    if has_comma and has_dot:
        # Whichever separator appears last is the decimal separator.
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif has_comma:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        raise ValueError("not a number: %r" % raw)


def _has_hour(value: str) -> bool:
    return ":" in value or len(value.split()) > 1


def parse_csv(text: str) -> List[Reading]:
    """Parse a daily consumption CSV export into readings.

    The portal delivers liters with a dot decimal; they are converted to m3
    here (m3 = round(liters / 1000.0, 6)) because that is what the schema
    stores.
    """
    if text.startswith("\ufeff"):
        text = text[1:]

    reader = csv.reader(io.StringIO(text, newline=""))

    header = None
    for row in reader:
        if not row or all(not cell.strip() for cell in row):
            continue
        normalized = [_normalize(cell) for cell in row]
        has_consumo = any(cell.startswith("consumo") for cell in normalized)
        is_header = "contrato" in normalized and (
            has_consumo or "fecha/hora" in normalized
        )
        if is_header:
            header = normalized
            break
    if header is None:
        raise ParseError(
            "no header row found: expected a row with columns 'Contrato' and"
            " 'Consumo (litros)'; is this a consumption CSV export?"
        )

    for column in _REQUIRED_COLUMNS:
        if _normalize(column) not in header:
            raise ParseError(
                "required column %r missing from the CSV header" % column
            )
    index = {name: header.index(_normalize(name)) for name in _REQUIRED_COLUMNS}

    readings = []
    for row in reader:
        if not row or all(not cell.strip() for cell in row):
            continue
        if len(row) < len(header):
            raise ParseError(
                "line %d: row has %d cells but the header has %d"
                % (reader.line_num, len(row), len(header))
            )
        cells = [cell.strip() for cell in row]

        raw_frequency = cells[index["Frecuencia"]]
        if raw_frequency.upper() != "DIARIA":
            raise ParseError(
                "line %d: Frecuencia is %r, not DIARIA: this looks like an"
                " hourly export, use the hourly parser instead"
                % (reader.line_num, raw_frequency)
            )

        raw_date = cells[index["Fecha/Hora"]]
        if _has_hour(raw_date):
            raise ParseError(
                "line %d: Fecha/Hora %r contains an hour: this looks like an"
                " hourly export, not a daily one" % (reader.line_num, raw_date)
            )
        try:
            date = datetime.datetime.strptime(raw_date, "%d/%m/%Y").date()
        except ValueError:
            raise ParseError(
                "line %d: cannot parse date %r as dd/mm/yyyy"
                % (reader.line_num, raw_date)
            )

        raw_liters = cells[index["Consumo (litros)"]]
        try:
            liters = _parse_number(raw_liters)
        except ValueError:
            raise ParseError(
                "line %d: cannot parse consumption value %r as a number"
                % (reader.line_num, raw_liters)
            )

        readings.append(Reading(date=date, m3=round(liters / 1000.0, 6)))

    return readings
