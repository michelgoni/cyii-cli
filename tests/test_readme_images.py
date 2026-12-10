"""Every image the README shows has to exist, and none of them can be a real one.

A broken image is a small thing until it is the first thing a reader sees, and a
screenshot with real consumption would be worse than no screenshot: it is
personal data in a public repo. Both are cheap to pin.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
IMAGE = re.compile(r"!\[[^\]]*\]\((?P<path>docs/[^)]+)\)")


def test_every_image_referenced_by_the_readme_exists():
    text = README.read_text(encoding="utf-8")
    paths = [match.group("path") for match in IMAGE.finditer(text)]

    assert paths, "el README no enseña ninguna imagen"
    for relative in paths:
        path = ROOT / relative
        assert path.is_file(), "falta %s" % relative
        assert path.stat().st_size > 5_000, "%s parece vacía" % relative


def test_screenshots_use_the_invented_archive():
    text = README.read_text(encoding="utf-8")
    section = text.split("## Recorrido completo", 1)[-1].split("## Comandos", 1)[0]

    assert "scripts/demo_home.py" in section
    assert "inventado" in section
