"""MCP server over stdio: read-only tools on the local archive.

Speaks the Model Context Protocol as newline-delimited JSON-RPC 2.0 on stdin
and stdout, with the standard library only: no SDK dependency, no network and
no portal session. Every tool returns the same JSON envelope as
``cyii <command> --json``, so an agent reads one contract wherever it asks.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, IO, List, Optional

from . import __version__, config, contract, queries, reports

SERVER_NAME = "cyii"

#: Newest first. The client's requested version is echoed when we know it.
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

JSONRPC_PARSE_ERROR = -32700
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_INVALID_PARAMS = -32602

INSTRUCTIONS = (
    "Archivo local de consumo de agua, lecturas y facturas del Canal de Isabel II. "
    "Las herramientas son de solo lectura, funcionan sin red y sin sesión: leen el "
    "SQLite local que dejó cyii sync. Cada respuesta lleva la misma envoltura que "
    "'cyii --json': ok y data, u ok:false y error.type. ok:true significa que la "
    "consulta corrió, no que los datos estén completos: mira complete, "
    "days_measured e insufficient. Los JSON llevan el número de contrato: resúmelos "
    "con el alias."
)


def _object_schema(properties: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": properties or {},
        "additionalProperties": False,
    }


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "consumption",
        "description": (
            "Suma el consumo diario archivado de los últimos días, con la media y los "
            "días sin lectura. Sin red y sin sesión. complete:false significa que el "
            "total es un mínimo."
        ),
        "inputSchema": _object_schema(
            {
                "days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": reports.MAX_CONSUMPTION_DAYS,
                    "default": reports.DEFAULT_CONSUMPTION_DAYS,
                    "description": "Días a sumar, contando hoy (por defecto 30).",
                },
                "contract": {
                    "type": "string",
                    "description": "Número de contrato o alias; obligatorio si hay más de uno.",
                },
                "breakdown": {
                    "type": "boolean",
                    "default": False,
                    "description": "Añade el desglose día a día, con los huecos marcados.",
                },
            }
        ),
    },
    {
        "name": "audit",
        "description": (
            "Compara cada factura archivada con el consumo medido de su periodo y marca "
            "las desviaciones de más del 5 %. Sin red y sin sesión. complete:false o "
            "days_measured:0 es una factura sin verificar."
        ),
        "inputSchema": _object_schema(
            {
                "contract": {
                    "type": "string",
                    "description": "Número de contrato o alias; si se omite, todas las facturas.",
                }
            }
        ),
    },
    {
        "name": "leaks",
        "description": (
            "Busca consumo nocturno continuo (posible fuga): el mínimo horario entre las "
            "02:00 y las 05:00 durante 7 días seguidos. Sin red y sin sesión. Una lista "
            "vacía es comprobado y limpio; insufficient:true es que no se pudo juzgar."
        ),
        "inputSchema": _object_schema(
            {
                "days": {
                    "type": "integer",
                    "minimum": reports.LEAK_CONSECUTIVE_DAYS,
                    "maximum": reports.MAX_LEAK_DAYS,
                    "default": reports.DEFAULT_LEAK_DAYS,
                    "description": "Días de lectura horaria a revisar (por defecto 14).",
                }
            }
        ),
    },
    {
        "name": "contracts",
        "description": (
            "Lista los contratos archivados con su alias, para saber qué valor pasar en "
            "'contract'. Sin red y sin sesión."
        ),
        "inputSchema": _object_schema(),
    },
]

_TOOL_NAMES = {tool["name"] for tool in TOOLS}


def _text_result(payload: Dict[str, Any], is_error: bool = False) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "content": [{"type": "text", "text": contract.encode(payload)}]
    }
    if is_error:
        result["isError"] = True
    return result


def _int_argument(arguments: Dict[str, Any], key: str, default: int) -> int:
    value = arguments.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise queries.QueryError(
            contract.USAGE, "%s debe ser un número entero" % key
        )
    return value


def _str_argument(arguments: Dict[str, Any], key: str) -> Optional[str]:
    value = arguments.get(key)
    if value is not None and not isinstance(value, str):
        raise queries.QueryError(contract.USAGE, "%s debe ser texto" % key)
    return value


def _bool_argument(arguments: Dict[str, Any], key: str, default: bool) -> bool:
    value = arguments.get(key, default)
    if not isinstance(value, bool):
        raise queries.QueryError(
            contract.USAGE, "%s debe ser true o false" % key
        )
    return value


def call_tool(name: str, arguments: Optional[Dict[str, Any]], db_path=None) -> Dict[str, Any]:
    """Run one read-only tool and wrap its envelope as an MCP tool result."""
    path = config.db_path() if db_path is None else db_path
    arguments = arguments or {}
    try:
        if name == "consumption":
            data = queries.consumption(
                path,
                days=_int_argument(
                    arguments, "days", reports.DEFAULT_CONSUMPTION_DAYS
                ),
                contract_id=_str_argument(arguments, "contract"),
                breakdown=_bool_argument(arguments, "breakdown", False),
            )
        elif name == "audit":
            data = queries.audit(path, contract_id=_str_argument(arguments, "contract"))
        elif name == "leaks":
            data = queries.leaks(
                path, days=_int_argument(arguments, "days", reports.DEFAULT_LEAK_DAYS)
            )
        elif name == "contracts":
            data = queries.contracts(path)
        else:
            raise queries.QueryError(
                contract.USAGE, "herramienta desconocida: %r" % (name,)
            )
    except queries.QueryError as exc:
        return _text_result(
            contract.failure(exc.error_type, exc.message, **exc.extra),
            is_error=True,
        )
    except Exception:  # never leak a traceback or the archive path to the client
        return _text_result(
            contract.failure(
                contract.INTERNAL, "la consulta no terminó como se esperaba"
            ),
            is_error=True,
        )
    return _text_result(contract.success(data))


def _result(msg_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error_response(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": code, "message": message},
    }


def handle_message(message: Any) -> Optional[Dict[str, Any]]:
    """Answer one JSON-RPC message; notifications get None (no response)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error_response(None, JSONRPC_INVALID_REQUEST, "Invalid Request")
    method = message.get("method")
    if not isinstance(method, str):
        if "result" in message or "error" in message:
            return None  # a response to something we never sent
        return _error_response(
            message.get("id"), JSONRPC_INVALID_REQUEST, "Invalid Request"
        )
    if method.startswith("notifications/"):
        return None  # initialized, cancelled: nothing to do, nothing to answer

    msg_id = message.get("id")
    if "id" not in message:
        return None  # any other notification is ignored, as the protocol allows

    params = message.get("params") or {}
    if method == "initialize":
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        version = (
            requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        )
        return _result(
            msg_id,
            {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {
                    "name": SERVER_NAME,
                    "title": "cyii",
                    "version": __version__,
                },
                "instructions": INSTRUCTIONS,
            },
        )
    if method == "ping":
        return _result(msg_id, {})
    if method == "tools/list":
        return _result(msg_id, {"tools": TOOLS})
    if method == "tools/call":
        if not isinstance(params, dict):
            return _error_response(
                msg_id, JSONRPC_INVALID_PARAMS, "params debe ser un objeto"
            )
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if name not in _TOOL_NAMES:
            return _error_response(
                msg_id,
                JSONRPC_INVALID_PARAMS,
                "herramienta desconocida: %r" % (name,),
            )
        if not isinstance(arguments, dict):
            return _error_response(
                msg_id, JSONRPC_INVALID_PARAMS, "arguments debe ser un objeto"
            )
        return _result(msg_id, call_tool(str(name), arguments))
    return _error_response(
        msg_id, JSONRPC_METHOD_NOT_FOUND, "método desconocido: %s" % method
    )


def _send(sink: IO[str], payload: Dict[str, Any]) -> None:
    sink.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sink.flush()


def serve(stdin: Optional[IO[str]] = None, stdout: Optional[IO[str]] = None) -> int:
    """Read newline-delimited JSON-RPC from stdin until EOF; answer on stdout."""
    source = sys.stdin if stdin is None else stdin
    sink = sys.stdout if stdout is None else stdout
    for line in source:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            _send(sink, _error_response(None, JSONRPC_PARSE_ERROR, "JSON inválido"))
            continue
        response = handle_message(message)
        if response is not None:
            _send(sink, response)
    return 0
