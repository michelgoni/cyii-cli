#!/usr/bin/env python3
"""Bump the version everywhere it is written, in one command.

The source of truth is ``cyii/__init__.py``; ``pyproject.toml`` reads it from
there. The documentation still has to show a concrete tag, because a reader
must be able to copy the install line, so this script rewrites those mentions
instead of leaving them to memory.

Usage::

    python3 scripts/release.py 0.6.0            # rewrite and run the tests
    python3 scripts/release.py 0.6.0 --dry-run  # show what would change
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "cyii" / "__init__.py"
DOCS = (ROOT / "README.md", ROOT / "AGENTS.md")

INIT_LINE = re.compile(r'^__version__ = "(?P<version>[^"]+)"$', re.MULTILINE)


def current_version() -> str:
    match = INIT_LINE.search(INIT.read_text(encoding="utf-8"))
    if match is None:
        raise SystemExit("no __version__ line in %s" % INIT)
    return match.group("version")


def rewrite(text: str, old: str, new: str) -> str:
    """Every mention of ``old`` as a version, in both forms the docs use."""
    text = text.replace("@v%s" % old, "@v%s" % new)
    text = re.sub(r"\bcyii %s\b" % re.escape(old), "cyii %s" % new, text)
    return text


def needs_change(path: Path, old: str) -> bool:
    """Whether ``path`` still mentions ``old`` as a version."""
    text = path.read_text(encoding="utf-8")
    if path is INIT:
        return '__version__ = "%s"' % old in text
    return rewrite(text, old, "\x00next") != text


def targets(old: str) -> list:
    """Files that still mention the old version."""
    return [path for path in (INIT,) + DOCS if needs_change(path, old)]


def main() -> int:
    parser = argparse.ArgumentParser(description="Bump the version in every file.")
    parser.add_argument("version", help="new version, e.g. 0.6.0")
    parser.add_argument("--dry-run", action="store_true", help="show the changes only")
    parser.add_argument("--no-tests", action="store_true", help="skip the test run")
    args = parser.parse_args()

    old = current_version()
    if args.version == old:
        print("la versión ya es %s" % old)
        return 0

    paths = targets(old)
    if not paths:
        raise SystemExit("no encontré menciones de %s" % old)

    for path in paths:
        text = path.read_text(encoding="utf-8")
        if path is INIT:
            updated = INIT_LINE.sub('__version__ = "%s"' % args.version, text, count=1)
        else:
            updated = rewrite(text, old, args.version)
        print("%s %s" % ("cambiaría" if args.dry_run else "cambiado", path.relative_to(ROOT)))
        if not args.dry_run:
            path.write_text(updated, encoding="utf-8")

    if args.dry_run:
        return 0

    if not args.no_tests:
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"], cwd=str(ROOT)
        )
        if done.returncode != 0:
            print("los tests fallan: revisa antes de commitear")
            return done.returncode

    print("versión %s lista; recuerda el tag: git tag -a v%s" % (args.version, args.version))
    return 0


if __name__ == "__main__":
    sys.exit(main())
