"""Tests for the session layer and the ``auth`` commands."""

from __future__ import annotations

import io
import json
import os
import stat
import sys

import pytest

from cyii import auth, cli, config
from cyii.http import HttpError, Response

SECRET = "s3cr3t-jsession-value"
CAPTURED_AT = "2026-11-28T19:05:00+01:00"
LOGIN_REDIRECT = (
    "https://oficinavirtual.canaldeisabelsegunda.es/c/portal/login"
    "?redirect=%2Fgroup%2Fovir%2Fconsumo&refererPlid=1"
)


def make_response(status, location=""):
    headers = {"location": location} if location else {}
    return Response(status=status, url="https://example.invalid", headers=headers, body=b"")


def make_fetcher(response=None, error=None, calls=None):
    def _fetch(
        url,
        *,
        cookies=None,
        method="GET",
        data=None,
        headers=None,
        follow_redirects=True,
        timeout=30,
    ):
        del method, data, timeout
        if calls is not None:
            calls.append(
                {
                    "url": url,
                    "cookies": dict(cookies or {}),
                    "headers": dict(headers or {}),
                    "follow_redirects": follow_redirects,
                }
            )
        if error is not None:
            raise error
        return response

    return _fetch


@pytest.fixture(autouse=True)
def no_retry_pause(monkeypatch):
    """The CLI waits 3 s before re-probing; tests must not."""
    monkeypatch.setattr(cli, "RETRY_PAUSE_SECONDS", 0)


class FakeTTY(io.StringIO):
    def isatty(self):
        return True


def point_session_at(monkeypatch, tmp_path):
    target = tmp_path / "session.json"
    monkeypatch.setattr(config, "session_path", lambda: target)
    return target


def test_parse_cookie_header_splits_names_and_values():
    cookies = auth.parse_cookie_header("JSESSIONID=abc123; LB_COOKIE=node=1; empty=; junk")

    assert cookies == {"JSESSIONID": "abc123", "LB_COOKIE": "node=1", "empty": ""}


def test_parse_cookie_header_tolerates_quotes_spaces_and_newlines():
    cookies = auth.parse_cookie_header('  JSESSIONID = "abc" ;\n otra = x  \n')

    assert cookies == {"JSESSIONID": "abc", "otra": "x"}


def test_parse_json_payload_keeps_all_cookies_and_user_agent():
    payload = json.dumps(
        {
            "captured_at": CAPTURED_AT,
            "user_agent": "Mozilla/5.0 custom",
            "cookies": {"JSESSIONID": SECRET, "LB_COOKIE": "lb"},
        }
    )

    session = auth.parse_session_payload(payload)

    assert session.cookies == {"JSESSIONID": SECRET, "LB_COOKIE": "lb"}
    assert session.user_agent == "Mozilla/5.0 custom"
    assert session.captured_at == CAPTURED_AT


def test_parse_json_payload_defaults_missing_user_agent_and_timestamp():
    session = auth.parse_session_payload(json.dumps({"cookies": {"JSESSIONID": SECRET}}))

    assert session.user_agent == config.DEFAULT_UA
    assert session.captured_at


def test_parse_raw_header_uses_default_user_agent():
    session = auth.parse_session_payload(f"JSESSIONID={SECRET}; LB=x")

    assert session.cookies == {"JSESSIONID": SECRET, "LB": "x"}
    assert session.user_agent == config.DEFAULT_UA
    assert session.captured_at


@pytest.mark.parametrize(
    "payload",
    ["", "   ", "{}", '{"cookies": {}}', '{"cookies": "nope"}', '{"cookies": [1]}', "junk"],
)
def test_parse_payload_rejects_unusable_input(payload):
    with pytest.raises(auth.SessionMalformed):
        auth.parse_session_payload(payload)


def test_save_session_writes_private_file_and_directory(tmp_path):
    target = tmp_path / "nested" / "session.json"

    path = auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}), path=target)

    assert path == target
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    assert json.loads(target.read_text(encoding="utf-8"))["cookies"] == {"JSESSIONID": SECRET}
    assert sorted(p.name for p in target.parent.iterdir()) == ["session.json"]


def test_save_session_does_not_write_through_a_planted_temp_symlink(tmp_path):
    target = tmp_path / "session.json"
    victim = tmp_path / "victim.txt"
    victim.write_text("original", encoding="utf-8")
    (tmp_path / "session.json.tmp").symlink_to(victim)

    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}), path=target)

    assert victim.read_text(encoding="utf-8") == "original"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_load_session_refuses_a_symlink(tmp_path):
    real = tmp_path / "elsewhere.json"
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}), path=real)
    link = tmp_path / "session.json"
    link.symlink_to(real)

    with pytest.raises(auth.SessionMalformed):
        auth.load_session(path=link)


@pytest.mark.parametrize(
    "cookies",
    [
        {"JSESSIONID": "abc\ndef"},
        {"JSESSIONID": "abc\r\nX: 1"},
        {"JSESSIONID": "abc\0def"},
        {"JSE\nSSIONID": "abc"},
    ],
)
def test_parse_payload_rejects_control_characters(cookies):
    raw_header = "; ".join(f"{name}={value}" for name, value in cookies.items())

    with pytest.raises(auth.SessionMalformed):
        auth.parse_session_payload(raw_header)
    with pytest.raises(auth.SessionMalformed):
        auth.parse_session_payload(json.dumps({"cookies": cookies}))


def test_load_session_rejects_control_characters(tmp_path):
    target = tmp_path / "session.json"
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}), path=target)
    target.write_text(json.dumps({"cookies": {"JSESSIONID": "abc\n" + SECRET}}), encoding="utf-8")
    os.chmod(target, 0o600)

    with pytest.raises(auth.SessionMalformed) as info:
        auth.load_session(path=target)

    assert SECRET not in str(info.value)


def test_load_session_roundtrip(tmp_path):
    target = tmp_path / "session.json"
    original = auth.Session(
        cookies={"JSESSIONID": SECRET}, user_agent="UA/1", captured_at=CAPTURED_AT
    )

    auth.save_session(original, path=target)
    loaded = auth.load_session(path=target)

    assert loaded == original


def test_load_session_refuses_loose_permissions(tmp_path):
    target = tmp_path / "session.json"
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}), path=target)
    os.chmod(target, 0o644)

    with pytest.raises(config.ConfigError) as info:
        auth.load_session(path=target)

    assert "chmod 600" in str(info.value)
    assert SECRET not in str(info.value)


def test_load_session_reports_missing_file(tmp_path):
    with pytest.raises(auth.SessionMissing):
        auth.load_session(path=tmp_path / "session.json")


def test_validate_session_accepts_200_and_sends_cookies_and_user_agent():
    calls = []
    session = auth.Session(cookies={"JSESSIONID": SECRET}, user_agent="UA/1")

    result = auth.validate_session(session, fetcher=make_fetcher(make_response(200), calls=calls))

    assert result.status == auth.STATUS_VALID
    assert calls[0]["url"] == "https://oficinavirtual.canaldeisabelsegunda.es/group/ovir/consumo"
    assert calls[0]["cookies"] == {"JSESSIONID": SECRET}
    assert calls[0]["headers"]["User-Agent"] == "UA/1"
    assert calls[0]["follow_redirects"] is False


def test_validate_session_rejects_a_200_that_serves_the_login_page():
    from cyii import portal

    body = ("<html><form id='%s'></form></html>" % portal.LOGIN_PORTLET).encode("utf-8")
    response = Response(status=200, url="https://example.invalid", headers={}, body=body)
    session = auth.Session(cookies={"JSESSIONID": SECRET})

    result = auth.validate_session(session, fetcher=make_fetcher(response))

    assert result.status == auth.STATUS_EXPIRED
    assert SECRET not in result.detail


def test_validate_session_reports_expired_on_login_redirect():
    session = auth.Session(cookies={"JSESSIONID": SECRET})

    result = auth.validate_session(
        session, fetcher=make_fetcher(make_response(302, LOGIN_REDIRECT))
    )

    assert result.status == auth.STATUS_EXPIRED
    assert result.http_status == 302
    assert SECRET not in result.detail


def test_validate_session_reports_blocked_on_rate_limit():
    result = auth.validate_session(
        auth.Session(cookies={"JSESSIONID": SECRET}), fetcher=make_fetcher(make_response(429))
    )

    assert result.status == auth.STATUS_BLOCKED
    assert result.http_status == 429


def test_validate_session_reports_error_when_network_fails():
    result = auth.validate_session(
        auth.Session(cookies={"JSESSIONID": SECRET}),
        fetcher=make_fetcher(error=HttpError("connection reset")),
    )

    assert result.status == auth.STATUS_ERROR
    assert result.http_status == 0


def test_validate_session_does_not_echo_exception_text():
    def explode(*args, **kwargs):
        raise ValueError(f"Invalid header value {SECRET}")

    result = auth.validate_session(
        auth.Session(cookies={"JSESSIONID": SECRET}), fetcher=explode
    )

    assert result.status == auth.STATUS_ERROR
    assert SECRET not in result.detail


def test_cli_auth_status_reports_valid_session(monkeypatch, tmp_path, capsys):
    point_session_at(monkeypatch, tmp_path)
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}, captured_at=CAPTURED_AT))
    monkeypatch.setattr(auth, "fetch", make_fetcher(make_response(200)))

    code = cli.main(["auth", "status"])

    captured = capsys.readouterr()
    assert code == cli.EXIT_OK
    assert "válida" in captured.out
    assert CAPTURED_AT in captured.out
    assert SECRET not in captured.out + captured.err


def test_cli_auth_status_quiet_prints_nothing_when_valid(monkeypatch, tmp_path, capsys):
    point_session_at(monkeypatch, tmp_path)
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}, captured_at=CAPTURED_AT))
    monkeypatch.setattr(auth, "fetch", make_fetcher(make_response(200)))

    code = cli.main(["auth", "status", "--quiet"])

    captured = capsys.readouterr()
    assert code == cli.EXIT_OK
    assert captured.out == ""
    assert captured.err == ""


def test_cli_auth_status_quiet_still_reports_expiry(monkeypatch, tmp_path, capsys):
    point_session_at(monkeypatch, tmp_path)
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}))
    monkeypatch.setattr(auth, "fetch", make_fetcher(make_response(302, LOGIN_REDIRECT)))

    code = cli.main(["auth", "status", "--quiet"])

    assert code == cli.EXIT_SESSION
    assert "caducada" in capsys.readouterr().err


def test_cli_auth_status_reports_expired_session(monkeypatch, tmp_path, capsys):
    point_session_at(monkeypatch, tmp_path)
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}))
    monkeypatch.setattr(auth, "fetch", make_fetcher(make_response(302, LOGIN_REDIRECT)))

    code = cli.main(["auth", "status"])

    captured = capsys.readouterr()
    assert code == cli.EXIT_SESSION
    assert "caducada" in captured.err
    assert SECRET not in captured.out + captured.err


def test_cli_auth_status_without_session_file(monkeypatch, tmp_path, capsys):
    point_session_at(monkeypatch, tmp_path)

    code = cli.main(["auth", "status"])

    assert code == cli.EXIT_SESSION
    assert "auth set" in capsys.readouterr().err


def test_cli_auth_status_refuses_loose_permissions(monkeypatch, tmp_path, capsys):
    target = point_session_at(monkeypatch, tmp_path)
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}))
    os.chmod(target, 0o640)

    code = cli.main(["auth", "status"])

    assert code == cli.EXIT_ERROR
    assert "chmod 600" in capsys.readouterr().err


def test_cli_auth_set_stores_valid_cookie(monkeypatch, tmp_path, capsys):
    target = point_session_at(monkeypatch, tmp_path)
    monkeypatch.setattr(auth, "fetch", make_fetcher(make_response(200)))
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"JSESSIONID={SECRET}; LB=node1\n"))

    code = cli.main(["auth", "set"])

    captured = capsys.readouterr()
    assert code == cli.EXIT_OK
    assert str(target) in captured.out
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert auth.load_session().cookies == {"JSESSIONID": SECRET, "LB": "node1"}
    assert SECRET not in captured.out + captured.err


def test_cli_auth_set_rejects_expired_cookie_and_writes_nothing(
    monkeypatch, tmp_path, capsys
):
    target = point_session_at(monkeypatch, tmp_path)
    monkeypatch.setattr(auth, "fetch", make_fetcher(make_response(302, LOGIN_REDIRECT)))
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"JSESSIONID={SECRET}"))

    code = cli.main(["auth", "set"])

    captured = capsys.readouterr()
    assert code == cli.EXIT_SESSION
    assert not target.exists()
    assert "no se ha guardado nada" in captured.err
    assert SECRET not in captured.out + captured.err


def test_cli_auth_set_rejects_unparsable_input(monkeypatch, tmp_path, capsys):
    point_session_at(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO("   "))

    code = cli.main(["auth", "set"])

    assert code == cli.EXIT_USAGE
    assert "entrada no reconocida" in capsys.readouterr().err


def test_cli_auth_set_requires_piped_stdin(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", FakeTTY())

    code = cli.main(["auth", "set"])

    assert code == cli.EXIT_USAGE
    assert "pbpaste" in capsys.readouterr().err


def test_cli_auth_set_never_prints_a_multiline_cookie(monkeypatch, tmp_path, capsys):
    target = point_session_at(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"JSESSIONID={SECRET}\nsegunda-linea\n"))

    code = cli.main(["auth", "set"])

    captured = capsys.readouterr()
    assert code == cli.EXIT_USAGE
    assert not target.exists()
    assert SECRET not in captured.out + captured.err


def test_cli_never_leaks_an_unexpected_exception_text(monkeypatch, tmp_path, capsys):
    point_session_at(monkeypatch, tmp_path)
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}))

    def explode(*args, **kwargs):
        raise ValueError(f"boom {SECRET}")

    monkeypatch.setattr(auth, "validate_session", explode)

    code = cli.main(["auth", "status"])

    captured = capsys.readouterr()
    assert code == cli.EXIT_ERROR
    assert "ValueError" in captured.err
    assert SECRET not in captured.out + captured.err


def test_cli_without_command_reports_usage(capsys):
    assert cli.main([]) == cli.EXIT_USAGE
    assert "auth" in capsys.readouterr().err


def test_validate_session_retries_once_before_declaring_the_session_dead():
    responses = [make_response(302, LOGIN_REDIRECT), make_response(200)]
    calls = []

    def fetcher(url, **kwargs):
        calls.append(url)
        return responses.pop(0)

    result = auth.validate_session(
        auth.Session(cookies={"JSESSIONID": SECRET}), fetcher=fetcher, retry_delay=0.01
    )

    assert result.status == auth.STATUS_VALID
    assert len(calls) == 2


def test_validate_session_gives_up_after_one_retry():
    calls = []

    def fetcher(url, **kwargs):
        calls.append(url)
        return make_response(302, LOGIN_REDIRECT)

    result = auth.validate_session(
        auth.Session(cookies={"JSESSIONID": SECRET}), fetcher=fetcher, retry_delay=0.01
    )

    assert result.status == auth.STATUS_EXPIRED
    assert len(calls) == 2


@pytest.mark.live
def test_auth_set_rejects_invented_cookie_live(monkeypatch, tmp_path, capsys):
    """Real network, no session needed: the portal redirects to its login page."""
    target = point_session_at(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO("JSESSIONID=inventada-no-existe"))

    code = cli.main(["auth", "set"])

    assert code == cli.EXIT_SESSION
    assert not target.exists()


@pytest.mark.live
def test_stored_session_is_accepted_live():
    try:
        session = auth.load_session()
    except (auth.SessionMissing, auth.SessionMalformed, config.ConfigError):
        pytest.skip("no stored session to validate")

    assert auth.validate_session(session).status == auth.STATUS_VALID
