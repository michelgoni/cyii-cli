"""Tests for the launchd job and the documentation that ships with it."""

from __future__ import annotations

import plistlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PLIST = REPO_ROOT / "launchd" / "local.cyii.sync.plist"
KEEPALIVE = REPO_ROOT / "launchd" / "local.cyii.keepalive.plist"
README = REPO_ROOT / "README.md"


def _job():
    with PLIST.open("rb") as stream:
        return plistlib.load(stream)


def test_launchd_job_has_the_expected_shape():
    job = _job()

    assert job["Label"] == "local.cyii.sync"
    assert job["ProgramArguments"] == ["__CYII_REPO__/bin/cyii", "sync", "--quiet"]
    assert job["StartCalendarInterval"] == {"Hour": 9, "Minute": 17}
    assert job["StandardOutPath"] == "__CYII_HOME__/cyii-data/sync.log"
    assert job["StandardErrorPath"] == "__CYII_HOME__/cyii-data/sync.err"


def test_launchd_paths_are_placeholders_not_personal_paths():
    job = _job()
    paths = [
        job["ProgramArguments"][0],
        job["StandardOutPath"],
        job["StandardErrorPath"],
    ]

    for path in paths:
        assert path.startswith("__CYII_"), path
    assert "/Users/" not in PLIST.read_text(encoding="utf-8")
    assert "~/" not in PLIST.read_text(encoding="utf-8")


def test_keepalive_job_pings_the_session_every_ten_minutes():
    with KEEPALIVE.open("rb") as stream:
        job = plistlib.load(stream)

    assert job["Label"] == "local.cyii.keepalive"
    assert job["ProgramArguments"] == [
        "__CYII_REPO__/bin/cyii",
        "auth",
        "status",
        "--quiet",
    ]
    assert job["StartInterval"] == 600
    assert job["StandardOutPath"] == "__CYII_HOME__/cyii-data/keepalive.log"
    assert job["StandardErrorPath"] == "__CYII_HOME__/cyii-data/keepalive.err"


def test_keepalive_paths_are_placeholders_not_personal_paths():
    text = KEEPALIVE.read_text(encoding="utf-8")

    assert "/Users/" not in text
    assert "~/" not in text


def test_readme_documents_installing_and_removing_the_job():
    text = README.read_text(encoding="utf-8")

    assert "__CYII_REPO__" in text
    assert "__CYII_HOME__" in text
    assert "launchctl bootstrap gui/$(id -u)" in text
    assert "launchctl bootout gui/$(id -u)/local.cyii.sync" in text
    assert "no instala" in text.lower()


def test_readme_lists_every_exit_code():
    text = README.read_text(encoding="utf-8")

    for code in range(6):
        assert "`%d`" % code in text


def test_readme_documents_the_cookie_capture():
    text = README.read_text(encoding="utf-8")

    assert "pbpaste | bin/cyii auth set" in text
    assert "auth status" in text
