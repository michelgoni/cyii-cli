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

    The deviation is only reported when the archive covers the whole period:
    half a period of readings would look like a billing error. Invoices
    without a period or a billed volume cannot be audited and are skipped.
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
        if complete and billed > 0:
            deviation = (measured - billed) / billed * 100.0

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
            )
        )
    return audits
