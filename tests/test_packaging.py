"""Tests for packaging, the bundled certificate and the CI workflow."""

from __future__ import annotations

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


def test_pyproject_ships_the_certificate_as_package_data():
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert "[tool.setuptools.package-data]" in text
    assert '"cyii.certs" = ["*.pem"]' in text


def test_cli_version_prints_the_package_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == "cyii %s" % cyii.__version__


def test_ci_runs_the_offline_suite_on_the_supported_matrix():
    text = WORKFLOW.read_text(encoding="utf-8")

    assert "ubuntu-latest" in text
    assert "ubuntu-22.04" in text
    assert "macos-latest" in text
    assert '"3.9"' in text
    assert '"3.12"' in text
    assert "python -m pip install pytest" in text
    assert "python -m pytest -q" in text
    assert "secrets." not in text
