"""Invoice listing and PDF downloads (``/group/ovir/facturas-y-consumo``)."""

from __future__ import annotations

import datetime
import html
import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.parse import urljoin

from . import config, portal
from .consumption import parse_number, raise_for_failure

DATE_FORMAT = "%d/%m/%Y"
PDF_CONTENT_TYPE = "application/pdf"
PDF_MAGIC = b"%PDF"

_REQUIRED_COLUMNS = (
    "contrato",
    "fecha",
    "importe",
    "consumo",
    "factura",
    "periodo facturado",
    "calculo",
)

_PERIOD_RE = re.compile(
    r"(\d{2}/\d{2}/\d{4})\s*-\s*(\d{2}/\d{2}/\d{4})"
)
_M3_RE = re.compile(r"([0-9][0-9.,]*)\s*m", re.IGNORECASE)


@dataclass(frozen=True)
class Invoice:
    """One invoice row as the portal lists it."""

    id: str
    contract_id: str
    issued_on: datetime.date
    amount_eur: Optional[float]
    m3: float
    period_start: datetime.date
    period_end: datetime.date
    estimated_read: bool
    pdf_url: str


@dataclass(frozen=True)
class DownloadResult:
    """Outcome of asking for one invoice PDF."""

    path: Path
    downloaded: bool
    size: int


def _plain(text: str) -> str:
    """Lowercase, accent-free, single-spaced text for header matching."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    without_marks = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return " ".join(without_marks.lower().split())


@dataclass
class _Cell:
    parts: List[str] = field(default_factory=list)
    links: List[Tuple[str, str]] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join("".join(self.parts).split())


class _TableReader(HTMLParser):
    """Collects table rows as cells with their text and links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: List[List[_Cell]] = []
        self._row: Optional[List[_Cell]] = None
        self._cell: Optional[_Cell] = None
        self._link: Optional[dict] = None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "tr":
            self._row = []
            return
        if tag in ("td", "th"):
            if self._row is None:
                self._row = []
            self._cell = _Cell()
            return
        if tag == "a" and self._cell is not None:
            self._link = {"href": fields.get("href") or "", "text": []}

    def handle_endtag(self, tag):
        if tag == "a" and self._link is not None:
            if self._cell is not None:
                href = str(self._link["href"])
                label = " ".join("".join(self._link["text"]).split())
                self._cell.links.append((href, label))
            self._link = None
            return
        if tag in ("td", "th"):
            if self._cell is not None and self._row is not None:
                self._row.append(self._cell)
            self._cell = None
            return
        if tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.parts.append(data)
        if self._link is not None:
            self._link["text"].append(data)


def _header_columns(rows: List[List[_Cell]]) -> Tuple[Optional[int], dict]:
    for index, row in enumerate(rows):
        names = [_plain(cell.text) for cell in row]
        if "factura" in names and "periodo facturado" in names:
            columns = {}
            for position, name in enumerate(names):
                if name and name not in columns:
                    columns[name] = position
            return index, columns
    return None, {}


def parse_invoices(page: str) -> List[Invoice]:
    """Parse the invoice table of the invoices page, in document order."""
    reader = _TableReader()
    reader.feed(page)
    reader.close()

    header_index, columns = _header_columns(reader.rows)
    if header_index is None:
        raise portal.FormatError(
            "no invoices table found: expected a table with FACTURA and"
            " PERIODO FACTURADO columns"
        )
    missing = [name for name in _REQUIRED_COLUMNS if name not in columns]
    if missing:
        raise portal.FormatError(
            "the invoices table has no %s column"
            % ", ".join(name.upper() for name in missing)
        )

    invoices = []
    for row in reader.rows[header_index + 1:]:
        if not row or all(not cell.text for cell in row):
            continue
        invoices.append(_parse_row(row, columns))
    return invoices

def _cell(row: List[_Cell], columns: dict, name: str, number: int) -> str:
    position = columns[name]
    if position >= len(row):
        raise portal.FormatError(
            "invoice row %d: the %s column is missing" % (number, name.upper())
        )
    return row[position].text


def _date(raw: str, column: str, number: int) -> datetime.date:
    try:
        return datetime.datetime.strptime(raw, DATE_FORMAT).date()
    except ValueError:
        raise portal.FormatError(
            "invoice row %d: cannot parse %s %r as dd/mm/yyyy"
            % (number, column.upper(), raw)
        ) from None


def _amount(raw: str, number: int) -> Optional[float]:
    if not raw.strip():
        return None
    cleaned = re.sub(r"[^0-9,.\-]", "", raw)
    if not cleaned:
        raise portal.FormatError(
            "invoice row %d: cannot parse IMPORTE %r as a number" % (number, raw)
        )
    try:
        return parse_number(cleaned)
    except ValueError:
        raise portal.FormatError(
            "invoice row %d: cannot parse IMPORTE %r as a number" % (number, raw)
        ) from None


def _m3(raw: str, number: int) -> float:
    match = _M3_RE.match(raw)
    if not match:
        raise portal.FormatError(
            "invoice row %d: cannot parse CONSUMO %r as m3" % (number, raw)
        )
    try:
        return parse_number(match.group(1))
    except ValueError:
        raise portal.FormatError(
            "invoice row %d: cannot parse CONSUMO %r as m3" % (number, raw)
        ) from None


def _period(raw: str, number: int) -> Tuple[datetime.date, datetime.date]:
    match = _PERIOD_RE.search(raw)
    if not match:
        raise portal.FormatError(
            "invoice row %d: cannot parse PERIODO FACTURADO %r as"
            " dd/mm/yyyy - dd/mm/yyyy" % (number, raw)
        )
    return (
        _date(match.group(1), "PERIODO FACTURADO", number),
        _date(match.group(2), "PERIODO FACTURADO", number),
    )


def _estimated(raw: str, number: int) -> bool:
    label = _plain(raw)
    if "estimacion" in label:
        return True
    if "diferencia de indices" in label:
        return False
    raise portal.FormatError(
        "invoice row %d: unknown C\u00c1LCULO value %r" % (number, raw)
    )


def _pdf_url(row: List[_Cell], number: int, invoice_id: str) -> str:
    for cell in row:
        for href, label in cell.links:
            if href and "pdf" in _plain(label):
                return urljoin(portal.BASE_URL + "/", html.unescape(href))
    raise portal.FormatError(
        "invoice row %d (%s): no Descarga en PDF link found"
        % (number, invoice_id)
    )


def _parse_row(row: List[_Cell], columns: dict) -> Invoice:
    number = len(row)
    invoice_id = _cell(row, columns, "factura", number)
    if not invoice_id:
        raise portal.FormatError(
            "invoice row %d: the FACTURA cell is empty" % number
        )

    period_start, period_end = _period(
        _cell(row, columns, "periodo facturado", number), number
    )
    return Invoice(
        id=invoice_id,
        contract_id=_cell(row, columns, "contrato", number),
        issued_on=_date(_cell(row, columns, "fecha", number), "FECHA", number),
        amount_eur=_amount(_cell(row, columns, "importe", number), number),
        m3=_m3(_cell(row, columns, "consumo", number), number),
        period_start=period_start,
        period_end=period_end,
        estimated_read=_estimated(_cell(row, columns, "calculo", number), number),
        pdf_url=_pdf_url(row, number, invoice_id),
    )


def list_invoices(transport) -> List[Invoice]:
    """Download the invoices page and parse its table."""
    page = transport.get(portal.INVOICES_URL)
    raise_for_failure(page, "invoices page")
    return parse_invoices(page.text)


def invoice_filename(invoice: Invoice) -> str:
    """YYYY-MM-DD_id.pdf, safe to join onto a directory."""
    safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", invoice.id)
    return "%s_%s.pdf" % (invoice.issued_on.isoformat(), safe_id)


def download_pdf(
    transport,
    invoice: Invoice,
    dest_dir: Optional[Path] = None,
    *,
    force: bool = False,
) -> DownloadResult:
    """Download one invoice PDF, skipping a file that is already archived.

    The download is validated before it replaces anything: the portal answers
    with its login page (HTTP 200) when the session is dead, and that must
    never be stored as a PDF.
    """
    directory = Path(dest_dir) if dest_dir is not None else config.invoices_dir()
    config.ensure_private_dir(directory)
    target = directory / invoice_filename(invoice)

    if target.is_file() and target.stat().st_size > 0 and not force:
        return DownloadResult(target, False, target.stat().st_size)

    response = transport.get(invoice.pdf_url)
    raise_for_failure(response, "invoice PDF")
    content_type = response.header("content-type").lower()
    if PDF_CONTENT_TYPE not in content_type:
        raise portal.FormatError(
            "the invoice download is not a PDF (expected %s, got %s); the"
            " session may have expired"
            % (PDF_CONTENT_TYPE, content_type or "no Content-Type")
        )
    if not response.body.startswith(PDF_MAGIC):
        raise portal.FormatError(
            "the invoice download does not start with %PDF; the portal"
            " answered with something else"
        )

    descriptor, temporary_name = tempfile.mkstemp(
        dir=str(directory), prefix=".invoice-", suffix=".pdf.tmp"
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(response.body)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, config.FILE_MODE)
        os.replace(temporary, target)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise

    return DownloadResult(target, True, len(response.body))