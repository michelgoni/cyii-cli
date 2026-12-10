"""Command line interface: argument parsing, subcommands and exit codes.

Exit codes: 0 ok, 1 generic error, 2 bad usage, 3 expired session,
4 unexpected page format, 5 blocked or rate limited.
"""

from __future__ import annotations

import argparse
import datetime
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

from . import __version__, auth, cdp, config, contract, portal, reports, store, sync
from .consumption import FetchError, ParseError, RangeError
from .http import Response, Transport, fetch

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_SESSION = 3
EXIT_FORMAT = 4
EXIT_BLOCKED = 5

CAPTURE_HINT = contract.CAPTURE_HINT

DUMP_PAGES = {"consumo": portal.CONSUMPTION_URL, "facturas": portal.INVOICES_URL}

EXIT_CODES_HELP = """\
códigos de salida (para scripts):
  0  todo bien
  1  error genérico: disco, base de datos o red inesperada
  2  uso incorrecto de la CLI
  3  sesión caducada o cookie inválida: captura una nueva
  4  el portal devolvió un HTML o un formato que no se entiende
  5  bloqueado o limitado por el portal: espera y reintenta"""

USAGE_EPILOG = """\
ejemplos, en el orden en que se usan:
  pbpaste | cyii auth set      captura la cookie del navegador (lee de stdin)
  cyii sync --days 7           archiva contratos, consumo y facturas nuevas
  cyii audit                   compara cada factura con el consumo medido

%s""" % EXIT_CODES_HELP

GUIDE_TEXT = """\
cyii — archiva tu consumo, tus lecturas y tus facturas del Canal de Isabel II.

Qué hace
  Baja de la Oficina Virtual lo que ya puedes ver tú (consumo diario y horario,
  lecturas del contador y facturas en PDF) y lo guarda en un SQLite que es tuyo.
  Con ese archivo compara cada factura con el agua que midió el contador y busca
  fugas por el consumo nocturno.

Qué no hace
  Solo lee y descarga: no paga, no tramita, no comunica lecturas y no guarda tu
  contraseña, porque no la pide nunca. No es un proyecto oficial del Canal.

La cookie, en cuatro pasos (una vez, en el navegador)
  1. Abre https://oficinavirtual.canaldeisabelsegunda.es en Chrome e inicia sesión.
  2. ⌥⌘I (DevTools) → pestaña Network → recarga → clic en una petición al dominio.
  3. Copia el valor entero de la cabecera Cookie de Request Headers.
  4. En la terminal:

       pbpaste | cyii auth set
       cyii auth status

  Si no quieres copiar nada, abre Chrome con --remote-debugging-port=9222 (o usa
  el que ya conduce un agente) y ejecuta cyii auth grab: lee las cookies del
  portal, las valida y las guarda, y nunca imprime su valor.

  auth set valida la cookie contra el portal antes de guardarla: si no abre la
  zona privada, no escribe nada y sale con 3. La sesión caduca por inactividad,
  no por reloj: unos 70 minutos sin usarla y deja de valer. Con el keepalive de
  launchd (un ping cada 10 min) se mantiene mientras el Mac esté despierto; tras
  dormir más de una hora hay que capturar otra. El portal no ofrece "Recordarme"
  ni un token que refresque la sesión, así que no hay atajo; eso sí, el job no
  hay que recargarlo: se recupera solo en cuanto captures una cookie nueva.

El flujo normal
  cyii sync      archiva lo nuevo: contratos, consumo y facturas
  cyii audit     compara cada factura con el consumo medido
  cyii leaks     busca consumo nocturno continuo (posible fuga)

Ojo con las horas
  El portal etiqueta cada lectura horaria con la hora del contador, no con la
  del grifo: el cubo 22:00 son las 21:00–22:00. Réstale una hora para leerlo
  como hora de reloj; el total diario hereda ese corte en la medianoche.

Si faltan días
  El portal a veces no sirve un periodo entero (agosto de 2026: del 19 al 2 de
  septiembre no devuelve ni una fila). El CLI no lo rellena: audit lo marca
  "s/d" y leaks devuelve "insufficient". Un hueco no es un fallo del CLI.

Los comandos
  cyii auth       sesión: status, set (cookie a mano), grab (cookie de Chrome)
  cyii sync       archiva contratos, consumo y facturas nuevas
  cyii audit      factura frente a consumo medido
  cyii leaks      detección de fugas
  cyii contract   nombres cortos para los contratos
  cyii debug      volcados de HTML para diagnóstico
  cyii instruct   mapa en JSON para agentes; la skill vive en SKILL.md

Dónde vive todo
  datos     ~/cyii-data/  (cyii.db, invoices/)
  sesión    ~/Library/Application Support/cyii/session.json  (0600)
            en Linux, ~/.config/cyii/session.json
  Nada sale de tu máquina salvo las peticiones al propio portal.

Códigos de salida
  0  todo bien
  1  error genérico
  2  uso incorrecto de la CLI
  3  sesión caducada: captura una cookie nueva
  4  HTML o formato inesperado del portal
  5  bloqueado o limitado: espera y reintenta
"""

AUDIT_COLUMNS = ("periodo", "m³ facturados", "m³ medidos", "desviación", "estimada")

# The portal is hand-built HTML with no API contract: never hammer it.
RATE_LIMIT_SECONDS = 1.0

# Before telling the user the cookie is dead, give the portal a second chance:
# it answers with its login page when it is merely throttling.
RETRY_PAUSE_SECONDS = 3.0


_STATE = {"json": False, "printed": False, "failure": None}

#: Whether --json appears in the raw argv, so a parse failure can still honour it.
_ARGV_JSON = {"requested": False}


class _ArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that keeps the --json contract when parsing fails.

    parse_args raises SystemExit before any handler runs, so without this the
    most common agent mistake -- a typo in a flag -- would exit 2 with an empty
    stdout, which is exactly what the documented contract forbids.
    """

    def error(self, message: str) -> None:
        if _ARGV_JSON["requested"]:
            self.print_usage(sys.stderr)
            print("cyii: %s" % message, file=sys.stderr)
            contract.write(contract.failure(contract.USAGE, message))
            raise SystemExit(EXIT_USAGE)
        super().error(message)


class _VersionAction(argparse.Action):
    """--version that honours --json: an agent asked for a machine answer."""

    def __init__(self, option_strings, **kwargs):
        kwargs.setdefault("nargs", 0)
        kwargs.setdefault("dest", argparse.SUPPRESS)
        kwargs.setdefault("default", argparse.SUPPRESS)
        super().__init__(option_strings, **kwargs)

    def __call__(self, parser, namespace, values, option_string=None):
        if _ARGV_JSON["requested"]:
            contract.write(contract.success({"version": __version__}))
            parser.exit(0)
        print("cyii %s" % __version__)
        parser.exit(0)


def _begin(as_json: bool) -> None:
    """Reset the per-run output state before dispatch."""
    _STATE["json"] = bool(as_json)
    _STATE["printed"] = False
    _STATE["failure"] = None


def _write(payload) -> None:
    """Write one JSON object to stdout; no human text may share that stream."""
    contract.write(payload)
    _STATE["printed"] = True


def _error(
    message: str,
    error_type: str = contract.INTERNAL,
    human_fix=contract.UNSET,
    always: bool = False,
    **extra,
) -> None:
    """Report a human message on stderr and remember the machine-readable error.

    always writes the envelope right away: commands that are JSON by nature
    (leaks) promise it in both success and failure, with or without --json.
    """
    print(f"cyii: {message}", file=sys.stderr)
    _STATE["failure"] = contract.failure(
        error_type, message, human_fix=human_fix, **extra
    )
    if always:
        _write(_STATE["failure"])


def _emit_success(data, always: bool = False) -> None:
    """Emit the success envelope when JSON was asked for (or always, for JSON-only commands)."""
    if _STATE["json"] or always:
        _write(contract.success(data))


def _finish(code: int) -> None:
    """Leave exactly one JSON object on stdout when --json was asked for."""
    if not _STATE["json"] or _STATE["printed"]:
        return
    if code == EXIT_OK:
        _write(contract.success(None))
        return
    payload = _STATE["failure"]
    if payload is None:
        payload = contract.failure(
            contract.type_for_exit(code), "la operación no terminó como se esperaba"
        )
    _write(payload)


def _session_or_exit() -> Tuple[Optional[auth.Session], int]:
    try:
        return auth.load_session(), EXIT_OK
    except auth.SessionMissing as exc:
        _error(f"{exc}; {CAPTURE_HINT}", contract.SESSION_EXPIRED)
        return None, EXIT_SESSION
    except auth.SessionMalformed as exc:
        _error(f"sesión ilegible ({exc}); {CAPTURE_HINT}", contract.SESSION_EXPIRED)
        return None, EXIT_SESSION
    except config.ConfigError as exc:
        _error(str(exc))
        return None, EXIT_ERROR


def _http_failure(action: str, response: Response) -> int:
    if response.status in (403, 429):
        _error(
            f"el portal ha bloqueado o limitado la petición (HTTP {response.status}); espera 30 s",
            contract.RATE_LIMITED,
            status=response.status,
        )
        return EXIT_BLOCKED
    if 300 <= response.status < 400:
        _error(
            "la sesión ha caducado a mitad de la operación; captura una cookie nueva",
            contract.SESSION_EXPIRED,
            status=response.status,
        )
        return EXIT_SESSION
    _error(
        f"{action}: el portal respondió HTTP {response.status}",
        status=response.status,
    )
    return EXIT_ERROR


def _write_private(path: Path, payload: bytes) -> None:
    path.write_bytes(payload)
    os.chmod(path, config.FILE_MODE)


def cmd_auth_status(args: argparse.Namespace) -> int:
    session, code = _session_or_exit()
    if session is None:
        return code

    result = auth.validate_session(session, retry_delay=RETRY_PAUSE_SECONDS)
    if result.status == auth.STATUS_VALID:
        if args.as_json:
            _emit_success({"valid": True, "captured_at": session.captured_at or None})
        elif not args.quiet:
            captured = (
                f", capturada el {session.captured_at}" if session.captured_at else ""
            )
            print(f"sesión válida{captured}")
        return EXIT_OK
    if result.status == auth.STATUS_EXPIRED:
        _error("sesión caducada, captura una cookie nueva", contract.SESSION_EXPIRED)
        return EXIT_SESSION
    if result.status == auth.STATUS_BLOCKED:
        _error(
            f"el portal ha bloqueado o limitado la petición ({result.detail}); espera 30 s",
            contract.RATE_LIMITED,
        )
        return EXIT_BLOCKED

    _error(f"no se pudo validar la sesión: {result.detail}")
    return EXIT_ERROR


def _store_validated_session(session, as_json: bool, extra=None) -> int:
    """Validate a captured session against the portal and save it only if it opens."""
    result = auth.validate_session(session, retry_delay=RETRY_PAUSE_SECONDS)
    if result.status == auth.STATUS_EXPIRED:
        _error(
            "la cookie no abre la zona privada (sesión caducada); no se ha guardado nada",
            contract.SESSION_EXPIRED,
        )
        return EXIT_SESSION
    if result.status == auth.STATUS_BLOCKED:
        _error(
            f"el portal ha bloqueado o limitado la petición ({result.detail}); espera 30 s",
            contract.RATE_LIMITED,
        )
        return EXIT_BLOCKED
    if result.status != auth.STATUS_VALID:
        _error(f"no se pudo validar la cookie: {result.detail}; no se ha guardado nada")
        return EXIT_ERROR

    try:
        path = auth.save_session(session)
    except (config.ConfigError, OSError) as exc:
        _error(f"no se pudo guardar la sesión: {exc}")
        return EXIT_ERROR

    payload = {"saved": True, "path": str(path)}
    payload.update(extra or {})
    if as_json:
        _emit_success(payload)
    else:
        print(f"sesión guardada en {path}")
    return EXIT_OK


def cmd_auth_set(args: argparse.Namespace) -> int:
    if sys.stdin.isatty():
        _error(
            "auth set lee la cookie de stdin (nunca por argumento); usa: pbpaste | cyii auth set",
            contract.USAGE,
        )
        return EXIT_USAGE

    try:
        session = auth.parse_session_payload(sys.stdin.read())
    except auth.SessionMalformed as exc:
        _error(f"entrada no reconocida: {exc}", contract.USAGE)
        return EXIT_USAGE

    return _store_validated_session(session, args.as_json)


def cmd_auth_grab(args: argparse.Namespace) -> int:
    try:
        grabbed = cdp.grab(args.cdp)
    except cdp.CdpNoSession as exc:
        _error(
            f"{exc}; inicia sesión en el portal en ese Chrome y reintenta",
            contract.SESSION_EXPIRED,
            human_fix="inicia sesión en el portal en ese Chrome y ejecuta: cyii auth grab",
        )
        return EXIT_SESSION
    except cdp.CdpError as exc:
        _error(str(exc), contract.CDP_UNAVAILABLE)
        return EXIT_ERROR

    session = auth.Session(
        cookies=grabbed.cookies,
        user_agent=grabbed.user_agent or config.DEFAULT_UA,
        captured_at=auth.now_iso(),
    )
    return _store_validated_session(
        session,
        args.as_json,
        extra={"cookies": len(grabbed.cookies), "target": grabbed.target_url},
    )


def cmd_debug_dump(args: argparse.Namespace) -> int:
    session, code = _session_or_exit()
    if session is None:
        return code

    out_dir = Path(args.out)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _error(f"no se pudo crear {out_dir}: {exc}")
        return EXIT_ERROR

    headers = {"User-Agent": session.user_agent}
    response = fetch(DUMP_PAGES[args.page], cookies=session.cookies, headers=headers)
    if response.status != 200:
        return _http_failure(f"no se pudo descargar {args.page}", response)

    files = []
    page_path = out_dir / f"{args.page}_page.html"
    _write_private(page_path, response.body)
    files.append({"path": str(page_path), "bytes": len(response.body)})
    if not args.as_json:
        print(f"guardado {page_path} ({len(response.body)} bytes)")

    if args.page != "consumo":
        _emit_success({"page": args.page, "files": files})
        return EXIT_OK

    try:
        csv_url = portal.find_export_csv_url(response.text)
    except portal.FormatError as exc:
        _error(
            f"{exc}; se ha guardado solo el HTML",
            contract.UNEXPECTED_FORMAT,
            files=files,
        )
        return EXIT_FORMAT

    time.sleep(RATE_LIMIT_SECONDS)
    csv_response = fetch(csv_url, cookies=session.cookies, headers=headers)
    if csv_response.status != 200:
        return _http_failure("no se pudo descargar el CSV de consumo", csv_response)
    if "text/csv" not in csv_response.header("content-type"):
        _error(
            "la descarga de consumo no es CSV "
            f"(Content-Type: {csv_response.header('content-type') or 'ausente'})",
            contract.UNEXPECTED_FORMAT,
            files=files,
        )
        return EXIT_FORMAT

    csv_path = out_dir / "consumo.csv"
    _write_private(csv_path, csv_response.body)
    files.append({"path": str(csv_path), "bytes": len(csv_response.body)})
    if not args.as_json:
        print(f"guardado {csv_path} ({len(csv_response.body)} bytes)")
    _emit_success({"page": args.page, "files": files})
    return EXIT_OK


def cmd_sync(args: argparse.Namespace) -> int:
    if args.days < 1:
        _error("el número de días debe ser al menos 1", contract.USAGE)
        return EXIT_USAGE

    session, code = _session_or_exit()
    if session is None:
        return code

    def _persist_rotated(cookies: dict) -> None:
        auth.apply_rotated(session, cookies)

    transport = Transport(
        session.cookies,
        session.user_agent,
        on_cookies=_persist_rotated,
    )
    try:
        conn = store.connect(config.db_path())
    except (store.SchemaError, sqlite3.Error) as exc:
        _error(f"no se pudo abrir {config.db_path()}: {exc}")
        return EXIT_ERROR

    try:
        summary = sync.run_sync(
            transport, conn, days=args.days, force=args.force
        )
    except FetchError as exc:
        _error(str(exc), contract.type_for_exit(exc.exit_code))
        return exc.exit_code
    except portal.FormatError as exc:
        _error(str(exc), contract.UNEXPECTED_FORMAT)
        return EXIT_FORMAT
    except ParseError as exc:
        _error(str(exc), contract.UNEXPECTED_FORMAT)
        return EXIT_FORMAT
    except RangeError as exc:
        _error(str(exc), contract.USAGE)
        return EXIT_USAGE
    except (sqlite3.Error, OSError) as exc:
        _error(f"no se pudieron guardar los datos: {exc}")
        return EXIT_ERROR
    finally:
        conn.close()

    if args.as_json:
        _emit_success(summary.as_dict())
    elif not (args.quiet and not summary.has_news()):
        print(summary.summary_line())
    return EXIT_OK


def _decimal(value: float, digits: int = 2) -> str:
    """Spanish decimal comma for the human report; JSON keeps dots."""
    return ("%%.%df" % digits) % value


def _es(value: float, digits: int = 2) -> str:
    return _decimal(value, digits).replace(".", ",")


def _deviation(value: Optional[float], lower_bound: bool = False) -> str:
    if value is None:
        return "s/d"
    sign = "+" if value > 0 else ""
    text = sign + _es(value, 1) + " %"
    return "≥ " + text if lower_bound else text


def _audit_line(audit: reports.InvoiceAudit) -> str:
    period = "%s - %s" % (
        audit.period_start.strftime("%d/%m/%Y"),
        audit.period_end.strftime("%d/%m/%Y"),
    )
    measured = _es(audit.measured_m3) if audit.days_measured else "—"
    return "%-23s  %13s  %10s  %10s  %8s" % (
        period,
        _es(audit.billed_m3),
        measured,
        _deviation(audit.deviation_pct, audit.deviation_lower_bound),
        "sí" if audit.estimated else "no",
    )


def _audit_summary(audits: List[reports.InvoiceAudit]) -> str:
    flagged = sum(1 for audit in audits if audit.flagged)
    incomplete = sum(
        1 for audit in audits if not audit.complete and not audit.flagged
    )
    total = len(audits)
    line = "%d %s, %d con desviación > %s %%" % (
        total,
        "factura" if total == 1 else "facturas",
        flagged,
        _es(reports.DEVIATION_TOLERANCE_PCT, 1),
    )
    if incomplete:
        line += ", %d sin lecturas suficientes" % incomplete
    return line


def cmd_consumption(args: argparse.Namespace) -> int:
    """Sum the archived consumption. Reads the file: no session, no network."""
    if args.days < 1:
        _error("el número de días debe ser al menos 1", contract.USAGE)
        return EXIT_USAGE
    if args.days > reports.MAX_CONSUMPTION_DAYS:
        _error("como máximo %d días" % reports.MAX_CONSUMPTION_DAYS, contract.USAGE)
        return EXIT_USAGE

    path = config.db_path()
    if not path.exists():
        _error(
            "no hay nada archivado en %s; ejecuta cyii sync primero" % path,
            contract.NO_DATA,
        )
        return EXIT_ERROR

    try:
        conn = store.connect(path)
    except (store.SchemaError, sqlite3.Error) as exc:
        _error("no se pudo abrir %s: %s" % (path, exc))
        return EXIT_ERROR

    try:
        known = store.list_contracts(conn)
        if not known:
            _error(
                "no hay contratos archivados; ejecuta cyii sync primero",
                contract.NO_DATA,
            )
            return EXIT_ERROR
        if args.contract is not None:
            contract_id = _resolve_contract(conn, args.contract)
            if contract_id is _AMBIGUOUS:
                return EXIT_USAGE
            if not store.contracts_matching(conn, str(args.contract)):
                _error(
                    "no hay ningún contrato con id o alias %r" % args.contract,
                    contract.USAGE,
                )
                return EXIT_USAGE
        elif len(known) == 1:
            contract_id = known[0][0]
        else:
            _error(
                "hay %d contratos; indica cuál con --contract ID" % len(known),
                contract.USAGE,
            )
            return EXIT_USAGE
        summary = reports.consumption_summary(conn, contract_id, days=args.days)
        alias = store.alias_map(conn).get(str(contract_id))
    except sqlite3.Error as exc:
        _error("no se pudo leer el archivo: %s" % exc)
        return EXIT_ERROR
    finally:
        conn.close()

    if not summary.days:
        _error(
            "no hay lecturas de ese contrato en los últimos %d días; ejecuta cyii sync primero"
            % args.days,
            contract.NO_DATA,
        )
        return EXIT_ERROR

    if args.as_json:
        _emit_success(summary.as_dict(alias=alias, breakdown=args.breakdown))
        return EXIT_OK

    print("periodo   %s - %s  (%d días)" % (
        summary.period_start.strftime("%d/%m/%Y"),
        summary.period_end.strftime("%d/%m/%Y"),
        summary.days_requested,
    ))
    print("total     %s m³" % _es(summary.total_m3, 3))
    print("media     %s m³/día" % _es(summary.daily_avg_m3, 3))
    print("%d días con dato, %d sin dato" % (summary.days_with_data, summary.days_without_data))

    if args.breakdown:
        seen = {item.day: item for item in summary.days}
        print("%-12s %10s" % ("día", "m³"))
        for offset in range(summary.days_requested):
            day = summary.period_start + datetime.timedelta(days=offset)
            item = seen.get(day)
            value = _es(item.m3, 3) if item else "—"
            print("%-12s %10s" % (day.strftime("%d/%m/%Y"), value))
    return EXIT_OK


def cmd_audit(args: argparse.Namespace) -> int:
    path = config.db_path()
    if not path.exists():
        _error(
            "no hay nada archivado en %s; ejecuta cyii sync primero" % path,
            contract.NO_DATA,
        )
        return EXIT_ERROR

    try:
        conn = store.connect(path)
    except (store.SchemaError, sqlite3.Error) as exc:
        _error("no se pudo abrir %s: %s" % (path, exc))
        return EXIT_ERROR

    try:
        contract_id = _resolve_contract(conn, args.contract)
        if contract_id is _AMBIGUOUS:
            return EXIT_USAGE
        if (
            contract_id is not None
            and not store.contracts_matching(conn, str(args.contract))
            and not store.has_invoices_for(conn, contract_id)
        ):
            _error(
                "no hay ningún contrato con id o alias %r" % args.contract,
                contract.USAGE,
            )
            return EXIT_USAGE
        audits = reports.audit_invoices(conn, contract_id=contract_id)
    except sqlite3.Error as exc:
        _error("no se pudo leer el archivo: %s" % exc)
        return EXIT_ERROR
    finally:
        conn.close()

    if not audits:
        _error(
            "no hay facturas que auditar; ejecuta cyii sync primero",
            contract.NO_DATA,
        )
        return EXIT_ERROR

    if args.as_json:
        _emit_success(
            {
                "tolerance_pct": reports.DEVIATION_TOLERANCE_PCT,
                "invoices": [audit.as_dict() for audit in audits],
            }
        )
        return EXIT_OK

    print("%-23s  %13s  %10s  %10s  %8s" % AUDIT_COLUMNS)
    for audit in audits:
        print(_audit_line(audit))
    print(_audit_summary(audits))
    return EXIT_OK


def cmd_leaks(args: argparse.Namespace) -> int:
    if args.days < reports.LEAK_CONSECUTIVE_DAYS:
        _error(
            "hacen falta al menos %d días consecutivos para detectar una fuga"
            % reports.LEAK_CONSECUTIVE_DAYS,
            contract.USAGE,
            always=True,
        )
        return EXIT_USAGE
    if args.days > reports.MAX_LEAK_DAYS:
        _error(
            "como máximo %d días de lectura horaria" % reports.MAX_LEAK_DAYS,
            contract.USAGE,
            always=True,
        )
        return EXIT_USAGE

    path = config.db_path()
    if not path.exists():
        _error(
            "no hay nada archivado en %s; ejecuta cyii sync primero" % path,
            contract.NO_DATA,
            always=True,
        )
        return EXIT_ERROR

    try:
        conn = store.connect(path)
    except (store.SchemaError, sqlite3.Error) as exc:
        _error("no se pudo abrir %s: %s" % (path, exc), always=True)
        return EXIT_ERROR

    try:
        if not reports.archived_contracts(conn):
            _error(
                "no hay contratos archivados; ejecuta cyii sync primero",
                contract.NO_DATA,
                always=True,
            )
            return EXIT_ERROR
        leaks = reports.detect_leaks(conn, days=args.days)
        aliases = store.alias_map(conn)
    except sqlite3.Error as exc:
        _error("no se pudo leer el archivo: %s" % exc, always=True)
        return EXIT_ERROR
    finally:
        conn.close()

    # leaks is JSON by nature: the envelope is always emitted and --json is a no-op.
    _emit_success(
        [leak.as_dict(aliases.get(leak.contract_id)) for leak in leaks],
        always=True,
    )
    return EXIT_OK


_AMBIGUOUS = object()


def _resolve_contract(conn, value):
    """Turn a contract id or alias into the id it names, if any.

    Returns the value unchanged when nothing matches (an id that predates the
    contracts table still filters invoices), and a sentinel when one alias
    names several contracts.
    """
    if value is None:
        return None
    matches = store.contracts_matching(conn, value)
    if len(matches) > 1:
        _error(
            "el alias %r lo usan %d contratos; usa el id" % (value, len(matches)),
            contract.AMBIGUOUS_CONTRACT,
            candidates=matches,
        )
        return _AMBIGUOUS
    return matches[0] if matches else value


def cmd_contract_alias(args: argparse.Namespace) -> int:
    if args.clear and args.name:
        _error("usa un nombre o --clear, no los dos", contract.USAGE)
        return EXIT_USAGE
    if not args.clear and not args.name:
        _error("falta el nombre: cyii contract alias casa", contract.USAGE)
        return EXIT_USAGE

    path = config.db_path()
    if not path.exists():
        _error(
            "no hay nada archivado en %s; ejecuta cyii sync primero" % path,
            contract.NO_DATA,
        )
        return EXIT_ERROR

    try:
        conn = store.connect(path)
    except (store.SchemaError, sqlite3.Error) as exc:
        _error("no se pudo abrir %s: %s" % (path, exc))
        return EXIT_ERROR

    alias = None if args.clear else " ".join(args.name)
    try:
        known = store.list_contracts(conn)
        if not known:
            _error(
                "no hay contratos archivados; ejecuta cyii sync primero",
                contract.NO_DATA,
            )
            return EXIT_ERROR
        if args.contract is not None:
            contract_id = _resolve_contract(conn, args.contract)
            if contract_id is _AMBIGUOUS:
                return EXIT_USAGE
            if contract_id == args.contract and not store.contracts_matching(
                conn, args.contract
            ):
                _error(
                    "no hay ningún contrato con id o alias %r" % args.contract,
                    contract.USAGE,
                )
                return EXIT_USAGE
        elif len(known) == 1:
            contract_id = known[0][0]
        else:
            _error(
                "hay %d contratos; indica cuál con --contract ID" % len(known),
                contract.USAGE,
            )
            return EXIT_USAGE
        store.set_alias(conn, contract_id, alias)
    except sqlite3.Error as exc:
        _error("no se pudo guardar el alias: %s" % exc)
        return EXIT_ERROR
    finally:
        conn.close()

    if args.as_json:
        _emit_success({"alias": alias})
    else:
        print("alias borrado" if alias is None else "alias guardado: %s" % alias)
    return EXIT_OK


INSTRUCT_FLOWS = [
    "auth grab: lee la cookie de un Chrome con --remote-debugging-port y la valida; no hay que copiar nada",
    "auth set: una persona captura la cookie del navegador; es el único paso que no puede hacer un agente",
    "sync: archiva contratos, consumo y facturas; necesita la cookie y red",
    "consumption: suma el consumo de un rango sin red, con la media y los huecos",
    "audit: compara cada factura con el consumo medido; funciona sin red",
    "leaks: busca consumo nocturno continuo; funciona sin red",
]

INSTRUCT_RULES = [
    "El CLI es de solo lectura contra el portal: no paga, no tramita y no comunica lecturas.",
    "Nunca imprimas una cookie ni la pegues en el chat: auth set la lee de stdin y auth grab de Chrome.",
    "Con exit 3 el type es session_expired: pide a la persona una cookie nueva, no reintentes.",
    "Con retryable true, espera 30 s y reintenta una vez.",
    "Sin archivo, el type es no_data: ejecuta cyii sync primero.",
    "ok true significa que el comando corrió, no que los datos estén completos: mira complete, days_measured e insufficient.",
    "Los JSON de audit y leaks llevan el número de contrato: no los reproduzcas en el chat.",
]


def _subparsers(parser: argparse.ArgumentParser):
    """The subparsers action of a parser, if it has one."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    return None


def _options(parser: argparse.ArgumentParser) -> List[dict]:
    """Machine-readable options of one command, without the shared --json."""
    options = []
    for action in parser._actions:
        if action.dest in ("help", "version", "as_json") or not action.option_strings:
            continue
        options.append({"flag": action.option_strings[0], "takes_value": action.nargs != 0})
    return options


def _positionals(parser: argparse.ArgumentParser) -> List[dict]:
    return [
        {
            "name": action.dest,
            "optional": action.nargs in ("*", "?", argparse.REMAINDER),
        }
        for action in parser._actions
        if not action.option_strings and action.dest != "help"
    ]


def _walk_commands(parser: argparse.ArgumentParser, prefix: Tuple[str, ...] = ()) -> List[dict]:
    """Walk build_parser() and describe every runnable command."""
    subparsers = _subparsers(parser)
    if subparsers is None:
        return []
    entries = []
    for name, subparser in subparsers.choices.items():
        path = prefix + (name,)
        if subparser.get_default("func") is None:
            entries.extend(_walk_commands(subparser, path))
            continue
        entries.append(
            {
                "name": " ".join(path),
                "description": subparser.description or "",
                "options": _options(subparser),
                "positionals": _positionals(subparser),
            }
        )
    return entries


def cmd_instruct(args: argparse.Namespace) -> int:
    """Publish the CLI map. Static: no session, no archive and no network."""
    del args
    _emit_success(
        {
            "commands": _walk_commands(build_parser()),
            "error_types": contract.error_types(),
            "flows": INSTRUCT_FLOWS,
            "rules": INSTRUCT_RULES,
        },
        always=True,
    )
    return EXIT_OK


def cmd_guide(args: argparse.Namespace) -> int:
    if args.as_json:
        _emit_success({"guide": GUIDE_TEXT})
    else:
        print(GUIDE_TEXT, end="")
    return EXIT_OK


def _json_parent() -> _ArgumentParser:
    """Shared --json flag so it may appear before or after the subcommand.

    ``default=SUPPRESS`` keeps a subparser from overwriting the value the main
    parser already captured: without it, ``cyii --json audit`` would lose it.
    """
    parent = _ArgumentParser(add_help=False)
    parent.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        default=argparse.SUPPRESS,
        help="salida legible por máquina (un único objeto JSON en stdout)",
    )
    return parent


def build_parser() -> argparse.ArgumentParser:
    common = _json_parent()
    parser = _ArgumentParser(
        prog="cyii",
        parents=[common],
        description="Archiva consumo y facturas de la Oficina Virtual del Canal de Isabel II.",
        epilog=USAGE_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version",
        action=_VersionAction,
        help="show program's version number and exit",
    )
    commands = parser.add_subparsers(dest="command")

    auth_parser = commands.add_parser(
        "auth",
        parents=[common],
        help="gestiona la sesión del portal",
        description=(
            "Gestiona la sesión del portal: status dice si la cookie guardada sigue "
            "viva, set guarda una cookie capturada del navegador y grab la lee de un "
            "Chrome con el depurador abierto. El CLI no pide nunca la contraseña."
        ),
    )
    auth_commands = auth_parser.add_subparsers(dest="auth_command")

    status_parser = auth_commands.add_parser(
        "status",
        parents=[common],
        help="comprueba si la sesión guardada sigue viva",
        description=(
            "Comprueba contra el portal si la cookie guardada sigue abriendo la zona "
            "privada. Sale con 0 si la sesión funciona y con 3 si hay que capturar "
            "otra."
        ),
    )
    status_parser.add_argument(
        "--quiet", action="store_true", help="no imprime nada si la sesión es válida"
    )
    status_parser.set_defaults(func=cmd_auth_status)

    set_parser = auth_commands.add_parser(
        "set",
        parents=[common],
        help="valida y guarda una cookie capturada (lee de stdin)",
        description=(
            "Lee una cookie de stdin (nunca por argumento, para no dejarla en el "
            "historial del shell), la valida contra el portal y solo la guarda si "
            "abre la zona privada."
        ),
    )
    set_parser.set_defaults(func=cmd_auth_set)

    grab_parser = auth_commands.add_parser(
        "grab",
        parents=[common],
        help="lee la cookie de un Chrome con el depurador abierto",
        description=(
            "Pide a un Chrome abierto con --remote-debugging-port las cookies del "
            "portal, las valida contra la zona privada y las guarda, sin copiar la "
            "cabecera a mano. Nunca imprime el valor de la cookie."
        ),
    )
    grab_parser.add_argument(
        "--cdp",
        default=cdp.DEFAULT_CDP_URL,
        metavar="URL",
        help="endpoint del depurador de Chrome (por defecto %s)"
        % cdp.DEFAULT_CDP_URL,
    )
    grab_parser.set_defaults(func=cmd_auth_grab)

    debug_parser = commands.add_parser(
        "debug",
        parents=[common],
        help="herramientas de diagnóstico",
        description="Herramientas de diagnóstico para cuando el portal cambia de forma.",
    )
    debug_commands = debug_parser.add_subparsers(dest="debug_command")

    dump_parser = debug_commands.add_parser(
        "dump",
        parents=[common],
        help="guarda el HTML (y el CSV) de una página del portal para diagnóstico",
        description=(
            "Guarda el HTML de una página del portal, y el CSV de consumo si la "
            "página lo sirve, para compararlo con los fixtures. Nunca imprime la "
            "cookie."
        ),
    )
    dump_parser.add_argument("--page", required=True, choices=sorted(DUMP_PAGES))
    dump_parser.add_argument("--out", default="fixtures-local")
    dump_parser.set_defaults(func=cmd_debug_dump)

    sync_parser = commands.add_parser(
        "sync",
        parents=[common],
        help="archiva contratos, consumo y facturas nuevas",
        description=(
            "Archiva contratos, los últimos días de consumo (diario y horario) y las "
            "facturas nuevas. Repetirlo en seguida no duplica nada."
        ),
    )
    sync_parser.add_argument(
        "--days",
        type=int,
        default=sync.DEFAULT_DAYS,
        help="días de consumo a revisar (por defecto %d)" % sync.DEFAULT_DAYS,
    )
    sync_parser.add_argument(
        "--quiet", action="store_true", help="no imprime nada si no hay novedades"
    )
    sync_parser.add_argument(
        "--force", action="store_true", help="reescribe lecturas y PDFs ya guardados"
    )
    sync_parser.set_defaults(func=cmd_sync)

    consumption_parser = commands.add_parser(
        "consumption",
        parents=[common],
        help="suma el consumo archivado de los últimos días",
        description=(
            "Suma el consumo diario archivado de los últimos días, con la media y "
            "los días sin lectura. Funciona sin red y sin sesión: lee el archivo."
        ),
    )
    consumption_parser.add_argument(
        "--days",
        type=int,
        default=reports.DEFAULT_CONSUMPTION_DAYS,
        help="días a sumar, contando hoy (por defecto %d)" % reports.DEFAULT_CONSUMPTION_DAYS,
    )
    consumption_parser.add_argument(
        "--contract",
        metavar="ID|ALIAS",
        help="de qué contrato (si hay más de uno)",
    )
    consumption_parser.add_argument(
        "--breakdown",
        action="store_true",
        help="desglose día a día, con los huecos marcados",
    )
    consumption_parser.set_defaults(func=cmd_consumption)

    audit_parser = commands.add_parser(
        "audit",
        parents=[common],
        help="compara cada factura con el consumo medido de su periodo",
        description=(
            "Compara cada factura archivada con la suma del consumo medido de su "
            "periodo y marca las desviaciones de más del 5 %."
        ),
    )
    audit_parser.add_argument(
        "--contract", metavar="ID", help="audita solo las facturas de un contrato"
    )
    audit_parser.set_defaults(func=cmd_audit)

    leaks_parser = commands.add_parser(
        "leaks",
        parents=[common],
        help="detecta consumo nocturno continuo (posible fuga)",
        description=(
            "Busca consumo nocturno continuo, que es como se ve una fuga: el mínimo "
            "horario entre las 02:00 y las 05:00 durante 7 días seguidos."
        ),
    )
    leaks_parser.add_argument(
        "--days",
        type=int,
        default=reports.DEFAULT_LEAK_DAYS,
        help="días de lectura horaria a revisar (por defecto %d)"
        % reports.DEFAULT_LEAK_DAYS,
    )
    leaks_parser.set_defaults(func=cmd_leaks)

    contract_parser = commands.add_parser(
        "contract",
        parents=[common],
        help="gestiona los contratos archivados",
        description="Gestiona los contratos archivados, sobre todo sus nombres cortos.",
    )
    contract_commands = contract_parser.add_subparsers(dest="contract_command")

    alias_parser = contract_commands.add_parser(
        "alias",
        parents=[common],
        help="pon un nombre corto a un contrato",
        description=(
            "Pone un nombre corto (casa) a un contrato para no ver su número; con "
            "--clear lo borra."
        ),
    )
    alias_parser.add_argument("name", nargs="*", help="nombre a mostrar, p. ej. casa")
    alias_parser.add_argument(
        "--contract", metavar="ID|ALIAS", help="a qué contrato (si hay más de uno)"
    )
    alias_parser.add_argument(
        "--clear", action="store_true", help="borra el nombre guardado"
    )
    alias_parser.set_defaults(func=cmd_contract_alias)

    instruct_parser = commands.add_parser(
        "instruct",
        parents=[common],
        help="publica el mapa del CLI para agentes (JSON)",
        description=(
            "Publica en JSON lo que un agente necesita para usar el CLI: comandos y "
            "opciones, tipos de error, el flujo y las reglas. Es estático: no toca la "
            "sesión ni la base de datos."
        ),
    )
    instruct_parser.set_defaults(func=cmd_instruct)

    guide_parser = commands.add_parser(
        "guide",
        parents=[common],
        help="explica el CLI sin conexión, como un manual corto",
        description=(
            "Explica el CLI entero sin conexión y sin abrir el README: qué hace, la "
            "cookie en cuatro pasos, el flujo sync → audit → leaks y los códigos de "
            "salida."
        ),
    )
    guide_parser.set_defaults(func=cmd_guide)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    _ARGV_JSON["requested"] = "--json" in raw
    parser = build_parser()
    args = parser.parse_args(argv)

    as_json = bool(getattr(args, "as_json", False))
    args.as_json = as_json
    _begin(as_json)

    handler = getattr(args, "func", None)
    if handler is None:
        parser.print_help(sys.stderr)
        _error("falta un comando", contract.USAGE)
        code = EXIT_USAGE
    else:
        try:
            code = handler(args)
        except Exception as exc:  # last resort: never print a traceback that may embed a secret
            _error(f"error inesperado ({type(exc).__name__}); revisa la sesión y reintenta")
            code = EXIT_ERROR

    _finish(code)
    return code
