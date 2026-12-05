"""Portal endpoints, HTML selectors and Liferay ``p_auth`` tokens."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Dict, List, Optional
from urllib.parse import unquote, urljoin, urlsplit

BASE_URL = "https://oficinavirtual.canaldeisabelsegunda.es"
BASE_HOST = urlsplit(BASE_URL).netloc
CONSUMPTION_URL = BASE_URL + "/group/ovir/consumo"
INVOICES_URL = BASE_URL + "/group/ovir/facturas-y-consumo"
LOGIN_PATH = "/c/portal/login"
LOGIN_PORTLET = "com_vass_cyii_ovir_login_module"

EXPORT_CSV_RESOURCE = "/telelecturas/export-csv"

# Field names the portal uses for the contract forms. The prefix carries a
# per-instance identifier that changes between deployments, so only the suffix
# is stable.
CONTRACT_OPTION_SUFFIX = "_contractOption"
CONTRACT_FORM_SUFFIX = "_contratoForm"


class FormatError(RuntimeError):
    """The page did not contain the structure this CLI knows how to parse."""


def _printable(value: str, limit: int = 60) -> str:
    """Text safe to put in an error: no control characters, bounded length."""
    return "".join(char for char in value if char.isprintable())[:limit]


def same_origin(url: str, base: str = BASE_URL + "/") -> str:
    """Resolve ``url`` against the portal and refuse anything off the portal.

    Every request carries the session cookie, so a link copied from the page
    must never be allowed to point somewhere else. Relative paths are fine;
    absolute URLs on another host, scheme-relative ones and ``http://``
    downgrades raise :class:`FormatError` instead of leaking the cookie.
    """
    raw = (url or "").strip()
    if not raw:
        raise FormatError("the portal page contains an empty link")
    absolute = urljoin(base, raw)
    parts = urlsplit(absolute)
    if parts.scheme != "https" or parts.netloc != BASE_HOST:
        raise FormatError(
            "the portal page links outside the portal (%s://%s);"
            " refusing to send the session there"
            % (parts.scheme or "?", _printable(parts.netloc))
        )
    return absolute


def is_login_location(location: str) -> bool:
    """True when a redirect points at the Liferay login page."""
    return LOGIN_PATH in (location or "")


def is_login_page(url: str, page: str) -> bool:
    """True when the portal answered with its login form instead of the data.

    Liferay sometimes returns 200 with the login portlet rather than a 302, so
    a status check alone would mistake an expired session for a broken page.
    """
    return "/login" in (url or "") or LOGIN_PORTLET in (page or "")


@dataclass(frozen=True)
class Contract:
    """One water contract offered by the portal."""

    id: str


@dataclass(frozen=True)
class ContractSelection:
    """The form submit that makes a contract the active one."""

    action: str
    fields: Dict[str, str]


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
            return same_origin(html.unescape(href))
    raise FormatError("no CSV export link found on the consumption page")


def find_auth_token(page: str) -> str:
    """Liferay ``p_auth`` token from the page script."""
    match = re.search(r"Liferay\.authToken\s*=\s*['\"]([^'\"]+)['\"]", page)
    if not match:
        raise FormatError("no Liferay auth token found on the page")
    return match.group(1)


class _FormCollector(HTMLParser):
    """Collects form actions and their fields, whatever the attribute order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: List[Dict[str, object]] = []
        self._current: Optional[Dict[str, object]] = None
        self._select_name = ""
        self._selected: Optional[str] = None
        self._first_option: Optional[str] = None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "form":
            self._current = {
                "id": fields.get("id") or "",
                "action": fields.get("action") or "",
                "inputs": [],
                "selects": {},
            }
            self.forms.append(self._current)
            return
        if self._current is None:
            return
        if tag == "input":
            inputs = self._current["inputs"]
            assert isinstance(inputs, list)
            inputs.append(fields)
            return
        if tag == "select":
            self._select_name = fields.get("name") or ""
            self._selected = None
            self._first_option = None
            return
        if tag == "option" and self._select_name:
            value = fields.get("value") or ""
            if self._first_option is None:
                self._first_option = value
            if "selected" in fields:
                self._selected = value

    def handle_endtag(self, tag):
        if tag == "option":
            return
        if tag == "select" and self._current is not None and self._select_name:
            selects = self._current["selects"]
            assert isinstance(selects, dict)
            value = self._selected if self._selected is not None else self._first_option
            selects[self._select_name] = value or ""
            self._select_name = ""
        if tag == "form":
            self._current = None


def _form_inputs(page: str) -> List[Dict[str, object]]:
    collector = _FormCollector()
    collector.feed(page)
    collector.close()
    return collector.forms


def list_contracts(page: str) -> List[Contract]:
    """Contracts offered on the page, in document order and deduplicated."""
    found: List[str] = []
    for form in _form_inputs(page):
        inputs = form["inputs"]
        assert isinstance(inputs, list)
        for field in inputs:
            name = str(field.get("name") or "")
            value = str(field.get("value") or "").strip()
            if name.endswith(CONTRACT_OPTION_SUFFIX) and value and value not in found:
                found.append(value)
    if not found:
        raise FormatError("no contracts found on the page")
    return [Contract(id=contract_id) for contract_id in found]


def select_contract(page: str, contract_id: str) -> ContractSelection:
    """Form submit that makes contract_id the active contract."""
    offered = {contract.id for contract in list_contracts(page)}
    if contract_id not in offered:
        raise FormatError("that contract is not offered by the page")

    for form in _form_inputs(page):
        form_id = str(form["id"])
        if not form_id.endswith(CONTRACT_FORM_SUFFIX):
            continue
        inputs = form["inputs"]
        assert isinstance(inputs, list)
        for field in inputs:
            name = str(field.get("name") or "")
            if name.endswith(CONTRACT_OPTION_SUFFIX):
                action = same_origin(html.unescape(str(form["action"])))
                if not action:
                    raise FormatError("the contract form has no action")
                return ContractSelection(action=action, fields={name: contract_id})
    raise FormatError("the contract form is missing its contract field")


def csrf_token(source: str) -> str:
    """p_auth token taken from a URL query or from the page itself."""
    match = re.search(r"[?&;]p_auth=([A-Za-z0-9_\\-]+)", source)
    if match:
        return match.group(1)
    return find_auth_token(source)


@dataclass(frozen=True)
class SearchForm:
    """The POST that tells the consumption portlet which window to serve.

    "fields" carries every current form value, hidden ones included: the
    portlet rejects a partial POST and leaves its session state broken.
    """

    action: str
    portlet_id: str
    fields: Dict[str, str]


def consumption_search_form(page: str) -> SearchForm:
    """Form action and portlet instance of the consumption search form."""
    for form in _form_inputs(page):
        raw_action = html.unescape(str(form["action"]))
        if "buscarForm" not in raw_action:
            continue
        action = same_origin(raw_action)
        match = re.search(r"[?&]p_p_id=([^&]+)", action)
        if not match:
            raise FormatError("the consumption search form has no portlet id")

        values: Dict[str, str] = {}
        inputs = form["inputs"]
        assert isinstance(inputs, list)
        for field in inputs:
            name = str(field.get("name") or "")
            if name:
                values[name] = str(field.get("value") or "")
        selects = form["selects"]
        assert isinstance(selects, dict)
        for name, value in selects.items():
            values[str(name)] = str(value)

        return SearchForm(
            action=action, portlet_id=unquote(match.group(1)), fields=values
        )
    raise FormatError("no consumption search form found on the page")
