"""Read-only queries shared by the CLI commands and the MCP server.

Each function takes the archive path, opens it, and returns exactly the payload
the CLI puts in ``data`` with ``--json``. A failure raises ``QueryError`` with
the contract error type, so the CLI maps it to an exit code and the MCP server
to a tool error without either of them re-implementing the rules.

Nothing here uses the network or the portal session: these queries only read
the local SQLite archive.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import contract, reports, store


class QueryError(Exception):
    """A query that failed with a contract error type already decided."""

    def __init__(self, error_type: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.message = message
        self.extra = extra


def _connect(path: Path):
    if not path.exists():
        raise QueryError(
            contract.NO_DATA,
            "no hay nada archivado en %s; ejecuta cyii sync primero" % path,
        )
    try:
        return store.connect(path)
    except (store.SchemaError, sqlite3.Error) as exc:
        raise QueryError(
            contract.INTERNAL, "no se pudo abrir %s: %s" % (path, exc)
        )


def _resolve(conn, value: str) -> str:
    """Turn a contract id or alias into the id it names, if any."""
    matches = store.contracts_matching(conn, value)
    if len(matches) > 1:
        raise QueryError(
            contract.AMBIGUOUS_CONTRACT,
            "el alias %r lo usan %d contratos; usa el id" % (value, len(matches)),
            candidates=matches,
        )
    return matches[0] if matches else value


def consumption(
    path: Path,
    days: int = reports.DEFAULT_CONSUMPTION_DAYS,
    contract_id: Optional[str] = None,
    breakdown: bool = False,
) -> Dict[str, Any]:
    """Sum the archived consumption of the last ``days``. No network, no session."""
    if days < 1:
        raise QueryError(contract.USAGE, "el número de días debe ser al menos 1")
    if days > reports.MAX_CONSUMPTION_DAYS:
        raise QueryError(
            contract.USAGE, "como máximo %d días" % reports.MAX_CONSUMPTION_DAYS
        )

    conn = _connect(path)
    try:
        known = store.list_contracts(conn)
        if not known:
            raise QueryError(
                contract.NO_DATA,
                "no hay contratos archivados; ejecuta cyii sync primero",
            )
        if contract_id is not None:
            chosen = _resolve(conn, contract_id)
            if not store.contracts_matching(conn, str(contract_id)):
                raise QueryError(
                    contract.USAGE,
                    "no hay ningún contrato con id o alias %r" % contract_id,
                )
        elif len(known) == 1:
            chosen = known[0][0]
        else:
            raise QueryError(
                contract.USAGE,
                "hay %d contratos; indica cuál con --contract ID" % len(known),
            )
        summary = reports.consumption_summary(conn, chosen, days=days)
        alias = store.alias_map(conn).get(str(chosen))
    except sqlite3.Error as exc:
        raise QueryError(contract.INTERNAL, "no se pudo leer el archivo: %s" % exc)
    finally:
        conn.close()

    if not summary.days:
        raise QueryError(
            contract.NO_DATA,
            "no hay lecturas de ese contrato en los últimos %d días; "
            "ejecuta cyii sync primero" % days,
        )
    return summary.as_dict(alias=alias, breakdown=breakdown)


def audit(path: Path, contract_id: Optional[str] = None) -> Dict[str, Any]:
    """Compare every archived invoice with its metered consumption. No network."""
    conn = _connect(path)
    try:
        resolved = _resolve(conn, contract_id) if contract_id is not None else None
        if (
            resolved is not None
            and not store.contracts_matching(conn, str(contract_id))
            and not store.has_invoices_for(conn, resolved)
        ):
            raise QueryError(
                contract.USAGE,
                "no hay ningún contrato con id o alias %r" % contract_id,
            )
        audits = reports.audit_invoices(conn, contract_id=resolved)
    except sqlite3.Error as exc:
        raise QueryError(contract.INTERNAL, "no se pudo leer el archivo: %s" % exc)
    finally:
        conn.close()

    if not audits:
        raise QueryError(
            contract.NO_DATA, "no hay facturas que auditar; ejecuta cyii sync primero"
        )
    return {
        "tolerance_pct": reports.DEVIATION_TOLERANCE_PCT,
        "invoices": [audit_item.as_dict() for audit_item in audits],
    }


def leaks(path: Path, days: int = reports.DEFAULT_LEAK_DAYS) -> List[Dict[str, Any]]:
    """Report night consumption that never drops. No network, no session."""
    if days < reports.LEAK_CONSECUTIVE_DAYS:
        raise QueryError(
            contract.USAGE,
            "hacen falta al menos %d días consecutivos para detectar una fuga"
            % reports.LEAK_CONSECUTIVE_DAYS,
        )
    if days > reports.MAX_LEAK_DAYS:
        raise QueryError(
            contract.USAGE,
            "como máximo %d días de lectura horaria" % reports.MAX_LEAK_DAYS,
        )

    conn = _connect(path)
    try:
        if not reports.archived_contracts(conn):
            raise QueryError(
                contract.NO_DATA,
                "no hay contratos archivados; ejecuta cyii sync primero",
            )
        found = reports.detect_leaks(conn, days=days)
        aliases = store.alias_map(conn)
    except sqlite3.Error as exc:
        raise QueryError(contract.INTERNAL, "no se pudo leer el archivo: %s" % exc)
    finally:
        conn.close()

    return [item.as_dict(aliases.get(item.contract_id)) for item in found]


def contracts(path: Path) -> List[Dict[str, Any]]:
    """The archived contracts with their short alias, if they have one."""
    conn = _connect(path)
    try:
        rows = store.list_contracts(conn)
    except sqlite3.Error as exc:
        raise QueryError(contract.INTERNAL, "no se pudo leer el archivo: %s" % exc)
    finally:
        conn.close()

    if not rows:
        raise QueryError(
            contract.NO_DATA,
            "no hay contratos archivados; ejecuta cyii sync primero",
        )
    return [{"contract": cid, "alias": alias} for cid, alias in rows]
