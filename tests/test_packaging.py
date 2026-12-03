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
    """The matrix include entries, as dicts, instead of loose substrings.

    A leg that never gets a runner is not coverage, and only the entries show
    that, so the test reads the real list and pins what each one runs.
    """
    section = text.split("matrix:", 1)[1].split("steps:", 1)[0]
    entries = []
    current = None
    for raw in section.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("- "):
            current = {}
            entries.append(current)
            line = line[2:]
        if current is None or ":" not in line:
            continue
        key, _, value = line.partition(":")
        current[key.strip()] = value.strip().strip('"')
    assert entries, "no matrix include entries found in the workflow"
    return entries


def test_ci_gates_pushes_on_linux_and_runs_macos_on_demand():
    text = WORKFLOW.read_text(encoding="utf-8")
    entries = _ci_matrix(text)

    pairs = {(entry["os"], entry["python-version"]) for entry in entries}
    assert pairs == {
        ("ubuntu-22.04", "3.9"),
        ("ubuntu-latest", "3.12"),
    }

    # GitHub's macOS pool cancelled these jobs without ever assigning a
    # runner: fifteen minutes, twice in a row, no log. It cannot be fixed from
    # the workflow, and matrix is not available in a job-level if, so macOS is
    # a separate job that only runs on demand.
    assert text.count("runs-on: macos-latest") == 1
    assert "if: github.event_name == 'workflow_dispatch'" in text
    assert 'python-version: "3.12"' in text

    assert "python -m pip install pytest" in text
    assert "python -m pytest -q" in text
    assert "secrets." not in text
