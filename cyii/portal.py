"""Portal endpoints, HTML selectors and Liferay ``p_auth`` tokens."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import List
from urllib.parse import urljoin

BASE_URL = "https://oficinavirtual.canaldeisabelsegunda.es"
CONSUMPTION_URL = BASE_URL + "/group/ovir/consumo"
INVOICES_URL = BASE_URL + "/group/ovir/facturas-y-consumo"
LOGIN_PATH = "/c/portal/login"

EXPORT_CSV_RESOURCE = "/telelecturas/export-csv"


class FormatError(RuntimeError):
    """The page did not contain the structure this CLI knows how to parse."""


def is_login_location(location: str) -> bool:
    """True when a redirect points at the Liferay login page."""
    return LOGIN_PATH in (location or "")


class _LinkCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hrefs: List[str] = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        for name, value in attrs:
            if name == "href" and value:
                self.hrefs.append(value)


def link_hrefs(page: str) -> List[str]:
    """Every ``<a href>`` value in document order, entities decoded."""
    collector = _LinkCollector()
    collector.feed(page)
    collector.close()
    return collector.hrefs


def find_export_csv_url(page: str) -> str:
    """Absolute URL of the CSV export link of the consumption portlet."""
    for href in link_hrefs(page):
        decoded = html.unescape(href).replace("%2F", "/")
        if EXPORT_CSV_RESOURCE in decoded:
            return urljoin(BASE_URL + "/", html.unescape(href))
    raise FormatError("no CSV export link found on the consumption page")


def find_auth_token(page: str) -> str:
    """Liferay ``p_auth`` token from the page script."""
    match = re.search(r"Liferay\.authToken\s*=\s*['\"]([^'\"]+)['\"]", page)
    if not match:
        raise FormatError("no Liferay auth token found on the page")
    return match.group(1)
