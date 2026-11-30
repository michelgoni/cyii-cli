"""Tests for ``cyii instruct``, the machine map an agent reads before using the CLI.

The map is generated from ``build_parser()`` so it cannot drift from ``--help``.
"""

from __future__ import annotations

import argparse
import json

from cyii import auth, cli, config, contract

SECRET = "s3cr3t-jsession-value"


def _leaves(parser, prefix=""):
    """Every runnable command the parser knows, walked independently of cli.py."""
    names = []
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        for name, subparser in action.choices.items():
            path = (prefix + " " + name).strip()
            if subparser.get_default("func") is None:
                names.extend(_leaves(subparser, path))
            else:
                names.append(path)
    return names


def _instruct(capsys, argv=("instruct",)):
    code = cli.main(list(argv))
    return code, json.loads(capsys.readouterr().out)


def test_instruct_lists_every_command_the_parser_knows(capsys):
    code, payload = _instruct(capsys)

    listed = [entry["name"] for entry in payload["data"]["commands"]]
    assert code == cli.EXIT_OK
    assert listed == _leaves(cli.build_parser())


def test_instruct_describes_the_options_of_a_command(capsys):
    _, payload = _instruct(capsys)

    commands = {entry["name"]: entry for entry in payload["data"]["commands"]}
    flags = [option["flag"] for option in commands["sync"]["options"]]
    assert "--days" in flags
    assert "--json" not in flags


def test_instruct_is_json_without_asking_for_it(capsys):
    code = cli.main(["instruct"])
    out = capsys.readouterr().out

    assert code == cli.EXIT_OK
    assert json.loads(out)["ok"] is True


def test_instruct_documents_the_whole_error_taxonomy(capsys):
    _, payload = _instruct(capsys)

    types = {entry["type"] for entry in payload["data"]["error_types"]}
    assert types == set(contract.DEFAULTS)
    retryable = {
        entry["type"]: entry["retryable"] for entry in payload["data"]["error_types"]
    }
    assert retryable[contract.RATE_LIMITED] is True
    assert retryable[contract.SESSION_EXPIRED] is False


def test_instruct_documents_the_flows_and_the_cookie_rule(capsys):
    _, payload = _instruct(capsys)

    flows = " ".join(payload["data"]["flows"])
    rules = " ".join(payload["data"]["rules"])
    assert "auth set" in flows
    assert "sync" in flows
    assert "cookie" in rules
    assert "chat" in rules


def test_instruct_needs_no_session_and_no_archive(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "session_path", lambda: tmp_path / "none.json")
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "none.db")

    code, payload = _instruct(capsys)

    assert code == cli.EXIT_OK
    assert payload["ok"] is True


def test_instruct_never_prints_the_stored_cookie(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "session_path", lambda: tmp_path / "session.json")
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}))

    code = cli.main(["instruct"])
    captured = capsys.readouterr()

    assert code == cli.EXIT_OK
    assert SECRET not in captured.out + captured.err
