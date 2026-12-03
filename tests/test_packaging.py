"""Tests for packaging, the bundled certificate and the CI workflow."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import cyii
from cyii import cli, http

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "tests.yml"


def test_certificate_ships_inside_the_package():
    package_dir = Path(cyii.__file__).resolve().parent

    assert http.CERT_PATH == package_dir / "certs" / "sectigo_ov_r36.pem"
    assert http.CERT_PATH.is_file()


def _declared_packages(text):
    """The packages list, parsed instead of grepped as one literal line.

    The point is to fail when someone drops ``cyii.certs`` from the list: the
    certificate would stay in the checkout and never reach a pipx install.
    """
    section = text.split("[tool.setuptools]", 1)[1]
    section = section.split("[tool.setuptools.package-data]", 1)[0]
    match = re.search(r"packages\s*=\s*\[(.*?)\]", section, re.S)
    assert match, "pyproject.toml has no [tool.setuptools] packages list"
    return {
        item.strip().strip('"').strip("'")
        for item in match.group(1).split(",")
        if item.strip()
    }


def test_pyproject_ships_the_certificate_as_a_package():
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert "cyii" in _declared_packages(text)
    assert "cyii.certs" in _declared_packages(text)
    assert "[tool.setuptools.package-data]" in text
    assert '"cyii.certs" = ["*.pem"]' in text


def test_cli_version_prints_the_package_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == "cyii %s" % cyii.__version__


def _ci_matrix(text):
    """The (os, python) pairs the workflow actually runs.

    Read from the matrix include list, not from loose substrings: a leg that
    never gets a runner is not coverage, and only the pairs tell you that.
    """
    pairs = set(
        re.findall(
            r"- os: (\S+)\s*\n\s*python-version: \"([^\"]+)\"", text
        )
    )
    assert pairs, "no matrix include entries found in the workflow"
    return pairs


def test_ci_runs_the_offline_suite_on_the_supported_matrix():
    text = WORKFLOW.read_text(encoding="utf-8")

    # Python 3.9 is covered on Ubuntu; the macOS arm64 3.9 leg was cancelled
    # without ever acquiring a runner, so it was removed instead of pretending.
    assert _ci_matrix(text) == {
        ("ubuntu-22.04", "3.9"),
        ("ubuntu-latest", "3.12"),
        ("macos-latest", "3.12"),
    }
    assert "python -m pip install pytest" in text
    assert "python -m pytest -q" in text
    assert "secrets." not in text
