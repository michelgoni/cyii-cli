"""Session cookie storage and validation (``cyii auth``)."""

from __future__ import annotations

import datetime
import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import config, portal
from .http import HttpError, Response, fetch

STATUS_VALID = "valid"
STATUS_EXPIRED = "expired"
STATUS_BLOCKED = "blocked"
STATUS_ERROR = "error"


class SessionError(RuntimeError):
    """Base class for session problems."""


class SessionMissing(SessionError):
    """No session file has been captured yet."""


class SessionMalformed(SessionError):
    """The captured session cannot be understood."""


@dataclass
class Session:
    """Cookies plus the user agent they were captured with."""

    cookies: Dict[str, str]
    user_agent: str = config.DEFAULT_UA
    captured_at: str = ""

    def as_json(self) -> Dict[str, object]:
        return {
            "captured_at": self.captured_at,
            "user_agent": self.user_agent,
            "cookies": dict(self.cookies),
        }


@dataclass
class ValidationResult:
    """Outcome of asking the portal whether a session still works."""

    status: str
    http_status: int = 0
    detail: str = ""


def now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _check_cookie_text(name: str, value: str) -> None:
    """Reject control characters: they cannot appear in a legitimate Cookie header.

    Keeping them would let a multi-line paste (or a hand-edited session file)
    reach ``http.client``, which raises ``ValueError`` quoting the offending
    header, and that message would print the cookie.
    """
    for text in (name, value):
        if any(char in text for char in "\r\n\0"):
            raise SessionMalformed("cookie names and values must not contain line breaks")


def parse_cookie_header(raw: str) -> Dict[str, str]:
    """Parse ``a=1; b=2`` into a dict, tolerating quotes and stray separators."""
    cookies: Dict[str, str] = {}
    for part in raw.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name = name.strip()
        if not name:
            continue
        value = value.strip().strip('"')
        _check_cookie_text(name, value)
        cookies[name] = value
    return cookies


def _session_from_json(data: object) -> Session:
    if not isinstance(data, dict):
        raise SessionMalformed("the JSON payload must be an object")
    raw_cookies = data.get("cookies")
    if not isinstance(raw_cookies, dict) or not raw_cookies:
        raise SessionMalformed("the JSON payload must contain a non-empty 'cookies' object")
    cookies = {str(name): str(value) for name, value in raw_cookies.items() if str(name)}
    if not cookies:
        raise SessionMalformed("the JSON payload contains no cookie names")
    for name, value in cookies.items():
        _check_cookie_text(name, value)
    user_agent = data.get("user_agent") or config.DEFAULT_UA
    captured_at = data.get("captured_at") or now_iso()
    return Session(cookies=cookies, user_agent=str(user_agent), captured_at=str(captured_at))


def parse_session_payload(text: str) -> Session:
    """Accept either the session JSON or a raw ``Cookie`` header value."""
    payload = (text or "").strip().lstrip("\ufeff").strip()
    if not payload:
        raise SessionMalformed("empty input: expected the session JSON or a Cookie header")

    if payload.startswith("{"):
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise SessionMalformed(
                f"invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
            ) from None
        return _session_from_json(data)

    cookies = parse_cookie_header(payload)
    if not cookies:
        raise SessionMalformed("no cookies found: expected the session JSON or a Cookie header")
    return Session(cookies=cookies, user_agent=config.DEFAULT_UA, captured_at=now_iso())


def save_session(session: Session, path: Optional[Path] = None) -> Path:
    """Write the session atomically with mode 0600 inside a 0700 directory.

    ``mkstemp`` creates the temporary file with ``O_EXCL`` and mode 0600, so a
    pre-created symlink cannot redirect the write outside the private directory.
    """
    target = Path(path) if path is not None else config.session_path()
    config.ensure_private_dir(target.parent)

    descriptor, temporary_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=".session-", suffix=".tmp"
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(session.as_json(), stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, config.FILE_MODE)
        os.replace(temporary, target)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise

    os.chmod(target, config.FILE_MODE)
    return target


def apply_rotated(
    session: Session, cookies: Dict[str, str], path: Optional[Path] = None
) -> List[str]:
    """Persist the cookies the portal handed out during a request.

    The portal rotates its session id on some responses. A run that keeps the
    captured value works until the server stops honouring it, which looks
    exactly like an expired session; following the rotation is the difference
    between "log in again" and "keep going". Names are returned so the caller
    can report what changed without printing any value.
    """
    changed: List[str] = []
    for name, value in cookies.items():
        if not name:
            continue
        _check_cookie_text(name, value)
        if session.cookies.get(name) != value:
            session.cookies[name] = value
            changed.append(name)
    if changed:
        save_session(session, path)
    return changed


def load_session(path: Optional[Path] = None) -> Session:
    """Read and sanity-check a stored session, refusing unsafe permissions.

    The file is opened once with ``O_NOFOLLOW`` and checked with ``fstat`` on the
    open descriptor, so the permission check and the read cannot be raced.
    """
    target = Path(path) if path is not None else config.session_path()
    try:
        descriptor = os.open(str(target), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        raise SessionMissing(f"no session file at {target}") from None
    except OSError as exc:
        raise SessionMalformed(f"cannot open {target}: {exc.strerror}") from None

    try:
        config.check_file_mode(os.fstat(descriptor).st_mode, target)
        with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
            raw = stream.read()
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        raise

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SessionMalformed(f"{target} is not valid JSON: {exc}") from None
    return _session_from_json(data)


def _probe(
    session: Session, fetcher: Optional[Callable[..., Response]] = None
) -> ValidationResult:
    """Ask the portal whether ``session`` still opens the consumption page.

    Redirects are not followed: an unauthenticated request answers 302 towards
    ``/c/portal/login``. ``detail`` never contains cookie values.
    """
    do_fetch = fetcher or fetch
    try:
        response = do_fetch(
            portal.CONSUMPTION_URL,
            cookies=session.cookies,
            headers={"User-Agent": session.user_agent},
            follow_redirects=False,
        )
    except (HttpError, OSError) as exc:
        return ValidationResult(STATUS_ERROR, 0, f"cannot reach the portal: {exc}")
    except Exception as exc:  # never echo the text: it can embed request headers
        return ValidationResult(
            STATUS_ERROR, 0, f"unexpected client error: {type(exc).__name__}"
        )

    if response.status == 200:
        if portal.is_login_page(portal.CONSUMPTION_URL, response.text):
            return ValidationResult(
                STATUS_EXPIRED, 200, "the portal answered with the login page"
            )
        return ValidationResult(STATUS_VALID, 200)

    if 300 <= response.status < 400:
        location = response.header("location")
        if portal.is_login_location(location) or not location:
            return ValidationResult(STATUS_EXPIRED, response.status, "redirected to the login page")
        return ValidationResult(
            STATUS_EXPIRED, response.status, f"unexpected redirect (HTTP {response.status})"
        )

    if response.status in (403, 429):
        return ValidationResult(
            STATUS_BLOCKED, response.status, f"the portal answered HTTP {response.status}"
        )

    return ValidationResult(
        STATUS_ERROR, response.status, f"unexpected HTTP {response.status} from the portal"
    )


def validate_session(
    session: Session,
    fetcher: Optional[Callable[..., Response]] = None,
    *,
    retry_delay: float = 0.0,
) -> ValidationResult:
    """Probe the portal, retrying once before declaring the session dead.

    The portal answers with its login page, or a 401, when it is merely
    throttling, so one negative answer is not proof of an expired cookie.
    """
    result = _probe(session, fetcher)
    if retry_delay <= 0 or result.status not in (STATUS_EXPIRED, STATUS_BLOCKED):
        return result
    time.sleep(retry_delay)
    return _probe(session, fetcher)
