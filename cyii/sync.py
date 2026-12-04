"""Bring the local archive up to date (``cyii sync``)."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import config, invoices as invoices_module, portal, store
from .consumption import fetch_daily, fetch_hourly, raise_for_failure

DEFAULT_DAYS = 2

#: How many trailing days the portal may still amend. A day archived while it
#: is still running holds a partial value; the next syncs reconcile it.
OPEN_WINDOW_DAYS = 3


def _count(number: int, singular: str, plural: str) -> str:
    return "%d %s" % (number, singular if number == 1 else plural)


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True)
class SyncSummary:
    """What one sync changed, ready for the human or JSON output."""

    contracts: int = 0
    readings_new: int = 0
    readings_updated: int = 0
    invoices_new: int = 0
    invoices_downloaded: int = 0
    gaps: int = 0

    def as_dict(self) -> dict:
        return {
            "contracts": self.contracts,
            "readings_new": self.readings_new,
            "readings_updated": self.readings_updated,
            "invoices_new": self.invoices_new,
            "invoices_downloaded": self.invoices_downloaded,
            "gaps": self.gaps,
        }

    def has_news(self) -> bool:
        return bool(
            self.readings_new
            or self.readings_updated
            or self.invoices_new
            or self.invoices_downloaded
        )

    def summary_line(self) -> str:
        return "%s, %s, %s, %s" % (
            _count(self.contracts, "contrato", "contratos"),
            _count(self.readings_new, "lectura nueva", "lecturas nuevas"),
            _count(self.invoices_new, "factura nueva", "facturas nuevas"),
            _count(self.gaps, "hueco", "huecos"),
        )


def _day_of(reading, granularity: str) -> datetime.date:
    """The calendar day a reading belongs to."""
    if granularity == "hour":
        return reading.ts.date()
    return reading.date


def _invoice_row(invoice, result, downloaded_at: Optional[str]) -> dict:
    return {
        "id": invoice.id,
        "contract_id": invoice.contract_id,
        "period_start": invoice.period_start.isoformat(),
        "period_end": invoice.period_end.isoformat(),
        "issued_on": invoice.issued_on.isoformat(),
        "amount_eur": invoice.amount_eur,
        "m3": invoice.m3,
        "estimated_read": 1 if invoice.estimated_read else 0,
        "pdf_path": str(result.path),
        "downloaded_at": downloaded_at,
    }


def _invoices_for(transport, contract_id: str, reselect: bool):
    """Invoices the page lists for one contract, after selecting it if needed."""
    page = transport.get(portal.INVOICES_URL)
    raise_for_failure(page, "invoices page")
    if reselect:
        selection = portal.select_contract(page.text, contract_id)
        transport.post(selection.action, selection.fields)
        page = transport.get(portal.INVOICES_URL)
        raise_for_failure(page, "invoices page")
    return [
        invoice
        for invoice in invoices_module.parse_invoices(page.text)
        if invoice.contract_id == contract_id
    ]


def run_sync(
    transport,
    conn,
    *,
    days: int = DEFAULT_DAYS,
    force: bool = False,
    today: Optional[datetime.date] = None,
    invoices_dir: Optional[Path] = None,
) -> SyncSummary:
    """Archive contracts, the last ``days`` of consumption and new invoices."""
    if days < 1:
        raise ValueError("the number of days must be at least 1")
    end = today or datetime.date.today()
    start = end - datetime.timedelta(days=days - 1)
    directory = Path(invoices_dir) if invoices_dir is not None else config.invoices_dir()

    page = transport.get(portal.CONSUMPTION_URL)
    raise_for_failure(page, "consumption page")
    contracts = portal.list_contracts(page.text)

    readings_new = readings_updated = invoices_new = downloaded = gaps = 0
    for contract in contracts:
        store.upsert_contract(conn, contract.id)
        if len(contracts) > 1:
            selection = portal.select_contract(page.text, contract.id)
            transport.post(selection.action, selection.fields)

        daily = fetch_daily(start, end, transport, contract.id)
        hourly = fetch_hourly(start, end, transport, contract.id)
        # The last three days are still the portal's to amend: a sync during
        # the day stores a partial value, and freezing it would under-count
        # that day forever. Three days cover a weekend without a sync. Older
        # days stay untouched unless --force.
        open_since = end - datetime.timedelta(days=OPEN_WINDOW_DAYS - 1)
        for granularity, readings in (("day", daily), ("hour", hourly)):
            if force:
                result = store.upsert_readings(
                    conn, contract.id, readings, granularity, force=True
                )
                readings_new += result.inserted
                readings_updated += result.updated
                continue
            settled = [r for r in readings if _day_of(r, granularity) < open_since]
            recent = [r for r in readings if _day_of(r, granularity) >= open_since]
            older = store.upsert_readings(conn, contract.id, settled, granularity)
            fresh = store.refresh_readings(
                conn, contract.id, recent, granularity, since=open_since
            )
            readings_new += older.inserted + fresh.inserted
            readings_updated += older.updated + fresh.updated
        gaps += len(store.gaps(conn, contract.id, start, end))

        rows = []
        for invoice in _invoices_for(transport, contract.id, len(contracts) > 1):
            result = invoices_module.download_pdf(
                transport, invoice, directory, force=force
            )
            if result.downloaded:
                downloaded += 1
            rows.append(
                _invoice_row(invoice, result, _now_iso() if result.downloaded else None)
            )
        invoices_new += store.upsert_invoices(conn, rows).inserted

    return SyncSummary(
        contracts=len(contracts),
        readings_new=readings_new,
        readings_updated=readings_updated,
        invoices_new=invoices_new,
        invoices_downloaded=downloaded,
        gaps=gaps,
    )
