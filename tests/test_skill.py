"""Tests for SKILL.md, the discovery gate an agent reads to know cyii exists.

The skill must not drift from the CLI: every command it mentions has to exist in
``build_parser()``, and it must point at ``cyii instruct --json`` as the map.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from cyii import cli

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL = REPO_ROOT / "SKILL.md"


def _frontmatter(text):
    """Read the tiny YAML subset the skill uses, without adding a dependency."""
    assert text.startswith("---\n")
    _, _, rest = text.partition("---\n")
    header, _, body = rest.partition("\n---\n")
    fields = {}
    for line in header.splitlines():
        key, separator, value = line.partition(":")
        assert separator, line
        fields[key.strip()] = value.strip()
    return fields, body


def _top_level_commands(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def test_skill_has_a_name_and_a_triggering_description():
    fields, _ = _frontmatter(SKILL.read_text(encoding="utf-8"))

    assert fields["name"] == "cyii"
    assert len(fields["description"]) > 60
    assert "Canal de Isabel II" in fields["description"]


def test_skill_only_mentions_commands_the_parser_knows():
    _, body = _frontmatter(SKILL.read_text(encoding="utf-8"))

    mentioned = set(re.findall(r"\bcyii ([a-z]+)", body))
    assert mentioned
    assert mentioned <= _top_level_commands(cli.build_parser())


def test_skill_points_to_instruct_as_the_map():
    text = SKILL.read_text(encoding="utf-8")

    assert "cyii instruct --json" in text


def test_skill_forbids_pasting_the_cookie_in_chat():
    text = SKILL.read_text(encoding="utf-8").lower()

    assert "cookie" in text
    assert "chat" in text


def test_the_skill_is_discoverable_from_the_project():
    discoverable = REPO_ROOT / ".agents" / "skills" / "cyii" / "SKILL.md"

    assert discoverable.exists()
    assert discoverable.resolve() == SKILL.resolve()


def test_readme_states_the_read_only_promise_affirmatively():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    assert "no es de solo lectura" not in readme
    assert "es de solo lectura" in readme


def test_readme_mentions_the_skill_and_instruct():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    assert "SKILL.md" in readme
    assert "cyii instruct" in readme


def test_skill_documents_every_error_type():
    from cyii import contract

    text = SKILL.read_text(encoding="utf-8")

    for entry in contract.error_types():
        assert "`%s`" % entry["type"] in text, "la skill no menciona %s" % entry["type"]


def test_skill_states_the_measured_session_cap():
    text = SKILL.read_text(encoding="utf-8")

    assert "45-50" in text
    assert "la mantiene viva" not in text


def test_the_tool_schema_lists_only_real_commands():
    import json

    schema = json.loads((REPO_ROOT / "docs" / "agent" / "tool.json").read_text(encoding="utf-8"))
    function = schema["function"]
    known = {entry["name"] for entry in cli._walk_commands(cli.build_parser())}
    listed = set(function["parameters"]["properties"]["command"]["enum"])

    assert function["name"] == "cyii"
    assert function["parameters"]["required"] == ["command"]
    assert listed <= known, "el esquema inventa comandos: %s" % (listed - known)
    assert set(schema["x-cyii"]["exit_codes"]) == {"0", "1", "2", "3", "4", "5"}


def test_the_tool_schema_says_what_never_to_do():
    import json

    schema = json.loads((REPO_ROOT / "docs" / "agent" / "tool.json").read_text(encoding="utf-8"))
    never = " ".join(schema["x-cyii"]["never"]).lower()

    assert "cookie" in never
    assert "exit 3" in never
    assert "alias" in never


def test_readme_names_the_agent_frameworks_and_the_tool_schema():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    assert "Hermes" in readme
    assert "OpenClaw" in readme
    assert "docs/agent/tool.json" in readme
