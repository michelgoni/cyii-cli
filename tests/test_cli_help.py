"""Tests for the offline documentation the CLI prints itself.

``cyii --help``, every subcommand's ``--help`` and ``cyii guide`` have to explain
what the tool does without opening GitHub, and without leaking anything private.
"""

from __future__ import annotations

import re

import pytest

from cyii import auth, cli, config

COMMANDS = ("auth", "sync", "audit", "leaks", "contract", "debug", "instruct")
SECRET = "s3cr3t-jsession-value"


def help_text(capsys, argv):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv)

    assert exit_info.value.code == cli.EXIT_OK
    return capsys.readouterr().out


def test_root_help_lists_every_command(capsys):
    out = help_text(capsys, ["--help"])

    for command in COMMANDS:
        assert re.search(r"^ +%s\b" % command, out, re.MULTILINE), command


def test_root_help_chains_the_three_examples_in_order(capsys):
    out = help_text(capsys, ["--help"])

    set_at = out.index("pbpaste | cyii auth set")
    sync_at = out.index("cyii sync --days")
    audit_at = out.index("cyii audit")
    assert set_at < sync_at < audit_at


def test_root_help_documents_every_exit_code(capsys):
    out = help_text(capsys, ["--help"])

    for code in range(6):
        assert re.search(r"^\s+%d\s" % code, out, re.MULTILINE), code


def test_every_subcommand_help_starts_with_a_description(capsys):
    for command in COMMANDS:
        out = help_text(capsys, [command, "--help"])

        _, separator, rest = out.partition("\n\n")
        assert separator, command
        description = rest.strip().split("\n\n")[0]
        assert len(description) > 30, command
        assert not description.startswith(("-", "positional", "options")), command


def test_sync_help_explains_what_sync_does(capsys):
    out = help_text(capsys, ["sync", "--help"])

    assert "archiva" in out.lower()
    assert "facturas" in out.lower()


def test_nested_help_explains_the_subcommands(capsys):
    for argv, expected in (
        (["auth", "status", "--help"], "sesión"),
        (["auth", "set", "--help"], "stdin"),
        (["contract", "alias", "--help"], "nombre"),
        (["debug", "dump", "--help"], "HTML"),
        (["audit", "--help"], "factura"),
        (["leaks", "--help"], "nocturno"),
        (["guide", "--help"], "README"),
    ):
        out = help_text(capsys, argv)

        assert expected in out, argv


def test_guide_prints_the_offline_manual(capsys):
    code = cli.main(["guide"])

    out = capsys.readouterr().out
    assert code == cli.EXIT_OK
    assert "auth set" in out
    for command in COMMANDS:
        assert "cyii %s" % command in out, command
    for code_line in ("  0 ", "  1 ", "  2 ", "  3 ", "  4 ", "  5 "):
        assert code_line in out
    assert "cyii-data" in out
    assert "session.json" in out


def test_guide_explains_the_meter_hour_label(capsys):
    code = cli.main(["guide"])

    out = capsys.readouterr().out
    assert code == cli.EXIT_OK
    assert "hora del contador" in out
    assert "21:00" in out and "22:00" in out


def test_guide_explains_portal_gaps(capsys):
    code = cli.main(["guide"])

    out = capsys.readouterr().out
    assert code == cli.EXIT_OK
    assert "Si faltan días" in out
    assert "insufficient" in out


def test_guide_never_prints_the_stored_cookie(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "session_path", lambda: tmp_path / "session.json")
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}))

    code = cli.main(["guide"])

    captured = capsys.readouterr()
    assert code == cli.EXIT_OK
    assert SECRET not in captured.out + captured.err
