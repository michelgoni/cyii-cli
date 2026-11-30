"""Download and parse consumption CSV exports (daily and hourly)."""

from __future__ import annotations

import csv
import datetime
import io
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Tuple

from . import portal

DAILY_FREQUENCY = "DIARIA"
HOURLY_FREQUENCY = "HORARIA"
HOURLY_LABEL = "Horaria"
DAILY_LABEL = "Diaria"
DATE_FORMAT = "%d/%m/%Y"
HOUR_FORMAT = "%d/%m/%Y %H"

LITERS_PER_M3 = 1000.0

# The portal's own limits, both verified against the live site.
MAX_WINDOW_DAYS = 30
MAX_RANGE_DAYS = 183

_REQUIRED_COLUMNS = ("Contrato", "Fecha/Hora", "Consumo (litros)", "Frecuencia")


@dataclass(frozen=True)
class Reading:
    """One daily consumption value."""

    date: datetime.date
    m3: float


@dataclass(frozen=True)
class HourlyReading:
    """One hourly consumption value."""

    ts: datetime.datetime
    m3: float


class ParseError(RuntimeError):
    """Raised when a consumption CSV export cannot be parsed."""


class RangeError(ValueError):
    """Raised when the requested date range is not acceptable."""


class FetchError(RuntimeError):
    """A transport-level failure that already knows its exit code."""

    def __init__(self, message: str, exit_code: int = 1) -> None:
        super().__init__(message)
        self.exit_code = exit_code


def _normalize(cell: str) -> str:
    return " ".join(cell.split()).lower()


def parse_number(raw: str) -> float:
    """Parse a decimal number accepting dot and comma decimal separators.

    Accepts "559.47", "559,47", "1.234,56" and "1,234.56"; spaces and
    non-breaking spaces inside the number are ignored.
    """
    number = raw.replace("\u00a0", " ").replace(" ", "").strip()
    if not number:
        raise ValueError("empty number")
    has_comma = "," in number
    has_dot = "." in number
    if has_comma and has_dot:
        # Whichever separator appears last is the decimal separator.
        if number.rfind(",") > number.rfind("."):
            number = number.replace(".", "").replace(",", ".")
        else:
            number = number.replace(",", "")
    elif has_comma:
        number = number.replace(",", ".")
    try:
        return float(number)
    except ValueError:
        raise ValueError("not a number: %r" % raw)


def _has_hour(value: str) -> bool:
    return ":" in value or len(value.split()) > 1


def _parse_liters(raw: str, line: int) -> float:
    try:
        liters = parse_number(raw)
    except ValueError:
        raise ParseError(
            "line %d: cannot parse consumption value %r as a number" % (line, raw)
        ) from None
    return round(liters / LITERS_PER_M3, 6)


def _parse_date(raw: str, line: int) -> datetime.date:
    try:
        return datetime.datetime.strptime(raw, DATE_FORMAT).date()
    except ValueError:
        raise ParseError(
            "line %d: cannot parse date %r as dd/mm/yyyy" % (line, raw)
        ) from None


def _parse_hour(raw: str, line: int) -> datetime.datetime:
    try:
        return datetime.datetime.strptime(raw, HOUR_FORMAT)
    except ValueError:
        raise ParseError(
            "line %d: cannot parse date/hour %r as dd/mm/yyyy HH" % (line, raw)
        ) from None


def _records(text: str) -> Iterator[Tuple[int, List[str], Dict[str, int]]]:
    """Yield (line number, cells, column index) for every data row."""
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
            raise ParseError("required column %r missing from the CSV header" % column)
    index = {name: header.index(_normalize(name)) for name in _REQUIRED_COLUMNS}

    for row in reader:
        if not row or all(not cell.strip() for cell in row):
            continue
        if len(row) < len(header):
            raise ParseError(
                "line %d: row has %d cells but the header has %d"
                % (reader.line_num, len(row), len(header))
            )
        yield reader.line_num, [cell.strip() for cell in row], index


def parse_csv(text: str) -> List[Reading]:
    """Parse a daily consumption CSV export into readings.

    The portal delivers liters with a dot decimal; they are converted to m3
    here (m3 = round(liters / 1000.0, 6)) because that is what the schema
    stores.
    """
    readings: List[Reading] = []
    for line, cells, index in _records(text):
        frequency = cells[index["Frecuencia"]]
        if frequency.upper() != DAILY_FREQUENCY:
            raise ParseError(
                "line %d: Frecuencia is %r, not DIARIA: this looks like an"
                " hourly export, use the hourly parser instead" % (line, frequency)
            )
        raw_date = cells[index["Fecha/Hora"]]
        if _has_hour(raw_date):
            raise ParseError(
                "line %d: Fecha/Hora %r contains an hour: this looks like an"
                " hourly export, not a daily one" % (line, raw_date)
            )
        readings.append(
            Reading(
                date=_parse_date(raw_date, line),
                m3=_parse_liters(cells[index["Consumo (litros)"]], line),
            )
        )
    return readings


def parse_hourly_csv(text: str) -> List[HourlyReading]:
    """Parse an hourly consumption CSV export into readings.

    The hour is the portal's own label, and it is the hour of the meter
    reading, not of the tap: bucket ``22`` holds the water used from 21:00 to
    22:00. Verified against a real arrival at 21:05 that lands in bucket
    ``22``. The label is stored verbatim, so subtract one hour to read it as
    wall clock.
    """
    readings: List[HourlyReading] = []
    for line, cells, index in _records(text):
        frequency = cells[index["Frecuencia"]]
        if frequency.upper() != HOURLY_FREQUENCY:
            raise ParseError(
                "line %d: Frecuencia is %r, not HORARIA: this looks like a"
                " daily export, not an hourly one" % (line, frequency)
            )
        raw_ts = cells[index["Fecha/Hora"]]
        if not _has_hour(raw_ts):
            raise ParseError(
                "line %d: Fecha/Hora %r has no hour: this looks like a daily"
                " export, not an hourly one" % (line, raw_ts)
            )
        readings.append(
            HourlyReading(
                ts=_parse_hour(raw_ts, line),
                m3=_parse_liters(cells[index["Consumo (litros)"]], line),
            )
        )
    return readings


def window_bounds(
    start: datetime.date, end: datetime.date, days: int = MAX_WINDOW_DAYS
) -> List[Tuple[datetime.date, datetime.date]]:
    """Split an inclusive range into contiguous windows of at most "days"."""
    if end < start:
        raise RangeError("the end date is before the start date")
    if days < 1:
        raise RangeError("a window needs at least one day")

    windows: List[Tuple[datetime.date, datetime.date]] = []
    cursor = start
    while cursor <= end:
        window_end = min(cursor + datetime.timedelta(days=days - 1), end)
        windows.append((cursor, window_end))
        cursor = window_end + datetime.timedelta(days=1)
    return windows


def build_period_fields(
    form: "portal.SearchForm",
    start: datetime.date,
    end: datetime.date,
    periodicity: str,
    contract_id: Optional[str] = None,
) -> Dict[str, str]:
    """Form fields that make the portal serve the window asked for."""
    prefix = "_" + form.portlet_id
    fields = dict(form.fields)
    fields[prefix + "_fechaDesde"] = start.isoformat()
    fields[prefix + "_fechaHasta"] = end.isoformat()
    fields[prefix + "_periodicidad"] = periodicity
    if contract_id:
        fields[prefix + "_contratosFiltro"] = contract_id
    return fields


def build_hourly_fields(
    form: "portal.SearchForm",
    start: datetime.date,
    end: datetime.date,
    contract_id: Optional[str] = None,
) -> Dict[str, str]:
    """Form fields for an hourly window."""
    return build_period_fields(form, start, end, HOURLY_LABEL, contract_id)


def raise_for_failure(response, what: str) -> None:
    if response.status in (401, 419):
        raise FetchError(
            "the portal rejected the session while reading the %s (HTTP %d):"
            " capture a new cookie" % (what, response.status),
            3,
        )
    if response.status == 200:
        if portal.is_login_page(response.url, response.text):
            raise FetchError(
                "the portal answered with its login page instead of the %s: the"
                " session expired, capture a new cookie" % what,
                3,
            )
        return
    if 300 <= response.status < 400:
        raise FetchError(
            "the session expired while reading the %s; capture a new cookie" % what, 3
        )
    if response.status in (403, 429):
        raise FetchError(
            "the portal blocked or rate-limited the %s (HTTP %d); wait 30 s"
            % (what, response.status),
            5,
        )
    raise FetchError("%s: the portal answered HTTP %d" % (what, response.status), 1)


def _csv_for_range(
    start: datetime.date,
    end: datetime.date,
    transport,
    contract_id: Optional[str],
    periodicity: str,
) -> List[str]:
    """Download one CSV per portal window, asking for the periodicity."""
    if end < start:
        raise RangeError("the end date is before the start date")
    requested = (end - start).days + 1
    if requested > MAX_RANGE_DAYS:
        raise RangeError(
            "the portal only keeps about %d days of consumption; %d days were"
            " requested, split the range" % (MAX_RANGE_DAYS, requested)
        )

    page = transport.get(portal.CONSUMPTION_URL)
    raise_for_failure(page, "consumption page")

    form = portal.consumption_search_form(page.text)
    csv_url = portal.find_export_csv_url(page.text)

    downloads: List[str] = []
    for window_start, window_end in window_bounds(start, end):
        selection = transport.post(
            form.action,
            build_period_fields(
                form, window_start, window_end, periodicity, contract_id
            ),
        )
        raise_for_failure(selection, "consumption search")

        download = transport.get(csv_url)
        raise_for_failure(download, "consumption CSV")
        if "text/csv" not in download.header("content-type"):
            raise portal.FormatError("the consumption download is not a CSV file")
        downloads.append(download.text)
    return downloads


def fetch_hourly(
    start: datetime.date,
    end: datetime.date,
    transport,
    contract_id: Optional[str] = None,
) -> List[HourlyReading]:
    """Download hourly consumption for an inclusive range, window by window.

    The portal serves hourly data as a CSV resource whose date filter must be
    set first with a form POST, so every window costs one POST plus one GET.
    Readings are deduplicated by timestamp and returned in time order.
    """
    merged: Dict[datetime.datetime, HourlyReading] = {}
    for text in _csv_for_range(start, end, transport, contract_id, HOURLY_LABEL):
        for reading in parse_hourly_csv(text):
            merged.setdefault(reading.ts, reading)
    return sorted(merged.values(), key=lambda reading: reading.ts)


def fetch_daily(
    start: datetime.date,
    end: datetime.date,
    transport,
    contract_id: Optional[str] = None,
) -> List[Reading]:
    """Download daily consumption for an inclusive range, window by window.

    Same protocol as :func:`fetch_hourly` with ``Diaria`` periodicity; results
    are deduplicated by day and returned in date order.
    """
    merged: Dict[datetime.date, Reading] = {}
    for text in _csv_for_range(start, end, transport, contract_id, DAILY_LABEL):
        for reading in parse_csv(text):
            merged.setdefault(reading.date, reading)
    return sorted(merged.values(), key=lambda reading: reading.date)
