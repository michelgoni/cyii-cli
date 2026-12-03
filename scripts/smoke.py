#!/usr/bin/env python3
"""Offline smoke checks: the states a real user can hit.

Runs the CLI from this checkout against synthetic archives in a throwaway HOME.
It never touches the real archive and never talks to the portal, so it is safe
to run any time:

    python3 scripts/smoke.py

Exits 0 when every check passes, 1 otherwise.
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI = REPO_ROOT / "bin" / "cyii"

sys.path.insert(0, str(REPO_ROOT))

from cyii.consumption import HourlyReading  # noqa: E402
from cyii.store import (  # noqa: E402
    connect,
    upsert_contract,
    upsert_invoices,
    upsert_readings,
)

CONTRACT = "999999999"
CORRUPT_BYTES = b"not a database at all"


class Report:
    def __init__(self):
        self.checks = 0
        self.failures = []

    def check(self, name, passed, detail=""):
        self.checks += 1
        if passed:
            print("  [ok  ] %s" % name)
            return
        print("  [FAIL] %s" % name)
        if detail:
            print("         %s" % " ".join(detail.split())[:300])
        self.failures.append(name)


def run(args, home):
    """Run the CLI with HOME pointed at a throwaway directory."""
    env = dict(os.environ)
    env["HOME"] = str(home)
    for key in ("XDG_CONFIG_HOME", "CYII_HOME"):
        env.pop(key, None)
    completed = subprocess.run(
        [sys.executable, str(CLI)] + args,
        capture_output=True,
        text=True,
        env=env,
    )
    payload = None
    if completed.stdout.strip():
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError:
            payload = None
    return completed, payload


def error_type(payload):
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    return error.get("type") if isinstance(error, dict) else None


def check_missing_archive(report, root):
    print("1. archivo inexistente (type no_data, exit 1)")
    home = root / "missing"
    home.mkdir()

    for command in ("audit", "leaks"):
        completed, payload = run([command, "--json"], home)
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        report.check(
            "%s sin archivo -> no_data con human_fix" % command,
            completed.returncode == 1
            and error_type(payload) == "no_data"
            and bool(error.get("human_fix"))
            and "Traceback" not in completed.stderr,
            "exit=%s type=%s stderr=%s"
            % (completed.returncode, error_type(payload), completed.stderr),
        )

    empty = root / "empty"
    data = empty / "cyii-data"
    data.mkdir(parents=True)
    connect(data / "cyii.db").close()
    completed, payload = run(["leaks", "--json"], empty)
    report.check(
        "leaks con archivo vacío -> no_data, no [] como si estuviera limpio",
        completed.returncode == 1 and error_type(payload) == "no_data",
        "exit=%s type=%s" % (completed.returncode, error_type(payload)),
    )

    completed, payload = run(["audit", "--json"], empty)
    report.check(
        "audit con archivo vacío -> no_data, no [] como si estuviera auditado",
        completed.returncode == 1 and error_type(payload) == "no_data",
        "exit=%s type=%s" % (completed.returncode, error_type(payload)),
    )

    completed, payload = run(["--json", "no-existe"], empty)
    report.check(
        "--json con un comando que no existe -> un objeto JSON de uso",
        completed.returncode == 2
        and error_type(payload) == "usage"
        and completed.stdout.strip().startswith("{"),
        "exit=%s stdout=%r" % (completed.returncode, completed.stdout[:80]),
    )


def check_corrupt_archive(report, root):
    print("2. base corrupta (type internal, sin traza y sin volcar el fichero)")
    home = root / "corrupt"
    data = home / "cyii-data"
    data.mkdir(parents=True)
    (data / "cyii.db").write_bytes(CORRUPT_BYTES)

    completed, payload = run(["audit", "--json"], home)
    combined = completed.stdout + completed.stderr
    report.check(
        "audit con base corrupta -> internal, sin traza ni contenido",
        completed.returncode == 1
        and error_type(payload) in ("internal", "unexpected_format")
        and "Traceback" not in combined
        and CORRUPT_BYTES.decode() not in combined,
        "exit=%s type=%s stderr=%s"
        % (completed.returncode, error_type(payload), completed.stderr),
    )


def _nights(start, count):
    readings = []
    for offset in range(count):
        day = start + datetime.timedelta(days=offset)
        readings.extend(
            HourlyReading(datetime.datetime.combine(day, datetime.time(hour)), 0.01)
            for hour in (2, 3, 4)
        )
    return readings


def check_alias_round_trip(report, root):
    print("3. alias de ida y vuelta")
    home = root / "alias"
    data = home / "cyii-data"
    data.mkdir(parents=True)

    connection = connect(data / "cyii.db")
    start = datetime.date.today() - datetime.timedelta(days=6)
    upsert_contract(connection, CONTRACT)
    upsert_readings(connection, CONTRACT, _nights(start, 7), "hour")
    upsert_invoices(
        connection,
        [
            {
                "id": "SMOKE-1",
                "contract_id": CONTRACT,
                "period_start": start.isoformat(),
                "period_end": (start + datetime.timedelta(days=6)).isoformat(),
                "issued_on": (start + datetime.timedelta(days=6)).isoformat(),
                "amount_eur": 12.0,
                "m3": 1.0,
                "estimated_read": 0,
            }
        ],
    )
    connection.close()

    completed, payload = run(["contract", "alias", "casa", "--json"], home)
    report.check(
        "contract alias casa",
        completed.returncode == 0 and isinstance(payload, dict) and payload.get("ok"),
        "exit=%s stderr=%s" % (completed.returncode, completed.stderr),
    )

    completed, payload = run(["audit", "--contract", "casa", "--json"], home)
    report.check(
        "audit --contract casa resuelve el alias",
        completed.returncode == 0
        and isinstance(payload, dict)
        and payload.get("ok") is True,
        "exit=%s type=%s" % (completed.returncode, error_type(payload)),
    )

    completed, payload = run(["leaks", "--json"], home)
    aliases = [
        entry.get("alias") for entry in payload.get("data", [])
    ] if isinstance(payload, dict) else []
    report.check(
        "leaks devuelve el alias casa",
        completed.returncode == 0 and aliases == ["casa"],
        "exit=%s aliases=%s" % (completed.returncode, aliases),
    )

    completed, _ = run(["contract", "alias", "--clear"], home)
    report.check(
        "contract alias --clear",
        completed.returncode == 0,
        "exit=%s stderr=%s" % (completed.returncode, completed.stderr),
    )

    completed, payload = run(["leaks", "--json"], home)
    aliases = [
        entry.get("alias") for entry in payload.get("data", [])
    ] if isinstance(payload, dict) else []
    report.check(
        "leaks vuelve a alias null",
        completed.returncode == 0 and aliases == [None],
        "exit=%s aliases=%s" % (completed.returncode, aliases),
    )


def main():
    root = Path(tempfile.mkdtemp(prefix="cyii-smoke-"))
    report = Report()
    try:
        print("cyii smoke — estados que un usuario real puede encontrar")
        print("")
        check_missing_archive(report, root)
        print("")
        check_corrupt_archive(report, root)
        print("")
        check_alias_round_trip(report, root)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("")
    if report.failures:
        print("%d comprobaciones, %d fallos" % (report.checks, len(report.failures)))
        for name in report.failures:
            print("  - %s" % name)
        return 1
    print("%d comprobaciones, 0 fallos" % report.checks)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
