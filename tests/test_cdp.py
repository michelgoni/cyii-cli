"""Tests for ``cyii auth grab`` and the small CDP client behind it.

A fake Chrome speaks just enough DevTools Protocol: the HTTP target list, the
WebSocket handshake and one command per frame. That covers what the real client
does (masked client frames, unmasked server frames) without a browser.
"""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading

import pytest

from cyii import auth, cdp, cli, config, contract

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
PORTAL_PAGE = "https://oficinavirtual.canaldeisabelsegunda.es/group/ovir/consumo"
SECRET = "SEKRET-jsession-value"


def _read_exactly(conn, count):
    data = b""
    while len(data) < count:
        chunk = conn.recv(count - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return data


def _read_frame(conn):
    first, second = _read_exactly(conn, 2)
    length = second & 0x7F
    if length == 126:
        length = struct.unpack("!H", _read_exactly(conn, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _read_exactly(conn, 8))[0]
    mask = _read_exactly(conn, 4) if second & 0x80 else b""
    payload = _read_exactly(conn, length) if length else b""
    if mask:
        payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    return first & 0x0F, payload


def _write_text(conn, text):
    payload = text.encode("utf-8")
    header = bytearray([0x81])
    if len(payload) < 126:
        header.append(len(payload))
    elif len(payload) < 65536:
        header.append(126)
        header += struct.pack("!H", len(payload))
    else:
        header.append(127)
        header += struct.pack("!Q", len(payload))
    conn.sendall(bytes(header) + payload)


class FakeChrome:
    """One HTTP endpoint plus a WebSocket, answering the calls ``grab`` makes."""

    def __init__(self, cookies, user_agent="Mozilla/5.0 FakeChrome/1.0", pages=None):
        self.cookies = cookies
        self.user_agent = user_agent
        self.pages = pages if pages is not None else [PORTAL_PAGE]
        self._stop = threading.Event()
        self.server = socket.socket()
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(4)
        self.port = self.server.getsockname()[1]
        self.server.settimeout(0.2)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    @property
    def url(self):
        return "http://127.0.0.1:%d" % self.port

    @property
    def ws_url(self):
        return "ws://127.0.0.1:%d/devtools/page/1" % self.port

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    def close(self):
        self._stop.set()
        self._thread.join(timeout=3)
        self.server.close()

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                self._handle(conn)
            finally:
                conn.close()

    def _handle(self, conn):
        conn.settimeout(5)
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            chunk = conn.recv(4096)
            if not chunk:
                return
            head += chunk
        request_line = head.split(b"\r\n", 1)[0].decode("latin-1")

        if request_line.startswith("GET /json/list"):
            targets = [
                {"type": "page", "url": url, "webSocketDebuggerUrl": self.ws_url}
                for url in self.pages
            ]
            body = json.dumps(targets).encode("utf-8")
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b"Content-Length: %d\r\n\r\n" % len(body) + body
            )
            return

        headers = {}
        for line in head.decode("latin-1").split("\r\n")[1:]:
            if ":" in line:
                name, _, value = line.partition(":")
                headers[name.strip().lower()] = value.strip()
        accept = base64.b64encode(
            hashlib.sha1(
                (headers.get("sec-websocket-key", "") + GUID).encode("ascii")
            ).digest()
        ).decode("ascii")
        conn.sendall(
            (
                "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                "Connection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n" % accept
            ).encode("ascii")
        )
        while True:
            try:
                opcode, payload = _read_frame(conn)
            except ConnectionError:
                return
            if opcode == 0x8:
                return
            if opcode != 0x1:
                continue
            message = json.loads(payload)
            result = self._result(message.get("method"))
            if result is None:
                _write_text(
                    conn,
                    json.dumps(
                        {
                            "id": message.get("id"),
                            "error": {"message": "unknown method"},
                        }
                    ),
                )
                continue
            _write_text(conn, json.dumps({"id": message.get("id"), "result": result}))

    def _result(self, method):
        if method in ("Network.getAllCookies", "Storage.getCookies"):
            return {"cookies": self.cookies}
        if method == "Browser.getVersion":
            return {"product": "FakeChrome/1.0", "userAgent": self.user_agent}
        return None


def _cookie(name, value, domain):
    return {"name": name, "value": value, "domain": domain}


def _dead_url():
    """A port nothing listens on."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return "http://127.0.0.1:%d" % port


def test_grab_keeps_only_the_portal_cookies():
    cookies = [
        _cookie("JSESSIONID", SECRET, ".canaldeisabelsegunda.es"),
        _cookie("LB_COOKIE", "node=1", "oficinavirtual.canaldeisabelsegunda.es"),
        _cookie("COOKIE_SUPPORT", "true", ".canaldeisabelsegunda.es"),
        _cookie("GUEST_LANGUAGE_ID", "es_ES", ".canaldeisabelsegunda.es"),
        _cookie("_ga", "GA1.1", ".google.com"),
        _cookie("NID", "other", "google.com"),
    ]

    with FakeChrome(cookies) as chrome:
        grabbed = cdp.grab(chrome.url)

    assert grabbed.cookies == {
        "JSESSIONID": SECRET,
        "LB_COOKIE": "node=1",
        "COOKIE_SUPPORT": "true",
        "GUEST_LANGUAGE_ID": "es_ES",
    }
    assert grabbed.user_agent == "Mozilla/5.0 FakeChrome/1.0"
    assert "canaldeisabelsegunda.es" in grabbed.target_url


def test_grab_ignores_a_lookalike_domain():
    cookies = [_cookie("JSESSIONID", SECRET, ".notcanaldeisabelsegunda.es")]

    with FakeChrome(cookies) as chrome:
        with pytest.raises(cdp.CdpNoSession):
            cdp.grab(chrome.url)


def test_grab_fails_cleanly_when_nothing_is_listening():
    with pytest.raises(cdp.CdpError):
        cdp.grab(_dead_url(), timeout=2)


def test_auth_grab_saves_the_session_without_printing_the_cookie(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setattr(config, "session_path", lambda: tmp_path / "session.json")
    monkeypatch.setattr(
        auth,
        "validate_session",
        lambda session, **kwargs: auth.ValidationResult(auth.STATUS_VALID, 200),
    )
    cookies = [_cookie("JSESSIONID", SECRET, ".canaldeisabelsegunda.es")]

    with FakeChrome(cookies) as chrome:
        code = cli.main(["auth", "grab", "--cdp", chrome.url, "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert code == cli.EXIT_OK
    assert payload["ok"] is True
    assert payload["data"]["saved"] is True
    assert payload["data"]["cookies"] == 1
    assert SECRET not in captured.out + captured.err
    saved = json.loads((tmp_path / "session.json").read_text(encoding="utf-8"))
    assert saved["cookies"]["JSESSIONID"] == SECRET


def test_auth_grab_without_a_portal_session_exits_3(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "session_path", lambda: tmp_path / "session.json")
    cookies = [_cookie("_ga", "GA1.1", ".google.com")]

    with FakeChrome(cookies) as chrome:
        code = cli.main(["auth", "grab", "--cdp", chrome.url, "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == cli.EXIT_SESSION
    assert payload["error"]["type"] == contract.SESSION_EXPIRED
    assert not (tmp_path / "session.json").exists()


def test_auth_grab_without_chrome_reports_cdp_unavailable(capsys):
    code = cli.main(["auth", "grab", "--cdp", _dead_url(), "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == cli.EXIT_ERROR
    assert payload["error"]["type"] == contract.CDP_UNAVAILABLE
    assert payload["error"]["human_fix"]
