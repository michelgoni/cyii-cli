"""Tests for the HTTP layer."""

from __future__ import annotations

import ssl

import pytest

from cyii import http
from cyii.http import CERT_PATH, Response, build_ssl_context, fetch

PORTAL_HOME = "https://oficinavirtual.canaldeisabelsegunda.es/"
INTERMEDIATE_CN = "Sectigo Public Server Authentication CA OV R36"


def _common_names(context: ssl.SSLContext) -> set:
    names = set()
    for cert in context.get_ca_certs():
        for attribute in cert.get("subject", ()):
            for key, value in attribute:
                if key == "commonName":
                    names.add(value)
    return names


def test_ssl_context_loads_intermediate():
    assert CERT_PATH.is_file(), f"bundled intermediate not found at {CERT_PATH}"

    context = build_ssl_context()

    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert INTERMEDIATE_CN in _common_names(context)


def test_ssl_context_falls_back_to_a_system_bundle(monkeypatch):
    empty = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    monkeypatch.setattr(
        http.ssl, "create_default_context", lambda *args, **kwargs: empty
    )
    monkeypatch.setattr(http, "SYSTEM_CA_FILES", (CERT_PATH,))

    context = http.build_ssl_context()

    assert INTERMEDIATE_CN in _common_names(context)


@pytest.mark.live
def test_fetch_homepage_live():
    response = fetch(PORTAL_HOME)

    assert response.status == 200

def test_transport_sends_cookies_and_user_agent(monkeypatch):
    calls = []

    def fake_fetch(url, **kwargs):
        calls.append((url, kwargs))
        return Response(200, url, {}, b"")

    monkeypatch.setattr(http, "fetch", fake_fetch)
    transport = http.Transport({"JSESSIONID": "fake-value"}, "UA/1", min_interval=0)

    transport.get("https://portal.example/a")

    assert calls[0][0] == "https://portal.example/a"
    assert calls[0][1]["cookies"] == {"JSESSIONID": "fake-value"}
    assert calls[0][1]["headers"] == {"User-Agent": "UA/1"}
    assert calls[0][1]["method"] == "GET"


def test_transport_posts_form_fields(monkeypatch):
    calls = []

    def fake_fetch(url, **kwargs):
        calls.append((url, kwargs))
        return Response(200, url, {}, b"")

    monkeypatch.setattr(http, "fetch", fake_fetch)
    transport = http.Transport({"JSESSIONID": "fake-value"}, "UA/1", min_interval=0)

    transport.post("https://portal.example/a", {"p_p_lifecycle": "1"})

    assert calls[0][1]["method"] == "POST"
    assert calls[0][1]["data"] == {"p_p_lifecycle": "1"}

def test_transport_caps_requests_per_minute(monkeypatch):
    clock = {"now": 0.0}
    sleeps = []

    monkeypatch.setattr(http.time, "monotonic", lambda: clock["now"])

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(http.time, "sleep", fake_sleep)
    monkeypatch.setattr(http, "fetch", lambda url, **kwargs: Response(200, url, {}, b""))

    transport = http.Transport(
        {"JSESSIONID": "x"}, "UA/1", min_interval=0, max_per_minute=2
    )
    for _ in range(3):
        transport.get("https://portal.example/a")

    assert sleeps == [pytest.approx(60.0)]


def test_transport_does_not_follow_redirects_by_default(monkeypatch):
    calls = []

    def fake_fetch(url, **kwargs):
        calls.append(kwargs)
        return Response(200, url, {}, b"")

    monkeypatch.setattr(http, "fetch", fake_fetch)
    transport = http.Transport({"JSESSIONID": "fake-value"}, "UA/1", min_interval=0)

    transport.get("https://portal.example/a")
    transport.post("https://portal.example/a", {"a": "1"})

    assert [call["follow_redirects"] for call in calls] == [False, False]
