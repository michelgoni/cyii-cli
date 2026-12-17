"""Machine-readable JSON contract shared by every command.

With ``--json`` stdout carries exactly one JSON object and nothing else::

    {"ok": true,  "data": ...}
    {"ok": false, "error": {"type": ..., "message": ..., "retryable": ..., "human_fix": ...}}

The exit codes keep their meaning and stay the primary contract; ``error.type``
refines them so an agent can tell "nothing archived yet" from "the disk failed"
even though both exit 1.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List, Optional

INTERNAL = "internal"
NO_DATA = "no_data"
USAGE = "usage"
AMBIGUOUS_CONTRACT = "ambiguous_contract"
SESSION_EXPIRED = "session_expired"
CDP_UNAVAILABLE = "cdp_unavailable"
UNEXPECTED_FORMAT = "unexpected_format"
RATE_LIMITED = "rate_limited"

CDP_HINT = (
    "abre Chrome con --remote-debugging-port=9222 y la sesión del portal iniciada"
)

CAPTURE_HINT = (
    "captura una cookie nueva del navegador y ejecuta: pbpaste | cyii auth set"
)

#: error type -> (retryable by the agent, what a human has to do)
DEFAULTS = {
    INTERNAL: (False, None),
    NO_DATA: (False, "Ejecuta cyii sync primero"),
    USAGE: (False, None),
    AMBIGUOUS_CONTRACT: (False, "Indica el contrato con --contract ID"),
    SESSION_EXPIRED: (False, CAPTURE_HINT),
    CDP_UNAVAILABLE: (False, CDP_HINT),
    UNEXPECTED_FORMAT: (False, None),
    RATE_LIMITED: (True, "Espera 30 s y reintenta"),
}

#: exit code -> error type, for failures raised deep in the modules
EXIT_CODES = {
    1: INTERNAL,
    2: USAGE,
    3: SESSION_EXPIRED,
    4: UNEXPECTED_FORMAT,
    5: RATE_LIMITED,
}

#: sentinel for "not given", so None can mean "no human fix"
UNSET = object()


def type_for_exit(exit_code: int) -> str:
    """Name the error type that belongs to an exit code."""
    return EXIT_CODES.get(exit_code, INTERNAL)


#: error type -> exit code, for code that fails without an exit code at hand
EXIT_FOR_TYPE = {
    INTERNAL: 1,
    NO_DATA: 1,
    USAGE: 2,
    AMBIGUOUS_CONTRACT: 2,
    SESSION_EXPIRED: 3,
    CDP_UNAVAILABLE: 1,
    UNEXPECTED_FORMAT: 4,
    RATE_LIMITED: 5,
}


def exit_for_type(error_type: str) -> int:
    """The exit code that belongs to an error type."""
    return EXIT_FOR_TYPE.get(error_type, 1)


def error_types() -> List[Dict[str, Any]]:
    """List the taxonomy, in a stable order, for agents that need the map."""
    return [
        {"type": name, "retryable": retryable, "human_fix": human_fix}
        for name, (retryable, human_fix) in DEFAULTS.items()
    ]


def success(data: Any) -> Dict[str, Any]:
    """Wrap a command payload in the success envelope."""
    return {"ok": True, "data": data}


def failure(
    error_type: str,
    message: str,
    retryable: Optional[bool] = None,
    human_fix: Any = UNSET,
    **extra: Any
) -> Dict[str, Any]:
    """Build the failure envelope, filling retryable and human_fix from the type."""
    default_retryable, default_fix = DEFAULTS.get(error_type, DEFAULTS[INTERNAL])
    error = {
        "type": error_type,
        "message": message,
        "retryable": default_retryable if retryable is None else bool(retryable),
        "human_fix": default_fix if human_fix is UNSET else human_fix,
    }
    error.update(extra)
    return {"ok": False, "error": error}


def encode(payload: Dict[str, Any]) -> str:
    """Serialise one envelope: UTF-8 text, stable key order, no ASCII escaping."""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def write(payload: Dict[str, Any], stream=None) -> None:
    """Write one envelope plus a newline."""
    target = sys.stdout if stream is None else stream
    target.write(encode(payload) + "\n")
