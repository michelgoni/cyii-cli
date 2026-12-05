"""Tests for portal HTML parsing and the ``debug dump`` command."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

from cyii import auth, cli, config, portal
from cyii.http import Response

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_find_export_csv_url_from_synthetic_page():
    url = portal.find_export_csv_url(read_fixture("consumo_page.html"))

    assert url.startswith(portal.BASE_URL + "/group/ovir/consumo?")
    assert "p_p_resource_id=%2Ftelelecturas%2Fexport-csv" in url
    assert "&amp;" not in url


def test_find_export_csv_url_ignores_other_export_links():
    page = (
        '<a href="/x?p_p_resource_id=%2Ftelelecturas%2FexportInforme&amp;f=XLSX">Informe</a>'
        '<a href="/x?p_p_resource_id=%2Ftelelecturas%2FexportGrafico&amp;f=XLSX">Excel</a>'
        '<a href="/x?p_p_resource_id=%2Ftelelecturas%2Fexport-csv&amp;f=CSV">CSV</a>'
    )

    url = portal.find_export_csv_url(page)

    assert "export-csv" in url
    assert url.startswith(portal.BASE_URL)


def test_find_export_csv_url_raises_when_the_link_is_gone():
    with pytest.raises(portal.FormatError):
        portal.find_export_csv_url("<html><body>otra cosa</body></html>")


def test_find_auth_token_from_synthetic_page():
    assert portal.find_auth_token(read_fixture("consumo_page.html")) == "SYNTH0001"


def test_find_auth_token_raises_when_missing():
    with pytest.raises(portal.FormatError):
        portal.find_auth_token("<html></html>")


def store_fake_session(tmp_path: Path) -> Path:
    path = tmp_path / "session.json"
    auth.save_session(auth.Session(cookies={"JSESSIONID": "fake-value"}), path=path)
    return path


def test_debug_dump_saves_consumo_html_and_csv(monkeypatch, tmp_path, capsys):
    session_file = store_fake_session(tmp_path)
    monkeypatch.setattr(config, "session_path", lambda: session_file)
    monkeypatch.setattr(cli, "RATE_LIMIT_SECONDS", 0)

    page = read_fixture("consumo_page.html").encode("utf-8")
    csv_body = (FIXTURES / "consumo_diario.csv").read_bytes()
    calls = []

    def fake_fetch(url, **kwargs):
        calls.append(url)
        if "export-csv" in url:
            return Response(200, url, {"content-type": "text/csv;charset=UTF-8"}, csv_body)
        return Response(200, url, {"content-type": "text/html;charset=UTF-8"}, page)

    monkeypatch.setattr(cli, "fetch", fake_fetch)
    out_dir = tmp_path / "dump"

    code = cli.main(["debug", "dump", "--page", "consumo", "--out", str(out_dir)])

    captured = capsys.readouterr()
    assert code == cli.EXIT_OK
    assert (out_dir / "consumo_page.html").read_bytes() == page
    assert (out_dir / "consumo.csv").read_bytes() == csv_body
    assert stat.S_IMODE((out_dir / "consumo.csv").stat().st_mode) == 0o600
    assert len(calls) == 2
    assert "consumo.csv" in captured.out


def test_debug_dump_facturas_saves_only_html(monkeypatch, tmp_path):
    session_file = store_fake_session(tmp_path)
    monkeypatch.setattr(config, "session_path", lambda: session_file)
    monkeypatch.setattr(cli, "RATE_LIMIT_SECONDS", 0)

    page = read_fixture("facturas_page.html").encode("utf-8")
    calls = []

    def fake_fetch(url, **kwargs):
        calls.append(url)
        return Response(200, url, {"content-type": "text/html;charset=UTF-8"}, page)

    monkeypatch.setattr(cli, "fetch", fake_fetch)
    out_dir = tmp_path / "dump"

    code = cli.main(["debug", "dump", "--page", "facturas", "--out", str(out_dir)])

    assert code == cli.EXIT_OK
    assert sorted(p.name for p in out_dir.iterdir()) == ["facturas_page.html"]
    assert calls == [portal.INVOICES_URL]


def test_debug_dump_fails_with_code_4_when_the_csv_link_is_missing(monkeypatch, tmp_path):
    session_file = store_fake_session(tmp_path)
    monkeypatch.setattr(config, "session_path", lambda: session_file)
    monkeypatch.setattr(cli, "RATE_LIMIT_SECONDS", 0)

    page = b"<html><body>sin enlaces</body></html>"

    def fake_fetch(url, **kwargs):
        return Response(200, url, {"content-type": "text/html;charset=UTF-8"}, page)

    monkeypatch.setattr(cli, "fetch", fake_fetch)
    out_dir = tmp_path / "dump"

    code = cli.main(["debug", "dump", "--page", "consumo", "--out", str(out_dir)])

    assert code == cli.EXIT_FORMAT
    assert (out_dir / "consumo_page.html").read_bytes() == page


def test_debug_dump_requires_a_session(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "session_path", lambda: tmp_path / "session.json")

    code = cli.main(["debug", "dump", "--page", "consumo", "--out", str(tmp_path)])

    assert code == cli.EXIT_SESSION


def test_list_contracts_from_synthetic_page():
    contracts = portal.list_contracts(read_fixture("consumo_page.html"))

    assert [contract.id for contract in contracts] == ["999999999"]


def test_list_contracts_survives_reordered_and_repeated_markup():
    page = (
        '<form id="otro">'
        '<select name="_ovirtelelecturamodule_INSTANCE_x_contratosFiltro">'
        '<option value="888888888">sintético</option>'
        "</select>"
        "</form>"
        '<form id="_ovirwflistadocontratosmodule_INSTANCE_x_listadoContratoscab_contratoForm"'
        ' action="https://portal.example/grupo?p_auth=SYNTH0009" method="post">'
        '<input value="999999999" checked type="radio"'
        ' name="_ovirwflistadocontratosmodule_INSTANCE_x_listadoContratoscab_contractOption">'
        '<input type="radio" value="888888888"'
        ' name="_ovirwflistadocontratosmodule_INSTANCE_x_listadoContratoscab_contractOption">'
        '<input type="radio" value="999999999"'
        ' name="_ovirwflistadocontratosmodule_INSTANCE_x_listadoContratoscab_contractOption">'
        "</form>"
    )

    contracts = portal.list_contracts(page)

    assert [contract.id for contract in contracts] == ["999999999", "888888888"]


def test_list_contracts_raises_when_the_page_has_none():
    with pytest.raises(portal.FormatError):
        portal.list_contracts("<html><body>sin contratos</body></html>")


def test_select_contract_returns_the_form_submit():
    selection = portal.select_contract(read_fixture("consumo_page.html"), "999999999")

    assert selection.action.startswith(portal.BASE_URL + "/group/ovir/consumo?")
    assert "listadoContratoscab" in selection.action
    assert "&amp;" not in selection.action
    assert selection.fields == {
        "_ovirwflistadocontratosmodule_INSTANCE_synth00con_listadoContratoscab_contractOption": "999999999"
    }


def test_select_contract_rejects_a_contract_the_page_does_not_offer():
    with pytest.raises(portal.FormatError):
        portal.select_contract(read_fixture("consumo_page.html"), "111111111")


def test_csrf_token_can_come_from_a_query_string():
    assert portal.csrf_token("https://portal.example/grupo?a=1&p_auth=ABC123") == "ABC123"


def test_csrf_token_can_come_from_the_page():
    assert portal.csrf_token(read_fixture("consumo_page.html")) == "SYNTH0001"


def test_csrf_token_raises_when_the_page_has_none():
    with pytest.raises(portal.FormatError):
        portal.csrf_token("<html><body>nada</body></html>")

def test_consumption_search_form_from_synthetic_page():
    form = portal.consumption_search_form(read_fixture("consumo_page.html"))

    assert form.portlet_id == "ovirtelelecturamodule_INSTANCE_synth00tele"
    assert form.action.startswith(portal.BASE_URL + "/group/ovir/consumo?")
    assert "buscarForm" in form.action


def test_consumption_search_form_carries_every_current_value():
    form = portal.consumption_search_form(read_fixture("consumo_page.html"))

    prefix = "_ovirtelelecturamodule_INSTANCE_synth00tele"
    assert form.fields[prefix + "_fechaDesde"] == "2027-01-01"
    assert form.fields[prefix + "_fechaHasta"] == "2027-01-30"
    assert form.fields[prefix + "_periodicidad"] == "Diaria"
    assert form.fields[prefix + "_contratosFiltro"] == "999999999"
    assert form.fields[prefix + "_back"] == ""
    assert form.fields[prefix + "_prorrateado"] == ""


def test_consumption_search_form_raises_when_missing():
    with pytest.raises(portal.FormatError):
        portal.consumption_search_form("<html><body>sin formulario</body></html>")


def test_same_origin_accepts_the_portal_and_relative_paths():
    relative = "/group/ovir/consumo?x=1"
    absolute = portal.BASE_URL + relative

    assert portal.same_origin(relative) == absolute
    assert portal.same_origin(absolute) == absolute


@pytest.mark.parametrize(
    "link",
    [
        "https://evil.example/x",
        "//evil.example/x",
        "http://oficinavirtual.canaldeisabelsegunda.es/x",
        "https://oficinavirtual.canaldeisabelsegunda.es.evil.example/x",
        "https://oficinavirtual.canaldeisabelsegunda.es:8443/x",
    ],
)
def test_same_origin_refuses_anything_off_the_portal(link):
    with pytest.raises(portal.FormatError):
        portal.same_origin(link)


def test_same_origin_refuses_an_empty_link():
    with pytest.raises(portal.FormatError):
        portal.same_origin("   ")


def test_export_link_outside_the_portal_is_refused():
    page = (
        '<a href="https://evil.example/x?p_p_resource_id=%2Ftelelecturas%2Fexport-csv">'
        "CSV</a>"
    )

    with pytest.raises(portal.FormatError):
        portal.find_export_csv_url(page)


def test_scheme_relative_export_link_is_refused():
    page = '<a href="//evil.example/x?p_p_resource_id=%2Ftelelecturas%2Fexport-csv">CSV</a>'

    with pytest.raises(portal.FormatError):
        portal.find_export_csv_url(page)


def test_contract_form_pointing_outside_the_portal_is_refused():
    page = (
        '<form id="x_contratoForm" action="https://evil.example/post" method="post">'
        '<input value="999999999" type="radio" name="x_contractOption">'
        "</form>"
    )

    with pytest.raises(portal.FormatError):
        portal.select_contract(page, "999999999")


def test_search_form_pointing_outside_the_portal_is_refused():
    page = (
        '<form id="x" action="https://evil.example/buscarForm?p_p_id=abc" method="post">'
        '<input name="x_fechaDesde" value="2027-01-01">'
        "</form>"
    )

    with pytest.raises(portal.FormatError):
        portal.consumption_search_form(page)
