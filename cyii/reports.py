"""Reports: invoice audit against metered consumption, and leak detection."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import List, Optional

#: An invoice whose measured consumption strays further than this is flagged.
DEVIATION_TOLERANCE_PCT = 5.0

#: Daily readings are preferred; hourly ones are the fallback. Summing both
#: would count the same water twice.
GRANULARITY_PREFERENCE = ("day", "hour")

#: Night window used for leak detection: 02:00, 03:00 and 04:00.
NIGHT_START_HOUR = "02"
NIGHT_END_HOUR = "04"

#: A night minimum above this (m3 in one hour) is water running with nobody using it.
LEAK_THRESHOLD_M3 = 0.005

#: How many consecutive suspicious nights make a leak.
LEAK_CONSECUTIVE_DAYS = 7

DEFAULT_LEAK_DAYS = 14

#: Guard against a --days value large enough to overflow a timedelta. Ten
#: years is far beyond the hourly retention the portal keeps, but it leaves
#: room for an archive that grows over time.
MAX_LEAK_DAYS = 3650

_INVOICE_QUERY = (
    "SELECT id, contract_id, period_start, period_end, m3, estimated_read"
    " FROM invoices"
)


@dataclass(frozen=True)
class InvoiceAudit:
    """One stored invoice compared with the consumption archived for it."""

    invoice_id: str
    contract_id: str
    period_start: datetime.date
    period_end: datetime.date
    billed_m3: float
    measured_m3: float
    deviation_pct: Optional[float]
    estimated: bool
    days_measured: int
    days_expected: int
    deviation_lower_bound: bool = False

    @property
    def complete(self) -> bool:
        """Whether the archive has a reading for every day of the period."""
        return self.days_measured >= self.days_expected

    @property
    def flagged(self) -> bool:
        """A deviation that survives rounding and breaks the tolerance."""
        return (
            self.deviation_pct is not None
            and abs(round(self.deviation_pct, 1)) > DEVIATION_TOLERANCE_PCT
        )

    def as_dict(self) -> dict:
        return {
            "invoice": self.invoice_id,
            "contract": self.contract_id,
            "period_start": self.period_start.isoformat(),
            "period_end": self.period_end.isoformat(),
            "billed_m3": round(self.billed_m3, 3),
            "measured_m3": round(self.measured_m3, 3),
            "deviation_pct": _round(self.deviation_pct),
            "deviation_lower_bound": self.deviation_lower_bound,
            "estimated": self.estimated,
            "days_measured": self.days_measured,
            "days_expected": self.days_expected,
            "complete": self.complete,
            "flagged": self.flagged,
        }


def _round(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(value, 1)


def _measured_m3(conn, contract_id, start, end):
    """Days covered and m3 summed for a period, one granularity only."""
    for granularity in GRANULARITY_PREFERENCE:
        row = conn.execute(
            "SELECT COUNT(DISTINCT substr(ts, 1, 10)), COALESCE(SUM(m3), 0.0)"
            " FROM readings"
            " WHERE contract_id = ? AND granularity = ?"
            " AND substr(ts, 1, 10) BETWEEN ? AND ?",
            (contract_id, granularity, start.isoformat(), end.isoformat()),
        ).fetchone()
        if row[0]:
            return int(row[0]), float(row[1])
    return 0, 0.0


def audit_invoices(conn, contract_id: Optional[str] = None) -> List[InvoiceAudit]:
    """Compare every stored invoice with the consumption archived in its period.

    Invoices without a period or a billed volume cannot be audited and are
    skipped.

    A complete period is compared both ways. With days missing the sum can
    only grow, so the one direction that stays provable is over-billing: the
    reading already measured exceeds what was billed, and the missing days
    could only add to it. That deviation is reported as a lower bound; an
    apparent under-billing with gaps is never flagged, because the missing
    days may well explain it.
    """
    query = _INVOICE_QUERY
    params = []
    if contract_id is not None:
        query += " WHERE contract_id = ?"
        params.append(contract_id)
    query += " ORDER BY period_start DESC, id DESC"

    audits = []
    for row in conn.execute(query, params):
        if not row["period_start"] or not row["period_end"] or row["m3"] is None:
            continue
        start = datetime.date.fromisoformat(row["period_start"])
        end = datetime.date.fromisoformat(row["period_end"])
        if end < start:
            continue

        billed = float(row["m3"])
        days_expected = (end - start).days + 1
        days_measured, measured = _measured_m3(
            conn, row["contract_id"], start, end
        )
        complete = days_measured >= days_expected
        deviation = None
        lower_bound = False
        if billed > 0:
            raw = (measured - billed) / billed * 100.0
            if complete:
                deviation = raw
            elif round(raw, 1) > DEVIATION_TOLERANCE_PCT:
                deviation = raw
                lower_bound = True

        audits.append(
            InvoiceAudit(
                invoice_id=str(row["id"]),
                contract_id=str(row["contract_id"]),
                period_start=start,
                period_end=end,
                billed_m3=billed,
                measured_m3=measured,
                deviation_pct=deviation,
                estimated=bool(row["estimated_read"]),
                days_measured=days_measured,
                days_expected=days_expected,
                deviation_lower_bound=lower_bound,
            )
        )
    return audits


@dataclass(frozen=True)
class LeakReport:
    """What the night readings say about one contract.

    insufficient means the archive has no full week of consecutive nights, so
    the honest answer is "unknown", not "clean".
    """

    contract_id: str
    days_flagged: int = 0
    night_avg_m3: Optional[float] = None
    first_day: Optional[datetime.date] = None
    last_day: Optional[datetime.date] = None
    #: Nights in the window that have night readings, consecutive or not.
    nights_with_data: int = 0
    #: Longest run of consecutive nights with data; 7 are needed to judge.
    nights_consecutive: int = 0
    insufficient: bool = False

    def as_dict(self, alias: Optional[str] = None) -> dict:
        if self.insufficient:
            return {
                "contract": self.contract_id,
                "alias": alias,
                "insufficient": True,
                "nights_with_data": self.nights_with_data,
                "nights_consecutive": self.nights_consecutive,
            }
        return {
            "contract": self.contract_id,
            "alias": alias,
            "days_flagged": self.days_flagged,
            "night_avg_m3": round(self.night_avg_m3, 3),
            "first_day": self.first_day.isoformat(),
            "last_day": self.last_day.isoformat(),
            "insufficient": False,
        }


def _night_minimums(conn, contract_id, start, end):
    """Lowest hourly m3 in the night window, per day that has night data."""
    rows = conn.execute(
        "SELECT substr(ts, 1, 10), MIN(m3) FROM readings"
        " WHERE contract_id = ? AND granularity = 'hour'"
        " AND substr(ts, 1, 10) BETWEEN ? AND ?"
        " AND substr(ts, 12, 2) BETWEEN ? AND ?"
        " GROUP BY substr(ts, 1, 10) ORDER BY 1",
        (
            contract_id,
            start.isoformat(),
            end.isoformat(),
            NIGHT_START_HOUR,
            NIGHT_END_HOUR,
        ),
    ).fetchall()
    return [(datetime.date.fromisoformat(row[0]), float(row[1])) for row in rows]


def _longest_run(minimums):
    """Longest streak of consecutive days whose night minimum is suspicious."""
    best = []
    current = []
    previous = None
    for day, minimum in minimums:
        if minimum <= LEAK_THRESHOLD_M3:
            current = []
            previous = None
            continue
        if previous is not None and day == previous + datetime.timedelta(days=1):
            current.append((day, minimum))
        else:
            current = [(day, minimum)]
        previous = day
        if len(current) >= len(best):
            best = list(current)
    return best


def _longest_data_run(minimums) -> int:
    """Longest streak of consecutive days that have night readings at all."""
    best = 0
    current = 0
    previous = None
    for day, _ in minimums:
        if previous is not None and day == previous + datetime.timedelta(days=1):
            current += 1
        else:
            current = 1
        previous = day
        best = max(best, current)
    return best


def archived_contracts(conn) -> List[str]:
    """Every contract id the archive knows about, from contracts or readings."""
    return [
        row[0]
        for row in conn.execute(
            "SELECT id FROM contracts"
            " UNION SELECT DISTINCT contract_id FROM readings"
            " ORDER BY 1"
        )
    ]


def detect_leaks(
    conn,
    days: int = DEFAULT_LEAK_DAYS,
    today: Optional[datetime.date] = None,
    contract_id: Optional[str] = None,
) -> List[LeakReport]:
    """Flag night consumption that never drops, and say when data falls short.

    A leak shows up as a floor: even at 03:00 the meter keeps moving. The
    day's value is the lowest of the 02:00-04:00 readings, so one busy night
    hour cannot hide it. A day without night readings is not evidence and
    breaks the streak.

    Only contracts with a full week of consecutive nights are judged; the rest
    come back as insufficient entries, because an empty list must mean
    "checked and clean", never "no idea".
    """
    if days < LEAK_CONSECUTIVE_DAYS:
        raise ValueError(
            "leak detection needs at least %d days of hourly readings"
            % LEAK_CONSECUTIVE_DAYS
        )
    end = today or datetime.date.today()
    start = end - datetime.timedelta(days=days - 1)

    candidates = archived_contracts(conn)
    if contract_id is not None:
        candidates = [item for item in candidates if str(item) == str(contract_id)]

    reports = []
    for candidate in candidates:
        minimums = _night_minimums(conn, candidate, start, end)
        run = _longest_run(minimums)
        if len(run) >= LEAK_CONSECUTIVE_DAYS:
            reports.append(
                LeakReport(
                    contract_id=str(candidate),
                    days_flagged=len(run),
                    night_avg_m3=sum(value for _, value in run) / len(run),
                    first_day=run[0][0],
                    last_day=run[-1][0],
                    nights_with_data=len(minimums),
                )
            )
            continue
        nights = _longest_data_run(minimums)
        if nights < LEAK_CONSECUTIVE_DAYS:
            reports.append(
                LeakReport(
                    contract_id=str(candidate),
                    nights_with_data=len(minimums),
                    nights_consecutive=nights,
                    insufficient=True,
                )
            )
    return reports
