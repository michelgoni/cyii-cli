"""Tests for the machine-readable JSON contract.

Every command, when given ``--json``, must leave exactly one JSON object on
stdout -- success or failure -- and the error taxonomy has to let an agent tell
apart failures that share an exit code.
"""

from __future__ import annotations

import json

from cyii import auth, cli, config, contract

SECRET = "s3cr3t-jsession-value"


def _run(capsys, argv):
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_every_exit_code_has_a_type_and_a_retry_policy():
    expected = {
        1: (contract.INTERNAL, False),
        2: (contract.USAGE, False),
        3: (contract.SESSION_EXPIRED, False),
        4: (contract.UNEXPECTED_FORMAT, False),
        5: (contract.RATE_LIMITED, True),
    }

    for exit_code, (error_type, retryable) in expected.items():
        payload = contract.failure(contract.type_for_exit(exit_code), "boom")
        assert payload["error"]["type"] == error_type
        assert payload["error"]["retryable"] is retryable


def test_only_the_rate_limit_is_retryable():
    for error_type, (retryable, _) in contract.DEFAULTS.items():
        assert retryable is (error_type == contract.RATE_LIMITED), error_type


def test_the_session_expired_error_tells_the_human_what_to_do():
    error = contract.failure(contract.SESSION_EXPIRED, "caducada")["error"]

    assert error["retryable"] is False
    assert "cyii auth set" in error["human_fix"]


def test_missing_archive_is_no_data_not_a_generic_error(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "missing.db")

    code, out, _ = _run(capsys, ["audit", "--json"])

    payload = json.loads(out)
    assert code == cli.EXIT_ERROR
    assert payload["ok"] is False
    assert payload["error"]["type"] == contract.NO_DATA
    assert "cyii sync primero" in payload["error"]["human_fix"]


def test_expired_session_is_typed_and_not_retryable(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "session_path", lambda: tmp_path / "session.json")
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "cyii.db")

    code, out, _ = _run(capsys, ["sync", "--json"])

    payload = json.loads(out)
    assert code == cli.EXIT_SESSION
    assert payload["error"]["type"] == contract.SESSION_EXPIRED
    assert payload["error"]["retryable"] is False


def test_json_works_before_and_after_the_subcommand(capsys):
    _, before, _ = _run(capsys, ["--json", "guide"])
    _, after, _ = _run(capsys, ["guide", "--json"])

    assert json.loads(before) == json.loads(after)


def test_success_envelope_wraps_the_payload(capsys):
    code, out, _ = _run(capsys, ["--json", "guide"])

    payload = json.loads(out)
    assert code == cli.EXIT_OK
    assert payload["ok"] is True
    assert "auth set" in payload["data"]["guide"]


def test_stdout_carries_one_object_and_nothing_else(capsys):
    _, out, _ = _run(capsys, ["guide", "--json"])

    assert len(out.strip().splitlines()) == 1
    assert json.loads(out)["ok"] is True


def test_a_failed_command_never_exits_zero(capsys):
    code, out, _ = _run(capsys, ["--json", "leaks", "--days", "2"])

    payload = json.loads(out)
    assert code == cli.EXIT_USAGE
    assert payload["ok"] is False
    assert payload["error"]["type"] == contract.USAGE


def test_usage_without_a_command_is_reported_as_json(capsys):
    code, out, _ = _run(capsys, ["--json"])

    payload = json.loads(out)
    assert code == cli.EXIT_USAGE
    assert payload["error"]["type"] == contract.USAGE


def test_json_never_prints_the_stored_cookie(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "session_path", lambda: tmp_path / "session.json")
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}))

    _, out, err = _run(capsys, ["guide", "--json"])

    assert SECRET not in out + err
