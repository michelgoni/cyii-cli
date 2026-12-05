"""Read the portal session from a running Chrome (``cyii auth grab``).

Chrome exposes its DevTools Protocol on a debugging port: a small HTTP endpoint
lists the open pages and a WebSocket per page answers commands. Asking it for
the cookies of the portal domain is the difference between "copy this header by
hand" and "log in once and run one command".

Only the standard library is used. The WebSocket handshake and the handful of
frames this needs live here, because adding a dependency for 200 lines would
break the promise of a package with no dependencies.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from .http import HttpError, fetch

DEFAULT_CDP_URL = "http://127.0.0.1:9222"
PORTAL_DOMAIN = "canaldeisabelsegunda.es"
DEFAULT_TIMEOUT = 10.0

#: RFC 6455 handshake constant.
_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

#: A cookie list can be large, but a frame bigger than this is a bug or a lie.
_MAX_FRAME_BYTES = 8 * 1024 * 1024


class CdpError(RuntimeError):
    """Chrome is not reachable, or it did not answer what was asked."""


class CdpNoSession(CdpError):
    """Chrome answered, but it holds no cookie for the portal."""


@dataclass(frozen=True)
class GrabbedSession:
    """Cookies and user agent taken from a live browser."""

    cookies: Dict[str, str]
    user_agent: Optional[str]
    target_url: str


def _http_json(url: str, timeout: float):
    """GET one of Chrome's JSON endpoints."""
    try:
        response = fetch(url, timeout=timeout, follow_redirects=False)
    except (OSError, HttpError) as exc:
        raise CdpError(
            "no hay un Chrome accesible en ese puerto (%s)" % type(exc).__name__
        ) from None
    if response.status != 200:
        raise CdpError("el depurador de Chrome respondió HTTP %d" % response.status)
    try:
        return json.loads(response.text)
    except ValueError:
        raise CdpError("el depurador de Chrome no respondió JSON") from None


def page_targets(
    cdp_url: str = DEFAULT_CDP_URL, timeout: float = DEFAULT_TIMEOUT
) -> List[dict]:
    """Every open page Chrome is willing to expose."""
    payload = _http_json(cdp_url.rstrip("/") + "/json/list", timeout)
    if not isinstance(payload, list):
        raise CdpError("el depurador de Chrome no devolvió una lista de pestañas")
    return [
        target
        for target in payload
        if isinstance(target, dict) and target.get("webSocketDebuggerUrl")
    ]


def _read_exactly(sock: socket.socket, count: int) -> bytes:
    chunks = b""
    while len(chunks) < count:
        chunk = sock.recv(count - len(chunks))
        if not chunk:
            raise CdpError("la conexión con el depurador se cerró a media trama")
        chunks += chunk
    return chunks


def _mask(payload: bytes, key: bytes) -> bytes:
    return bytes(byte ^ key[index % 4] for index, byte in enumerate(payload))


def _send_frame(sock: socket.socket, opcode: int, payload: bytes) -> None:
    """One client frame, always masked, as RFC 6455 requires."""
    length = len(payload)
    header = bytearray([0x80 | opcode])
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header += struct.pack("!H", length)
    else:
        header.append(0x80 | 127)
        header += struct.pack("!Q", length)
    key = os.urandom(4)
    sock.sendall(bytes(header) + key + _mask(payload, key))


def _recv_message(sock: socket.socket) -> str:
    """One text message, joining fragments and answering pings."""
    fragments: List[bytes] = []
    while True:
        first, second = _read_exactly(sock, 2)
        final = bool(first & 0x80)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack("!H", _read_exactly(sock, 2))[0]
        elif length == 127:
            length = struct.unpack("!Q", _read_exactly(sock, 8))[0]
        if length > _MAX_FRAME_BYTES:
            raise CdpError("el depurador envió una trama demasiado grande")

        key = _read_exactly(sock, 4) if masked else b""
        payload = _read_exactly(sock, length) if length else b""
        if masked:
            payload = _mask(payload, key)

        if opcode == 0x8:
            raise CdpError("el depurador cerró la conexión")
        if opcode == 0x9:
            _send_frame(sock, 0xA, payload)
            continue
        if opcode == 0xA:
            continue
        if opcode in (0x1, 0x2):
            fragments = [payload]
        elif opcode == 0x0 and fragments:
            fragments.append(payload)
        else:
            continue
        if final:
            return b"".join(fragments).decode("utf-8", errors="replace")


def _handshake(sock: socket.socket, host: str, port: int, path: str) -> None:
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    request = (
        "GET %s HTTP/1.1\r\n"
        "Host: %s:%d\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Key: %s\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    ) % (path, host, port, key)
    sock.sendall(request.encode("ascii"))

    # Byte by byte so no part of the first frame is swallowed with the headers.
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        head += _read_exactly(sock, 1)
    lines = head.decode("latin-1").split("\r\n")
    if " 101 " not in lines[0]:
        raise CdpError("el depurador rechazó el websocket (%s)" % lines[0].strip()[:60])

    headers = {}
    for line in lines[1:]:
        if not line:
            continue
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    expected = base64.b64encode(
        hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()
    ).decode("ascii")
    if headers.get("sec-websocket-accept") != expected:
        raise CdpError("el depurador devolvió una clave de websocket incorrecta")


def _connect(ws_url: str, timeout: float) -> socket.socket:
    parts = urlsplit(ws_url)
    if parts.scheme != "ws" or not parts.hostname:
        raise CdpError("dirección de websocket inesperada")
    host = parts.hostname
    port = parts.port or 80
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    sock = socket.create_connection((host, port), timeout=timeout)
    sock.settimeout(timeout)
    try:
        _handshake(sock, host, port, path)
    except BaseException:
        sock.close()
        raise
    return sock


def call(
    ws_url: str,
    method: str,
    params: Optional[dict] = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict:
    """Run one DevTools command and return its result."""
    sock = _connect(ws_url, timeout)
    try:
        message = {"id": 1, "method": method}
        if params:
            message["params"] = params
        _send_frame(sock, 0x1, json.dumps(message).encode("utf-8"))
        while True:
            try:
                payload = json.loads(_recv_message(sock))
            except ValueError:
                continue
            if not isinstance(payload, dict) or payload.get("id") != 1:
                continue
            if "error" in payload:
                error = payload.get("error") or {}
                raise CdpError(
                    "%s falló: %s" % (method, str(error.get("message") or "sin detalle")[:80])
                )
            return payload.get("result") or {}
    finally:
        sock.close()


def _cookie_list(ws_url: str, timeout: float) -> List[dict]:
    try:
        result = call(ws_url, "Network.getAllCookies", timeout=timeout)
    except CdpError:
        result = call(ws_url, "Storage.getCookies", timeout=timeout)
    cookies = result.get("cookies")
    return [cookie for cookie in cookies or [] if isinstance(cookie, dict)]


def grab(
    cdp_url: str = DEFAULT_CDP_URL,
    timeout: float = DEFAULT_TIMEOUT,
    domain: str = PORTAL_DOMAIN,
) -> GrabbedSession:
    """Cookies of the portal, taken from the Chrome that is already logged in."""
    targets = page_targets(cdp_url, timeout)
    if not targets:
        raise CdpError("Chrome no tiene ninguna pestaña abierta")
    on_portal = [t for t in targets if domain in str(t.get("url") or "")]
    target = on_portal[0] if on_portal else targets[0]
    ws_url = str(target["webSocketDebuggerUrl"])
    target_url = str(target.get("url") or "")

    cookies: Dict[str, str] = {}
    for cookie in _cookie_list(ws_url, timeout):
        host = str(cookie.get("domain") or "").lstrip(".").lower()
        name = str(cookie.get("name") or "")
        value = cookie.get("value")
        if not name or value is None:
            continue
        if host == domain or host.endswith("." + domain):
            cookies[name] = str(value)
    if not cookies:
        raise CdpNoSession("ese Chrome no tiene sesión del portal")

    user_agent: Optional[str] = None
    try:
        version = call(ws_url, "Browser.getVersion", timeout=timeout)
        user_agent = str(version.get("userAgent") or "") or None
    except CdpError:
        user_agent = None

    return GrabbedSession(cookies=cookies, user_agent=user_agent, target_url=target_url)
