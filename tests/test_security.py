"""Tests for SECURITY.md: the security model and how to report a flaw.

The policy makes claims that other people rely on (private reporting channel,
file modes, read-only promise). If the document or the link disappears, these
tests say so before a reporter finds a dead end.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECURITY = (ROOT / "SECURITY.md").read_text(encoding="utf-8")


def test_security_doc_explains_how_to_report_privately():
    assert "GitHub Security Advisory" in SECURITY
    assert "issue público" in SECURITY


def test_security_doc_states_the_storage_modes_and_the_read_only_promise():
    assert "0600" in SECURITY
    assert "0700" in SECURITY
    assert "solo lectura" in SECURITY.lower()
    assert "45-50" in SECURITY


def test_security_doc_covers_the_mcp_server_and_cdp_risk():
    assert "`cyii mcp`" in SECURITY
    assert "remote-debugging-port" in SECURITY


def test_readme_points_to_the_security_doc():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert "SECURITY.md" in readme
