"""The offline smoke script has to keep passing.

It guards the states a real user can hit -- no archive, corrupt archive, alias
round trip -- so a regression there fails the suite instead of the person.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SMOKE = REPO_ROOT / "scripts" / "smoke.py"


def test_smoke_script_reports_no_failures():
    completed = subprocess.run(
        [sys.executable, str(SMOKE)],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "0 fallos" in completed.stdout
