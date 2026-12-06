"""Tests for AGENTS.md, the contract an agent reads before touching this repo.

Same rule as SKILL.md and the README: it must not drift from the CLI. A command
it invents or an error type it forgets sends the next agent down a wrong path.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import cyii
from cyii import cli, contract

REPO_ROOT = Path(__file__).resolve().parent.parent
AGENTS = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")


def _top_level_commands(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def test_it_points_at_instruct_and_the_skill():
    assert "cyii instruct --json" in AGENTS
    assert "SKILL.md" in AGENTS
    assert "README" in AGENTS


def test_every_command_it_mentions_exists():
    mentioned = set(re.findall(r"\bcyii ([a-z]+)", AGENTS))

    assert mentioned
    assert mentioned <= _top_level_commands(cli.build_parser())


def test_it_pins_the_install_to_the_current_version():
    assert "pipx install" in AGENTS
    assert "@v%s" % cyii.__version__ in AGENTS
    assert "cyii %s" % cyii.__version__ in AGENTS


def test_it_documents_every_error_type_and_exit_code():
    for error_type in contract.DEFAULTS:
        assert error_type in AGENTS, error_type
    for code in ("| 1 |", "| 2 |", "| 3 |", "| 4 |", "| 5 |"):
        assert code in AGENTS, code


def test_it_keeps_the_session_and_privacy_rules():
    lowered = AGENTS.lower()

    assert "auth grab" in AGENTS
    assert "auth status --quiet" in AGENTS
    assert "nunca" in lowered and "cookie" in lowered and "chat" in lowered
    assert "same-origin" in AGENTS
