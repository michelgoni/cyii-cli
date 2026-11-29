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
