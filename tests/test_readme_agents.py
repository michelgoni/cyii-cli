"""Tests for the README section written for agents.

The agent-facing part of the README is a contract: if it mentions a command that
does not exist, a version that is not the packaged one, or forgets an error type,
an agent will act on a lie. These tests keep it honest the same way
``test_skill.py`` does for SKILL.md.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import cyii
from cyii import cli, contract

REPO_ROOT = Path(__file__).resolve().parent.parent
README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
HEADING = "## Uso desde un agente"
SECTION = README.split(HEADING, 1)[1].split("## Códigos de salida", 1)[0]


def _top_level_commands(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def test_the_agent_section_exists_and_is_self_contained():
    assert HEADING in README
    assert "instruct --json" in SECTION
    assert "SKILL.md" in SECTION
    assert "AGENTS.md" in SECTION


def test_it_pins_an_install_of_the_current_version():
    assert "pipx install" in SECTION
    assert "@v%s" % cyii.__version__ in SECTION
    assert "cyii %s" % cyii.__version__ in SECTION


def test_every_command_it_mentions_exists():
    mentioned = set(re.findall(r"\bcyii ([a-z]+)", SECTION))

    assert mentioned
    assert mentioned <= _top_level_commands(cli.build_parser())


def test_it_documents_every_error_type_the_cli_can_return():
    for error_type in contract.DEFAULTS:
        assert error_type in SECTION, error_type


def test_it_documents_the_exit_codes_that_need_a_decision():
    for code in ("| 1 |", "| 2 |", "| 3 |", "| 4 |", "| 5 |"):
        assert code in SECTION, code


def test_it_forbids_pasting_the_cookie_in_chat():
    lowered = SECTION.lower()

    assert "nunca" in lowered
    assert "cookie" in lowered
    assert "chat" in lowered


def test_it_points_at_the_offline_commands_and_the_human_step():
    assert "auth grab" in SECTION
    assert "auth set" in SECTION
    assert "auth status --quiet" in SECTION
    assert "same-origin" in SECTION


def test_it_warns_that_ok_true_is_not_complete_data():
    assert "complete: false" in SECTION or "complete:false" in SECTION
    assert "insufficient" in SECTION
