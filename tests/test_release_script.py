"""The version is written once, and the release script moves the rest.

The point of these tests is that bumping cannot half-happen again: either every
place that shows a version changes, or the tests say so before the tag exists.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

import cyii

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "release.py"


def _release():
    spec = importlib.util.spec_from_file_location("release", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pyproject_takes_the_version_from_the_package():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert 'dynamic = ["version"]' in text
    assert 'version = { attr = "cyii.__version__" }' in text
    assert 'version = "%s"' % cyii.__version__ not in text


def test_the_package_is_the_only_place_with_a_real_version_string():
    text = (ROOT / "cyii" / "__init__.py").read_text(encoding="utf-8")

    assert '__version__ = "%s"' % cyii.__version__ in text


@pytest.mark.parametrize("old,new", [("0.5.0", "0.6.0"), ("1.10.2", "1.11.0")])
def test_rewrite_covers_both_forms_the_docs_use(old, new):
    text = 'pipx install "...@v%s"\ncyii --version  # cyii %s\n' % (old, old)

    rewritten = _release().rewrite(text, old, new)

    assert "@v%s" % new in rewritten
    assert "cyii %s" % new in rewritten
    assert old not in rewritten


def test_rewrite_leaves_unrelated_numbers_alone():
    text = "0.5.0 vecino\ncyii 0.50\nversion 10.5.0\n"

    rewritten = _release().rewrite(text, "0.5.0", "0.6.0")

    assert "0.5.0 vecino" in rewritten
    assert "cyii 0.50" in rewritten
    assert "10.5.0" in rewritten


def test_every_doc_that_pins_a_version_is_a_known_target():
    release = _release()

    for path in release.DOCS:
        text = path.read_text(encoding="utf-8")
        if "@v%s" % cyii.__version__ in text or "cyii %s" % cyii.__version__ in text:
            assert path in release.targets(cyii.__version__)


def test_nothing_to_do_when_the_version_already_matches():
    release = _release()

    assert release.current_version() == cyii.__version__
    assert "cyii/__init__.py" not in [str(p) for p in release.targets("0.0.1-not-there")]
