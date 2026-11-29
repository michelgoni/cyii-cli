"""Command line interface: argument parsing, subcommands and exit codes.

Exit codes: 0 ok, 1 generic error, 2 bad usage, 3 expired session,
4 unexpected page format, 5 blocked or rate limited.
"""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import auth, config

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_SESSION = 3
EXIT_FORMAT = 4
EXIT_BLOCKED = 5

CAPTURE_HINT = (
    "captura una cookie nueva del navegador y ejecuta: pbpaste | cyii auth set"
)


def _error(message: str) -> None:
    print(f"cyii: {message}", file=sys.stderr)


def cmd_auth_status(args: argparse.Namespace) -> int:
    del args
    try:
        session = auth.load_session()
    except auth.SessionMissing as exc:
        _error(f"{exc}; {CAPTURE_HINT}")
        return EXIT_SESSION
    except auth.SessionMalformed as exc:
        _error(f"sesión ilegible ({exc}); {CAPTURE_HINT}")
        return EXIT_SESSION
    except config.ConfigError as exc:
        _error(str(exc))
        return EXIT_ERROR

    result = auth.validate_session(session)
    if result.status == auth.STATUS_VALID:
        captured = f", capturada el {session.captured_at}" if session.captured_at else ""
        print(f"sesión válida{captured}")
        return EXIT_OK
    if result.status == auth.STATUS_EXPIRED:
        _error("sesión caducada, captura una cookie nueva")
        return EXIT_SESSION
    if result.status == auth.STATUS_BLOCKED:
        _error(f"el portal ha bloqueado o limitado la petición ({result.detail}); espera 30 s")
        return EXIT_BLOCKED

    _error(f"no se pudo validar la sesión: {result.detail}")
    return EXIT_ERROR


def cmd_auth_set(args: argparse.Namespace) -> int:
    del args
    if sys.stdin.isatty():
        _error("auth set lee la cookie de stdin (nunca por argumento); usa: pbpaste | cyii auth set")
        return EXIT_USAGE

    try:
        session = auth.parse_session_payload(sys.stdin.read())
    except auth.SessionMalformed as exc:
        _error(f"entrada no reconocida: {exc}")
        return EXIT_USAGE

    result = auth.validate_session(session)
    if result.status == auth.STATUS_EXPIRED:
        _error("la cookie no abre la zona privada (sesión caducada); no se ha guardado nada")
        return EXIT_SESSION
    if result.status == auth.STATUS_BLOCKED:
        _error(f"el portal ha bloqueado o limitado la petición ({result.detail}); espera 30 s")
        return EXIT_BLOCKED
    if result.status != auth.STATUS_VALID:
        _error(f"no se pudo validar la cookie: {result.detail}; no se ha guardado nada")
        return EXIT_ERROR

    try:
        path = auth.save_session(session)
    except (config.ConfigError, OSError) as exc:
        _error(f"no se pudo guardar la sesión: {exc}")
        return EXIT_ERROR

    print(f"sesión guardada en {path}")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cyii",
        description="Archiva consumo y facturas de la Oficina Virtual del Canal de Isabel II.",
    )
    commands = parser.add_subparsers(dest="command")

    auth_parser = commands.add_parser("auth", help="gestiona la sesión del portal")
    auth_commands = auth_parser.add_subparsers(dest="auth_command")

    status_parser = auth_commands.add_parser(
        "status", help="comprueba si la sesión guardada sigue viva"
    )
    status_parser.set_defaults(func=cmd_auth_status)

    set_parser = auth_commands.add_parser(
        "set", help="valida y guarda una cookie capturada (lee de stdin)"
    )
    set_parser.set_defaults(func=cmd_auth_set)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    handler = getattr(args, "func", None)
    if handler is None:
        parser.print_help(sys.stderr)
        return EXIT_USAGE

    try:
        return handler(args)
    except Exception as exc:  # last resort: never print a traceback that may embed a secret
        _error(f"error inesperado ({type(exc).__name__}); revisa la sesión y reintenta")
        return EXIT_ERROR
