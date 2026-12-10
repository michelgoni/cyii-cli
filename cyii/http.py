"""HTTP layer built on :mod:`urllib` for the Canal de Isabel II portal.

The portal does not send the intermediate certificate of its chain, so every
TLS client fails with ``CERTIFICATE_VERIFY_FAILED`` unless that certificate is
trusted explicitly. It ships inside the package, in
``cyii/certs/sectigo_ov_r36.pem``, so an installed wheel carries it too.
"""

from __future__ import annotations

import ssl
import time
from collections import deque
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Union

CERT_PATH = Path(__file__).resolve().parent / "certs" / "sectigo_ov_r36.pem"
SYSTEM_CA_FILES = (
    Path("/etc/ssl/cert.pem"),  # macOS and some BSDs
    Path("/etc/ssl/certs/ca-certificates.crt"),  # Debian, Ubuntu
    Path("/etc/pki/tls/certs/ca-bundle.crt"),  # Fedora, RHEL
    Path("/etc/ssl/ca-bundle.pem"),  # openSUSE
)
TIMEOUT_SECONDS = 30
RETRY_BACKOFF_SECONDS = 2.0
MAX_ATTEMPTS = 2


class HttpError(RuntimeError):
    """Raised when a request cannot be completed after the retry budget."""


@dataclass
class Response:
    """Small read-only view over what :func:`fetch` got back."""

    status: int
    url: str
    headers: Dict[str, str]
    body: bytes
    #: Every ``Set-Cookie`` header, unjoined. Flattening them into ``headers``
    #: would merge several cookies into one string and lose which is which.
    set_cookies: List[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Decode the body as UTF-8, replacing undecodable bytes."""
        return self.body.decode("utf-8", errors="replace")

    def header(self, name: str, default: str = "") -> str:
        return self.headers.get(name.lower(), default)


def _system_ca_file() -> Optional[Path]:
    """First system CA bundle that exists, or None when the build has roots."""
    for candidate in SYSTEM_CA_FILES:
        if candidate.is_file():
            return candidate
    return None


def build_ssl_context() -> ssl.SSLContext:
    """Return a verifying SSL context that also trusts the bundled intermediate.

    System roots are used when available. Python builds that ship without a
    default CA bundle (macOS framework builds, the Linux toolcache ones) fall
    back to the usual system bundle locations.
    """
    if not CERT_PATH.is_file():
        raise FileNotFoundError(f"missing bundled intermediate certificate: {CERT_PATH}")

    context = ssl.create_default_context()
    if not context.get_ca_certs():
        bundle = _system_ca_file()
        if bundle is None:
            raise ssl.SSLError(
                "no system CA bundle found; expected one of %s or a Python"
                " build with default roots"
                % ", ".join(str(path) for path in SYSTEM_CA_FILES)
            )
        context.load_verify_locations(cafile=str(bundle))
    context.load_verify_locations(str(CERT_PATH))
    return context


class _StopRedirects(urllib.request.HTTPRedirectHandler):
    """Redirect handler that refuses to follow, leaving the 3xx visible."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        return None


def _build_opener(follow_redirects: bool) -> urllib.request.OpenerDirector:
    handlers = [urllib.request.HTTPSHandler(context=build_ssl_context())]
    if not follow_redirects:
        handlers.append(_StopRedirects())
    return urllib.request.build_opener(*handlers)


def _to_response(url: str, status: int, headers, body: bytes) -> Response:
    flat = {str(key).lower(): str(value) for key, value in (headers.items() if headers else [])}
    raw = headers.get_all("Set-Cookie") if hasattr(headers, "get_all") else None
    return Response(
        status=status,
        url=url,
        headers=flat,
        body=body,
        set_cookies=[str(value) for value in (raw or [])],
    )


def parse_set_cookies(raw_values: List[str]) -> Dict[str, str]:
    """``name=value`` pairs from ``Set-Cookie`` headers, dropping the attributes.

    Only the pair before the first ``;`` is the cookie itself; ``Path``,
    ``Expires`` and friends are attributes, and ``Expires`` carries commas, so
    the header has to be split on ``;`` and never on ``,``.
    """
    cookies: Dict[str, str] = {}
    for raw in raw_values:
        pair = str(raw).split(";", 1)[0]
        if "=" not in pair:
            continue
        name, _, value = pair.partition("=")
        name, value = name.strip(), value.strip().strip('"')
        if name:
            cookies[name] = value
    return cookies


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, (ConnectionResetError, ssl.SSLError)):
        return True
    if isinstance(exc, urllib.error.URLError):
        return isinstance(exc.reason, (ConnectionResetError, ssl.SSLError))
    return False


def fetch(
    url: str,
    *,
    cookies: Optional[Mapping[str, str]] = None,
    method: str = "GET",
    data: Optional[Union[bytes, Mapping[str, str]]] = None,
    headers: Optional[Mapping[str, str]] = None,
    follow_redirects: bool = True,
    timeout: float = TIMEOUT_SECONDS,
) -> Response:
    """Perform one request, retrying once with backoff on resets and TLS errors.

    HTTP error statuses are returned as a :class:`Response` instead of raised so
    callers can inspect 3xx, 403 and 429 themselves.
    """
    request_headers = {str(key): str(value) for key, value in (headers or {}).items()}
    if cookies:
        request_headers["Cookie"] = "; ".join(f"{key}={value}" for key, value in cookies.items())

    body: Optional[bytes] = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode("utf-8") if isinstance(data, Mapping) else data

    request = urllib.request.Request(url, data=body, headers=request_headers, method=method)
    opener = _build_opener(follow_redirects=follow_redirects)

    last_error: Optional[BaseException] = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            with opener.open(request, timeout=timeout) as raw:
                return _to_response(raw.geturl(), raw.status, raw.headers, raw.read())
        except urllib.error.HTTPError as exc:
            return _to_response(url, exc.code, exc.headers, exc.read())
        except Exception as exc:  # narrowed by _is_retryable below
            if not _is_retryable(exc):
                raise
            last_error = exc
            if attempt + 1 < MAX_ATTEMPTS:
                time.sleep(RETRY_BACKOFF_SECONDS)

    raise HttpError(f"request to {url} failed after {MAX_ATTEMPTS} attempts: {last_error}")


RATE_LIMIT_SECONDS = 1.0
REQUESTS_PER_MINUTE = 20


class Transport:
    """Cookie-bound GET/POST that keeps the portal politeness delay."""

    def __init__(
        self,
        cookies: Mapping[str, str],
        user_agent: str,
        *,
        min_interval: float = RATE_LIMIT_SECONDS,
        max_per_minute: int = REQUESTS_PER_MINUTE,
        on_cookies: Optional[Callable[[Dict[str, str]], None]] = None,
    ) -> None:
        self._cookies = dict(cookies)
        self._headers = {"User-Agent": user_agent}
        self._min_interval = min_interval
        self._max_per_minute = max_per_minute
        self._on_cookies = on_cookies
        self._last_call = 0.0
        self._recent = deque()

    def _wait_for_minute_slot(self) -> None:
        """Keep the documented budget: at most max_per_minute per minute.

        Going over it does not earn a 429: the portal answers with its login
        page or 401, which looks exactly like an expired session.
        """
        now = time.monotonic()
        while self._recent and now - self._recent[0] >= 60.0:
            self._recent.popleft()
        if len(self._recent) >= self._max_per_minute:
            delay = 60.0 - (now - self._recent[0])
            if delay > 0:
                time.sleep(delay)
                now = time.monotonic()
                while self._recent and now - self._recent[0] >= 60.0:
                    self._recent.popleft()
        self._recent.append(now)

    def get(self, url: str, *, follow_redirects: bool = False) -> Response:
        return self._call(url, follow_redirects=follow_redirects)

    def post(
        self,
        url: str,
        fields: Mapping[str, str],
        *,
        follow_redirects: bool = False,
    ) -> Response:
        return self._call(
            url, method="POST", data=fields, follow_redirects=follow_redirects
        )

    def _call(
        self,
        url: str,
        method: str = "GET",
        data=None,
        follow_redirects: bool = False,
    ) -> Response:
        elapsed = time.monotonic() - self._last_call
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._wait_for_minute_slot()
        try:
            response = fetch(
                url,
                cookies=self._cookies,
                method=method,
                data=data,
                headers=self._headers,
                follow_redirects=follow_redirects,
            )
        finally:
            self._last_call = time.monotonic()

        rotated = parse_set_cookies(response.set_cookies)
        if rotated:
            # Keep using the new values for the rest of the run, and let the
            # caller persist them: the portal hands out a fresh session id on
            # some responses, and the file on disk goes stale without this.
            self._cookies.update(rotated)
            if self._on_cookies is not None:
                self._on_cookies(rotated)
        return response
