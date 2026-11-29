"""Tests for consumption."""

from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from cyii import auth, config, http, portal
from cyii.consumption import (
    FetchError,
    HourlyReading,
    ParseError,
    RangeError,
    Reading,
    fetch_daily,
    fetch_hourly,
    parse_csv,
    parse_hourly_csv,
    window_bounds,
)
from cyii.http import Response

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "consumo_diario.csv"

HEADER = [
    "Contrato",
    "Direcci\u00f3n",
    "Contador",
    "Frecuencia",
    "Periodo",
    "Fecha/Hora",
    "Consumo (litros)",
]


def _csv_row(*cells: str) -> str:
    return ",".join('"%s"' % cell for cell in cells)


def _csv(header: list, rows: list) -> str:
    lines = [_csv_row(*header)] + [_csv_row(*row) for row in rows]
    return "\n".join(lines) + "\n"


def test_fixture_parses_30_readings_first_and_last_day():
    readings = parse_csv(FIXTURE.read_text(encoding="utf-8"))

    assert len(readings) == 30
    assert all(isinstance(r, Reading) for r in readings)
    assert readings[0].date == datetime.date(2027, 1, 1)
    assert readings[-1].date == datetime.date(2027, 1, 30)


def test_fixture_total_is_9_30625_m3():
    readings = parse_csv(FIXTURE.read_text(encoding="utf-8"))

    assert sum(r.m3 for r in readings) == pytest.approx(9.30625)


def test_bom_and_junk_lines_before_header():
    text = (
        "\ufeffjunk line one\n"
        "another junk line\n"
        + _csv(HEADER, [["999999999", "X", "Y", "DIARIA", "P", "01/01/2027", "559.47"]])
    )

    readings = parse_csv(text)

    assert len(readings) == 1
    assert readings[0].m3 == pytest.approx(0.55947)


def test_comma_and_mixed_decimals():
    rows = [
        ["999999999", "X", "Y", "DIARIA", "P", "01/01/2027", "559,47"],
        ["999999999", "X", "Y", "DIARIA", "P", "02/01/2027", "1.234,56"],
        ["999999999", "X", "Y", "DIARIA", "P", "03/01/2027", "1,234.56"],
        ["999999999", "X", "Y", "DIARIA", "P", "04/01/2027", "1 234,56"],
    ]

    readings = parse_csv(_csv(HEADER, rows))

    assert [r.m3 for r in readings] == pytest.approx(
        [0.55947, 1.23456, 1.23456, 1.23456]
    )


def test_hourly_row_raises_parse_error_mentioning_hourly():
    rows = [
        ["999999999", "X", "Y", "DIARIA", "P", "05/01/2027 00", "10.5"],
    ]

    with pytest.raises(ParseError, match="hourly"):
        parse_csv(_csv(HEADER, rows))


def test_hourly_frequency_raises_parse_error():
    rows = [
        ["999999999", "X", "Y", "HORARIA", "P", "05/01/2027 00", "10.5"],
    ]

    with pytest.raises(ParseError, match="hourly"):
        parse_csv(_csv(HEADER, rows))


def test_missing_consumption_column_names_the_column():
    header = [c for c in HEADER if c != "Consumo (litros)"]

    with pytest.raises(ParseError, match=r"Consumo \(litros\)"):
        parse_csv(_csv(header, []))


def test_unparsable_date_names_the_line_number():
    rows = [
        ["999999999", "X", "Y", "DIARIA", "P", "01/01/2027", "100.0"],
        ["999999999", "X", "Y", "DIARIA", "P", "not-a-date", "100.0"],
    ]

    with pytest.raises(ParseError, match="line 3"):
        parse_csv(_csv(HEADER, rows))


def test_row_with_fewer_cells_than_header_raises():
    rows = [
        ["999999999", "X", "Y", "DIARIA", "P", "01/01/2027"],
    ]

    with pytest.raises(ParseError, match="cells"):
        parse_csv(_csv(HEADER, rows))


def test_no_header_raises():
    with pytest.raises(ParseError):
        parse_csv("totally unrelated content\n")


def test_error_message_does_not_echo_contract_or_address():
    rows = [
        ["999999999", "CALLE FICTICIA 001", "Y", "DIARIA", "P", "bad", "100.0"],
    ]

    with pytest.raises(ParseError) as excinfo:
        parse_csv(_csv(HEADER, rows))

    assert "999999999" not in str(excinfo.value)
    assert "CALLE FICTICIA" not in str(excinfo.value)

HOURLY_FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "consumo_horario.csv"
PAGE_FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "consumo_page.html"
PORTLET = "_ovirtelelecturamodule_INSTANCE_synth00tele"


def test_hourly_fixture_parses_48_readings():
    readings = parse_hourly_csv(HOURLY_FIXTURE.read_text(encoding="utf-8"))

    assert len(readings) == 48
    assert all(isinstance(reading, HourlyReading) for reading in readings)
    assert readings[0].ts == datetime.datetime(2027, 1, 5, 0)
    assert readings[-1].ts == datetime.datetime(2027, 1, 6, 23)


def test_hourly_fixture_total_is_0_0551_m3():
    readings = parse_hourly_csv(HOURLY_FIXTURE.read_text(encoding="utf-8"))

    assert sum(reading.m3 for reading in readings) == pytest.approx(0.0551)


def test_hourly_rejects_daily_rows():
    rows = [["999999999", "X", "Y", "DIARIA", "P", "01/01/2027", "10.5"]]

    with pytest.raises(ParseError, match="daily"):
        parse_hourly_csv(_csv(HEADER, rows))


def test_hourly_rejects_a_timestamp_without_hour():
    rows = [["999999999", "X", "Y", "HORARIA", "P", "01/01/2027", "10.5"]]

    with pytest.raises(ParseError, match="no hour"):
        parse_hourly_csv(_csv(HEADER, rows))


def test_window_bounds_splits_into_contiguous_30_day_windows():
    windows = window_bounds(datetime.date(2027, 1, 1), datetime.date(2027, 3, 1))

    assert windows == [
        (datetime.date(2027, 1, 1), datetime.date(2027, 1, 30)),
        (datetime.date(2027, 1, 31), datetime.date(2027, 3, 1)),
    ]
    assert max((end - start).days + 1 for start, end in windows) == 30
    assert all(
        (right[0] - left[1]).days == 1 for left, right in zip(windows, windows[1:])
    )


def test_window_bounds_keeps_a_short_range_in_one_window():
    assert window_bounds(datetime.date(2027, 1, 5), datetime.date(2027, 1, 9)) == [
        (datetime.date(2027, 1, 5), datetime.date(2027, 1, 9))
    ]


def test_window_bounds_rejects_an_inverted_range():
    with pytest.raises(RangeError):
        window_bounds(datetime.date(2027, 1, 9), datetime.date(2027, 1, 5))


class FakeTransport:
    """Stands in for http.Transport so fetch_hourly runs without network."""

    def __init__(
        self,
        page,
        csv_text,
        statuses=None,
        csv_content_type="text/csv;charset=UTF-8",
    ):
        self.page = page
        self.csv_text = csv_text
        self.statuses = statuses or {}
        self.csv_content_type = csv_content_type
        self.calls = []

    def get(self, url):
        self.calls.append(("GET", url, None))
        if url == portal.CONSUMPTION_URL:
            return self._response(self.statuses.get("page", 200), "text/html", self.page)
        return self._response(self.statuses.get("csv", 200), self.csv_content_type, self.csv_text)

    def post(self, url, fields):
        self.calls.append(("POST", url, dict(fields)))
        return self._response(self.statuses.get("post", 200), "text/html", "<html></html>")

    @staticmethod
    def _response(status, content_type, body):
        headers = {"content-type": content_type} if content_type else {}
        return Response(
            status=status,
            url="https://portal.example/consumo",
            headers=headers,
            body=body.encode("utf-8"),
        )


def make_transport(**statuses):
    return FakeTransport(
        PAGE_FIXTURE.read_text(encoding="utf-8"),
        HOURLY_FIXTURE.read_text(encoding="utf-8"),
        statuses,
    )


def test_fetch_hourly_walks_one_post_and_one_download_per_window():
    transport = make_transport()

    readings = fetch_hourly(
        datetime.date(2027, 1, 1), datetime.date(2027, 3, 1), transport
    )

    verbs = [call[0] for call in transport.calls]
    assert verbs == ["GET", "POST", "GET", "POST", "GET"]
    assert [reading.ts for reading in readings] == sorted(
        reading.ts for reading in readings
    )
    first_window = transport.calls[1][2]
    assert first_window[PORTLET + "_fechaDesde"] == "2027-01-01"
    assert first_window[PORTLET + "_fechaHasta"] == "2027-01-30"
    assert first_window[PORTLET + "_periodicidad"] == "Horaria"
    second_window = transport.calls[3][2]
    assert second_window[PORTLET + "_fechaDesde"] == "2027-01-31"


def test_fetch_hourly_deduplicates_readings_by_timestamp():
    transport = make_transport()

    readings = fetch_hourly(
        datetime.date(2027, 1, 1), datetime.date(2027, 3, 1), transport
    )

    assert len(transport.calls) == 5
    assert len(readings) == 48


def test_fetch_hourly_sends_the_contract_when_asked():
    transport = make_transport()

    fetch_hourly(
        datetime.date(2027, 1, 5),
        datetime.date(2027, 1, 6),
        transport,
        contract_id="999999999",
    )

    assert transport.calls[1][2][PORTLET + "_contratosFiltro"] == "999999999"


def test_fetch_hourly_keeps_the_page_contract_by_default():
    transport = make_transport()

    fetch_hourly(datetime.date(2027, 1, 5), datetime.date(2027, 1, 6), transport)

    assert transport.calls[1][2][PORTLET + "_contratosFiltro"] == "999999999"


def test_fetch_hourly_posts_every_form_field():
    """The portlet rejects a partial POST and breaks its session state."""
    transport = make_transport()

    fetch_hourly(datetime.date(2027, 1, 5), datetime.date(2027, 1, 6), transport)

    posted = transport.calls[1][2]
    for suffix in ("_back", "_prorrateado", "_valor-prorrateado", "_fechaDesde2", "_fechaHasta2"):
        assert PORTLET + suffix in posted
    assert posted[PORTLET + "_periodicidad"] == "Horaria"


def test_fetch_hourly_rejects_ranges_beyond_the_portal_retention():
    transport = make_transport()

    with pytest.raises(RangeError, match="183"):
        fetch_hourly(datetime.date(2026, 1, 1), datetime.date(2026, 12, 31), transport)

    assert transport.calls == []


def test_fetch_hourly_reports_an_expired_session():
    transport = make_transport(page=302)

    with pytest.raises(FetchError) as info:
        fetch_hourly(datetime.date(2027, 1, 5), datetime.date(2027, 1, 6), transport)

    assert info.value.exit_code == 3


def test_fetch_hourly_reports_an_expired_session_on_401():
    transport = make_transport(csv=401)

    with pytest.raises(FetchError) as info:
        fetch_hourly(datetime.date(2027, 1, 5), datetime.date(2027, 1, 6), transport)

    assert info.value.exit_code == 3


def test_fetch_hourly_reports_a_rate_limit():
    transport = make_transport(post=429)

    with pytest.raises(FetchError) as info:
        fetch_hourly(datetime.date(2027, 1, 5), datetime.date(2027, 1, 6), transport)

    assert info.value.exit_code == 5


def test_fetch_hourly_rejects_a_download_that_is_not_csv():
    transport = make_transport()
    transport.csv_content_type = "text/html"

    with pytest.raises(portal.FormatError):
        fetch_hourly(datetime.date(2027, 1, 5), datetime.date(2027, 1, 6), transport)

def test_fetch_hourly_reports_an_expired_session_behind_a_login_page():
    transport = make_transport()
    transport.page = "<html><body>com_vass_cyii_ovir_login_module</body></html>"

    with pytest.raises(FetchError) as info:
        fetch_hourly(datetime.date(2027, 1, 5), datetime.date(2027, 1, 6), transport)

    assert info.value.exit_code == 3

@pytest.mark.live
def test_fetch_hourly_live():
    """Real portal, real session: three requests for a two-day window."""
    try:
        session = auth.load_session()
    except (auth.SessionMissing, auth.SessionMalformed, config.ConfigError):
        pytest.skip("no stored session to validate against the portal")

    transport = http.Transport(session.cookies, session.user_agent, min_interval=1.2)
    end = datetime.date.today()
    start = end - datetime.timedelta(days=2)

    try:
        readings = fetch_hourly(start, end, transport)
    except FetchError as exc:
        if exc.exit_code == 3:
            pytest.skip("session expired: capture a new cookie")
        raise

    assert readings, "the portal returned no hourly readings"
    assert all(start <= reading.ts.date() <= end for reading in readings)
    assert len({reading.ts for reading in readings}) == len(readings)


def make_daily_transport(**statuses):
    return FakeTransport(
        PAGE_FIXTURE.read_text(encoding="utf-8"),
        FIXTURE.read_text(encoding="utf-8"),
        statuses,
    )


def test_fetch_daily_asks_for_the_daily_periodicity():
    transport = make_daily_transport()

    readings = fetch_daily(datetime.date(2027, 1, 1), datetime.date(2027, 1, 30), transport)

    assert [call[0] for call in transport.calls] == ["GET", "POST", "GET"]
    posted = transport.calls[1][2]
    assert posted[PORTLET + "_periodicidad"] == "Diaria"
    assert posted[PORTLET + "_fechaDesde"] == "2027-01-01"
    assert posted[PORTLET + "_fechaHasta"] == "2027-01-30"
    assert len(readings) == 30
    assert readings[0].date == datetime.date(2027, 1, 1)
    assert readings[-1].date == datetime.date(2027, 1, 30)


def test_fetch_daily_splits_ranges_beyond_the_30_day_window():
    transport = make_daily_transport()

    readings = fetch_daily(datetime.date(2027, 1, 1), datetime.date(2027, 3, 1), transport)

    assert [call[0] for call in transport.calls] == [
        "GET", "POST", "GET", "POST", "GET",
    ]
    assert transport.calls[3][2][PORTLET + "_fechaDesde"] == "2027-01-31"
    assert len(readings) == 30


def test_fetch_daily_rejects_ranges_beyond_the_portal_retention():
    transport = make_daily_transport()

    with pytest.raises(RangeError, match="183"):
        fetch_daily(datetime.date(2026, 1, 1), datetime.date(2026, 12, 31), transport)

    assert transport.calls == []


def test_fetch_daily_reports_an_expired_session():
    transport = make_daily_transport(page=302)

    with pytest.raises(FetchError) as info:
        fetch_daily(datetime.date(2027, 1, 1), datetime.date(2027, 1, 2), transport)

    assert info.value.exit_code == 3