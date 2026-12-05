"""Tests for invoices."""

from __future__ import annotations

import datetime
import os
from pathlib import Path

import pytest

from cyii import portal
from cyii.consumption import FetchError
from cyii.http import Response
from cyii.invoices import (
    Invoice,
    download_pdf,
    invoice_filename,
    list_invoices,
    parse_invoices,
)

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "facturas_page.html"

HEADER = [
    "CONTRATO",
    "FECHA",
    "IMPORTE",
    "CONSUMO",
    "LECTURA",
    "FACTURA",
    "TIPO",
    "PERIODO FACTURADO",
    "CÁLCULO",
    "ESTADO",
]


class FakeTransport:
    """Stands in for http.Transport: records calls and returns one response."""

    def __init__(self, response: Response) -> None:
        self.response = response
        self.calls = []

    def get(self, url: str, **kwargs) -> Response:
        self.calls.append(url)
        return self.response


def _pdf_response(body: bytes = b"%PDF-1.4 fake invoice\n") -> Response:
    return Response(
        status=200,
        url="https://oficinavirtual.canaldeisabelsegunda.es/invoice.pdf",
        headers={"content-type": "application/pdf"},
        body=body,
    )


def _invoices():
    return parse_invoices(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_lists_the_four_invoices_in_page_order():
    invoices = _invoices()

    assert len(invoices) == 4
    assert [invoice.id for invoice in invoices] == [
        "270000000001",
        "270000000002",
        "270000000003",
        "270000000004",
    ]


def test_first_invoice_fields():
    invoice = _invoices()[0]

    assert isinstance(invoice, Invoice)
    assert invoice.contract_id == "999999999"
    assert invoice.issued_on == datetime.date(2027, 3, 3)
    assert invoice.amount_eur == pytest.approx(21.45)
    assert invoice.m3 == pytest.approx(8.0)
    assert invoice.period_start == datetime.date(2027, 1, 1)
    assert invoice.period_end == datetime.date(2027, 3, 2)
    assert invoice.estimated_read is False


def test_last_invoice_fields():
    invoice = _invoices()[3]

    assert invoice.issued_on == datetime.date(2026, 9, 2)
    assert invoice.amount_eur == pytest.approx(18.77)
    assert invoice.m3 == pytest.approx(4.0)
    assert invoice.period_start == datetime.date(2026, 7, 6)
    assert invoice.period_end == datetime.date(2026, 9, 1)
    assert invoice.estimated_read is True


def test_estimated_invoices_are_flagged():
    assert [invoice.estimated_read for invoice in _invoices()] == [
        False,
        True,
        False,
        True,
    ]


def test_pdf_link_is_the_pdf_download_not_the_factura_e_one():
    invoice = _invoices()[0]

    assert invoice.pdf_url.startswith(portal.BASE_URL)
    assert "SYNTHFORMAT2" in invoice.pdf_url


def test_relative_pdf_links_are_resolved_against_the_portal():
    page = _page(
        [
            (
                ["999999999", "03/03/2027", "21,45 &euro;", "8 m<sup>3</sup>", "204 m",
                 "270000000009", "C", "01/01/2027 - 02/03/2027",
                 "DIFERENCIA DE ÍNDICES", "Pagada"],
                "/group/ovir/factura?p_auth=X",
            )
        ]
    )

    invoice = parse_invoices(page)[0]

    assert invoice.pdf_url == portal.BASE_URL + "/group/ovir/factura?p_auth=X"


def test_pdf_link_outside_the_portal_is_refused():
    page = _page(
        [
            (
                ["999999999", "03/03/2027", "21,45 &euro;", "8 m<sup>3</sup>", "204 m",
                 "270000000010", "C", "01/01/2027 - 02/03/2027",
                 "DIFERENCIA DE ÍNDICES", "Pagada"],
                "https://evil.example/factura.pdf",
            )
        ]
    )

    with pytest.raises(portal.FormatError):
        parse_invoices(page)


def test_columns_are_matched_by_header_name_not_position():
    header = ["FACTURA", "PERIODO FACTURADO", "FECHA", "IMPORTE", "CONSUMO",
              "CONTRATO", "CÁLCULO", "ESTADO"]
    page = _table(
        header,
        [
            [
                "270000000010",
                "01/01/2027 - 02/03/2027",
                "03/03/2027",
                "21,45 &euro;",
                "8 m<sup>3</sup>",
                "999999999",
                "ESTIMACIÓN",
                "Pagada",
                _pdf_link("/group/ovir/factura?id=10"),
            ]
        ],
    )

    invoice = parse_invoices(page)[0]

    assert invoice.id == "270000000010"
    assert invoice.contract_id == "999999999"
    assert invoice.issued_on == datetime.date(2027, 3, 3)
    assert invoice.amount_eur == pytest.approx(21.45)
    assert invoice.m3 == pytest.approx(8.0)
    assert invoice.estimated_read is True


def test_missing_table_names_the_missing_selector():
    with pytest.raises(portal.FormatError) as excinfo:
        parse_invoices("<html><body><p>nada</p></body></html>")

    message = str(excinfo.value)
    assert "FACTURA" in message
    assert "PERIODO FACTURADO" in message


def test_row_without_a_pdf_link_fails_loudly():
    page = _table(
        HEADER,
        [
            ["999999999", "03/03/2027", "21,45 &euro;", "8 m<sup>3</sup>", "204 m",
             "270000000011", "C", "01/01/2027 - 02/03/2027",
             "DIFERENCIA DE ÍNDICES", "Pagada"]
        ],
    )

    with pytest.raises(portal.FormatError) as excinfo:
        parse_invoices(page)

    assert "Descarga en PDF" in str(excinfo.value)


def test_unparseable_amount_names_the_column():
    page = _page(
        [
            (
                ["999999999", "03/03/2027", "mucho", "8 m<sup>3</sup>", "204 m",
                 "270000000012", "C", "01/01/2027 - 02/03/2027",
                 "DIFERENCIA DE ÍNDICES", "Pagada"],
                "/x",
            )
        ]
    )

    with pytest.raises(portal.FormatError) as excinfo:
        parse_invoices(page)

    assert "IMPORTE" in str(excinfo.value)


def test_unknown_calculo_value_is_rejected():
    page = _page(
        [
            (
                ["999999999", "03/03/2027", "21,45 &euro;", "8 m<sup>3</sup>", "204 m",
                 "270000000013", "C", "01/01/2027 - 02/03/2027", "LO QUE SEA",
                 "Pagada"],
                "/x",
            )
        ]
    )

    with pytest.raises(portal.FormatError) as excinfo:
        parse_invoices(page)

    assert "CÁLCULO" in str(excinfo.value)


def test_no_invoice_rows_is_an_empty_list_when_the_table_exists():
    assert parse_invoices(_table(HEADER, [])) == []


def test_thousands_separator_in_the_amount_is_understood():
    page = _page(
        [
            (
                ["999999999", "03/03/2027", "1.234,56 &euro;", "8 m<sup>3</sup>",
                 "204 m", "270000000014", "C", "01/01/2027 - 02/03/2027",
                 "DIFERENCIA DE ÍNDICES", "Pagada"],
                "/x",
            )
        ]
    )

    assert parse_invoices(page)[0].amount_eur == pytest.approx(1234.56)


def test_filename_is_issue_date_then_id():
    assert invoice_filename(_invoices()[0]) == "2027-03-03_270000000001.pdf"


def test_list_invoices_fetches_the_invoices_page():
    transport = FakeTransport(
        Response(
            status=200,
            url=portal.INVOICES_URL,
            headers={"content-type": "text/html"},
            body=FIXTURE.read_bytes(),
        )
    )

    invoices = list_invoices(transport)

    assert transport.calls == [portal.INVOICES_URL]
    assert len(invoices) == 4


def test_download_pdf_writes_the_file_privately(tmp_path):
    invoice = _invoices()[0]
    transport = FakeTransport(_pdf_response())

    result = download_pdf(transport, invoice, tmp_path)

    assert result.downloaded is True
    assert result.path == tmp_path / "2027-03-03_270000000001.pdf"
    assert result.path.read_bytes() == b"%PDF-1.4 fake invoice\n"
    assert os.stat(result.path).st_mode & 0o777 == 0o600
    assert transport.calls == [invoice.pdf_url]


def test_download_pdf_skips_a_file_already_there(tmp_path):
    invoice = _invoices()[0]
    target = tmp_path / "2027-03-03_270000000001.pdf"
    target.write_bytes(b"%PDF-1.4 fake invoice\n")
    transport = FakeTransport(_pdf_response())

    result = download_pdf(transport, invoice, tmp_path)

    assert result.downloaded is False
    assert result.path == target
    assert transport.calls == []


def test_download_pdf_force_rewrites_the_file(tmp_path):
    invoice = _invoices()[0]
    target = tmp_path / "2027-03-03_270000000001.pdf"
    target.write_bytes(b"%PDF-1.4 old\n")
    transport = FakeTransport(_pdf_response())

    result = download_pdf(transport, invoice, tmp_path, force=True)

    assert result.downloaded is True
    assert target.read_bytes() == b"%PDF-1.4 fake invoice\n"


def test_download_pdf_refuses_a_login_page_instead_of_a_pdf(tmp_path):
    invoice = _invoices()[0]
    transport = FakeTransport(
        Response(
            status=200,
            url=invoice.pdf_url,
            headers={"content-type": "text/html;charset=UTF-8"},
            body=b"<html>login</html>",
        )
    )

    with pytest.raises(portal.FormatError) as excinfo:
        download_pdf(transport, invoice, tmp_path)

    assert "application/pdf" in str(excinfo.value)
    assert list(tmp_path.iterdir()) == []


def test_download_pdf_maps_an_expired_session_to_exit_code_3(tmp_path):
    invoice = _invoices()[0]
    transport = FakeTransport(
        Response(status=401, url=invoice.pdf_url, headers={}, body=b"")
    )

    with pytest.raises(FetchError) as excinfo:
        download_pdf(transport, invoice, tmp_path)

    assert excinfo.value.exit_code == 3


def _pdf_link(href: str, label: str = "Descarga en PDF") -> str:
    return '<a href="%s">%s</a>' % (href, label)


def _table(header, rows) -> str:
    head = "".join("<th>%s</th>" % name for name in header)
    body = "".join(
        "<tr>" + "".join("<td>%s</td>" % cell for cell in cells) + "</tr>"
        for cells in rows
    )
    return (
        '<html><body><table class="table table-facturas">'
        "<thead><tr>%s</tr></thead><tbody>%s</tbody></table></body></html>"
        % (head, body)
    )


def _page(rows) -> str:
    """rows: (ten cell values, pdf href) pairs, in the fixture's column order."""
    return _table(HEADER, [cells + [_pdf_link(href)] for cells, href in rows])
