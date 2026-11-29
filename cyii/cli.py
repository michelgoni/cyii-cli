"""Command line interface: argument parsing, subcommands and exit codes."""

from __future__ import annotations

import sys
from typing import List, Optional


def main(argv: Optional[List[str]] = None) -> int:
    """Entry point. Subcommands are added in later tasks."""
    del argv
    print("cyii: no commands implemented yet", file=sys.stderr)
    return 2
