#!/usr/bin/env python3
"""Builds a synthetic archive so the docs can show real output without real data.

Everything here is invented: contract number, address, meter, invoices. The
shape is what matters (daily and hourly readings, invoices that match, one that
does not), so an example in the README can be copied and still look like what
the user will see.

    python3 scripts/demo_home.py            # prints the HOME to use
    HOME=$(python3 scripts/demo_home.py) cyii consumption --days 30

The archive lives outside the repo, in a temporary directory, so it never
touches a real one.
"""

from __future__ import annotations

import datetime
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from cyii.consumption import HourlyReading  # noqa: E402
from cyii.store import (  # noqa: E402
    connect,
    upsert_contract,
    upsert_invoices,
    upsert_readings,
)

CONTRACT = "999999999"
ALIAS = "casa"

#: Litres per day, deterministic. A quiet week, a normal one, a leaky one.
DAILY_PATTERN = (
    142.0, 138.5, 151.0, 160.5, 148.0, 175.0, 190.0,
    132.0, 140.0, 145.5, 152.0, 149.0, 168.0, 181.0,
    126.0, 133.5, 141.0, 147.5, 144.0, 158.0, 172.0,
    120.0, 128.0, 135.5, 142.0, 139.0, 150.0, 165.0,
    118.0, 124.5, 131.0, 138.0, 134.0, 146.0, 159.0,
    112.0, 119.0, 126.5, 133.0, 130.0, 142.0, 154.0,
    108.0, 115.0, 122.0, 128.5, 125.0, 137.0, 149.0,
    104.0, 111.0, 118.0, 124.0, 121.0, 133.0, 145.0,
    100.0, 107.0, 114.0, 120.0, 117.0, 129.0, 141.0,
    96.0, 103.0, 110.0, 116.0, 113.0, 125.0, 137.0,
    92.0, 99.0, 106.0, 112.0, 109.0, 121.0, 133.0,
    88.0, 95.0, 102.0, 108.0, 105.0, 117.0, 129.0,
    84.0, 91.0, 98.0, 104.0, 101.0, 113.0, 125.0,
    80.0, 87.0, 94.0, 100.0, 97.0, 109.0, 121.0,
)

#: One day of hourly shape: a morning peak, a quiet afternoon, a bath at night.
HOURLY_SHAPE = (
    0.3, 0.2, 0.2, 0.2, 0.3, 1.4, 6.8, 12.5,
    4.2, 2.1, 1.6, 2.0, 3.4, 2.8, 1.9, 1.7,
    2.2, 3.6, 5.1, 7.4, 6.2, 4.8, 2.6, 0.9,
)


def daily(start: datetime.date, count: int):
    readings = []
    for offset in range(count):
        day = start + datetime.timedelta(days=offset)
        litres = DAILY_PATTERN[offset % len(DAILY_PATTERN)]
        readings.append(SimpleNamespace(date=day, m3=litres / 1000.0))
    return readings


def hourly(start: datetime.date, days: int):
    readings = []
    for offset in range(days):
        day = start + datetime.timedelta(days=offset)
        for hour, litres in enumerate(HOURLY_SHAPE):
            readings.append(HourlyReading(datetime.datetime.combine(day, datetime.time(hour)), litres / 1000.0))
    return readings


def invoices(today: datetime.date):
    return [
        {
            "id": "DEMO-2026-03",
            "contract_id": CONTRACT,
            "period_start": (today - datetime.timedelta(days=90)).isoformat(),
            "period_end": (today - datetime.timedelta(days=60)).isoformat(),
            "issued_on": (today - datetime.timedelta(days=58)).isoformat(),
            "amount_eur": 14.35,
            "m3": 4.30,
            "estimated_read": 0,
        },
        {
            "id": "DEMO-2026-04",
            "contract_id": CONTRACT,
            "period_start": (today - datetime.timedelta(days=60)).isoformat(),
            "period_end": (today - datetime.timedelta(days=30)).isoformat(),
            "issued_on": (today - datetime.timedelta(days=28)).isoformat(),
            "amount_eur": 21.90,
            "m3": 4.50,
            "estimated_read": 0,
        },
        {
            "id": "DEMO-2026-05",
            "contract_id": CONTRACT,
            "period_start": (today - datetime.timedelta(days=30)).isoformat(),
            "period_end": (today - datetime.timedelta(days=5)).isoformat(),
            "issued_on": (today - datetime.timedelta(days=3)).isoformat(),
            "amount_eur": 18.10,
            "m3": 3.55,
            "estimated_read": 0,
        },
    ]


def build(home: Path) -> Path:
    data = home / "cyii-data"
    data.mkdir(parents=True)
    today = datetime.date.today()

    connection = connect(data / "cyii.db")
    upsert_contract(connection, CONTRACT, alias=ALIAS)
    upsert_readings(connection, CONTRACT, daily(today - datetime.timedelta(days=len(DAILY_PATTERN) - 1), len(DAILY_PATTERN)), "day")
    upsert_readings(connection, CONTRACT, hourly(today - datetime.timedelta(days=2), 3), "hour")
    upsert_invoices(connection, invoices(today))
    connection.close()
    return data


def main() -> int:
    home = Path(tempfile.mkdtemp(prefix="cyii-demo-"))
    data = build(home)
    print(home)
    print("archivo: %s" % data, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
