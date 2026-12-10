"""The portal rotates its session cookie; the CLI has to follow it.

A run that keeps the value captured hours ago works until the server stops
honouring it, and the failure looks exactly like an expired session. These tests
pin the plumbing that stops that from happening: the header is kept unjoined,
the attributes are dropped, the transport switches to the new value mid-run, and
what changed ends up on disk.
"""

from __future__ import annotations

import email.message
from pathlib import Path

import pytest

from cyii import auth, config, http


def _headers(*values):
    message = email.message.Message()
    for value in values:
        message.add_header("Set-Cookie", value)
    return message


def test_every_set_cookie_is_kept_apart():
    response = http._to_response(
        "https://portal.example/a",
        200,
        _headers("JSESSIONID=abc; Path=/", "TS01=xyz; Path=/"),
        b"ok",
    )

    assert response.set_cookies == ["JSESSIONID=abc; Path=/", "TS01=xyz; Path=/"]


def test_headers_without_set_cookie_leave_an_empty_list():
    response = http._to_response("https://portal.example/a", 200, _headers(), b"")

    assert response.set_cookies == []


def test_attributes_are_dropped_and_expires_commas_do_not_split_the_cookie():
    pairs = http.parse_set_cookies(
        [
            "JSESSIONID=abc123; Path=/; Expires=Wed, 21 Oct 2026 07:28:00 GMT",
            "TS01=xyz; HttpOnly",
        ]
    )

    assert pairs == {"JSESSIONID": "abc123", "TS01": "xyz"}


def test_junk_and_empty_values_are_ignored():
    assert http.parse_set_cookies(["", "no-equals-sign", "=novalue", "ok=1"]) == {"ok": "1"}


def test_transport_switches_to_the_rotated_value_mid_run(monkeypatch):
    seen = []

    def fake_fetch(url, **kwargs):
        seen.append(dict(kwargs["cookies"]))
        if len(seen) == 1:
            return http.Response(
                200, url, {}, b"", set_cookies=["JSESSIONID=rotated; Path=/"]
            )
        return http.Response(200, url, {}, b"")

    monkeypatch.setattr(http, "fetch", fake_fetch)
    reported = []
    transport = http.Transport(
        {"JSESSIONID": "captured"},
        "UA/1",
        min_interval=0,
        on_cookies=lambda cookies: reported.append(dict(cookies)),
    )

    transport.get("https://portal.example/a")
    transport.get("https://portal.example/b")

    assert seen == [{"JSESSIONID": "captured"}, {"JSESSIONID": "rotated"}]
    assert reported == [{"JSESSIONID": "rotated"}]


def test_transport_without_rotation_calls_no_hook(monkeypatch):
    reported = []
    monkeypatch.setattr(http, "fetch", lambda url, **kwargs: http.Response(200, url, {}, b""))

    transport = http.Transport(
        {"JSESSIONID": "captured"},
        "UA/1",
        min_interval=0,
        on_cookies=lambda cookies: reported.append(cookies),
    )
    transport.get("https://portal.example/a")

    assert reported == []


def test_apply_rotated_persists_only_what_changed(tmp_path: Path):
    path = tmp_path / "session.json"
    session = auth.Session(cookies={"JSESSIONID": "old"}, captured_at="2026-01-01T00:00:00+00:00")

    changed = auth.apply_rotated(session, {"JSESSIONID": "new", "TS01": "x"}, path)

    assert changed == ["JSESSIONID", "TS01"]
    assert session.cookies == {"JSESSIONID": "new", "TS01": "x"}
    assert path.stat().st_mode & 0o777 == config.FILE_MODE

    again = auth.apply_rotated(session, {"JSESSIONID": "new"}, path)
    assert again == []


def test_apply_rotated_refuses_a_value_that_could_split_the_header(tmp_path: Path):
    session = auth.Session(cookies={"JSESSIONID": "old"})

    with pytest.raises(auth.SessionMalformed):
        auth.apply_rotated(session, {"JSESSIONID": "bad\r\nInjected: 1"}, tmp_path / "s.json")
