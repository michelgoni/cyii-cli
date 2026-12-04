"""Tests for the machine-readable JSON contract.

Every command, when given ``--json``, must leave exactly one JSON object on
stdout -- success or failure -- and the error taxonomy has to let an agent tell
apart failures that share an exit code.
"""

from __future__ import annotations

import json

import pytest

from cyii import auth, cli, config, contract, store
from cyii.consumption import ParseError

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


def test_json_keeps_the_envelope_when_argparse_rejects_the_arguments(capsys):
    cases = [
        ["--json", "bogus"],
        ["--json", "debug", "dump"],
        ["--json", "leaks", "--days", "abc"],
    ]

    for argv in cases:
        with pytest.raises(SystemExit) as exit_info:
            cli.main(argv)
        captured = capsys.readouterr()

        assert exit_info.value.code == cli.EXIT_USAGE, argv
        payload = json.loads(captured.out)
        assert payload["ok"] is False
        assert payload["error"]["type"] == contract.USAGE
        assert captured.err.strip()


def test_audit_on_an_empty_archive_is_no_data(monkeypatch, tmp_path, capsys):
    store.connect(tmp_path / "cyii.db").close()
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "cyii.db")

    code, out, _ = _run(capsys, ["audit", "--json"])

    payload = json.loads(out)
    assert code == cli.EXIT_ERROR
    assert payload["ok"] is False
    assert payload["error"]["type"] == contract.NO_DATA


def test_audit_with_an_unknown_contract_is_a_usage_error(monkeypatch, tmp_path, capsys):
    conn = store.connect(tmp_path / "cyii.db")
    store.upsert_contract(conn, "111111111")
    store.upsert_invoices(
        conn,
        [
            {
                "id": "A1",
                "contract_id": "111111111",
                "period_start": "2027-01-01",
                "period_end": "2027-01-10",
                "issued_on": "2027-01-10",
                "amount_eur": 1.0,
                "m3": 1.0,
                "estimated_read": 0,
            }
        ],
    )
    conn.close()
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "cyii.db")

    code, out, _ = _run(capsys, ["audit", "--contract", "nope", "--json"])

    payload = json.loads(out)
    assert code == cli.EXIT_USAGE
    assert payload["error"]["type"] == contract.USAGE


def test_leaks_emits_the_envelope_even_without_json(monkeypatch, tmp_path, capsys):
    store.connect(tmp_path / "cyii.db").close()
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "cyii.db")

    code = cli.main(["leaks"])
    captured = capsys.readouterr()

    payload = json.loads(captured.out)
    assert code == cli.EXIT_ERROR
    assert payload["error"]["type"] == contract.NO_DATA


def test_leaks_rejects_an_absurd_number_of_days_as_usage(monkeypatch, tmp_path, capsys):
    conn = store.connect(tmp_path / "cyii.db")
    store.upsert_contract(conn, "111111111")
    conn.close()
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "cyii.db")

    code, out, _ = _run(capsys, ["leaks", "--days", str(10 ** 20), "--json"])

    payload = json.loads(out)
    assert code == cli.EXIT_USAGE
    assert payload["error"]["type"] == contract.USAGE


def test_sync_reports_a_broken_csv_as_unexpected_format(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "cyii.db")
    monkeypatch.setattr(
        auth, "load_session", lambda *a, **k: auth.Session(cookies={"JSESSIONID": "x"})
    )
    monkeypatch.setattr(cli, "Transport", lambda *a, **k: object())

    def boom(*args, **kwargs):
        raise ParseError("required column 'Frecuencia' missing from the CSV header")

    monkeypatch.setattr(cli.sync, "run_sync", boom)

    code, out, _ = _run(capsys, ["sync", "--days", "2", "--json"])

    payload = json.loads(out)
    assert code == cli.EXIT_FORMAT
    assert payload["error"]["type"] == contract.UNEXPECTED_FORMAT
    assert "Frecuencia" in payload["error"]["message"]


def test_json_version_is_an_envelope(capsys):
    # An agent that asks for the version with --json must get JSON, not prose.
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--json", "--version"])
    captured = capsys.readouterr()

    assert exit_info.value.code == 0
    payload = json.loads(captured.out)
    assert payload["ok"] is True
    assert payload["data"]["version"]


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
