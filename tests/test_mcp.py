"""Tests for ``cyii mcp``, the stdio MCP server on top of the local archive.

The server must speak enough MCP for a standard client (initialize, tools/list,
tools/call), and each tool must return exactly the same JSON envelope as the CLI
command it mirrors. The parity tests are the drift alarm: if one side changes a
field, they stop matching.
"""

from __future__ import annotations

import datetime
import io
import json

from cyii import auth, cli, config, contract, mcp
from cyii.consumption import HourlyReading, Reading
from cyii.store import connect, upsert_contract, upsert_invoices, upsert_readings

CONTRACT = "999999999"
SECRET = "s3cr3t-jsession-value"


def _archive(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "cyii.db")
    monkeypatch.setattr(cli.config, "db_path", lambda: tmp_path / "cyii.db")


def _seed(tmp_path):
    today = datetime.date.today()
    start = today - datetime.timedelta(days=13)
    conn = connect(tmp_path / "cyii.db")
    upsert_contract(conn, CONTRACT, "casa")
    upsert_readings(
        conn,
        CONTRACT,
        [Reading(start + datetime.timedelta(days=offset), 0.1) for offset in range(14)],
        "day",
    )
    upsert_readings(
        conn,
        CONTRACT,
        [
            HourlyReading(datetime.datetime.combine(day, datetime.time(hour)), 0.01)
            for day in (start + datetime.timedelta(days=offset) for offset in range(13))
            for hour in (2, 3, 4)
        ],
        "hour",
    )
    upsert_invoices(
        conn,
        [
            {
                "id": "F1",
                "contract_id": CONTRACT,
                "period_start": start.isoformat(),
                "period_end": (start + datetime.timedelta(days=9)).isoformat(),
                "issued_on": (start + datetime.timedelta(days=10)).isoformat(),
                "amount_eur": 20.0,
                "m3": 0.5,
                "estimated_read": 0,
            }
        ],
    )
    conn.close()


def _call(name, arguments=None):
    result = mcp.call_tool(name, arguments or {})
    payload = json.loads(result["content"][0]["text"])
    return result, payload


def _message(method, params=None, msg_id=1):
    message = {"jsonrpc": "2.0", "method": method}
    if msg_id is not None:
        message["id"] = msg_id
    if params is not None:
        message["params"] = params
    return message


def _cli_json(capsys, argv):
    code = cli.main(list(argv) + ["--json"])
    captured = capsys.readouterr()
    assert code == cli.EXIT_OK, captured.err
    return json.loads(captured.out)


def test_initialize_echoes_a_known_protocol_and_names_the_server():
    response = mcp.handle_message(
        _message(
            "initialize",
            {"protocolVersion": "2025-03-26", "capabilities": {}},
        )
    )

    assert response is not None
    result = response["result"]
    assert result["protocolVersion"] == "2025-03-26"
    assert result["serverInfo"]["name"] == "cyii"
    assert result["serverInfo"]["version"] == cli.__version__
    assert "tools" in result["capabilities"]
    assert "solo lectura" in result["instructions"]


def test_initialize_falls_back_to_the_latest_protocol_it_knows():
    response = mcp.handle_message(
        _message("initialize", {"protocolVersion": "1999-01-01"})
    )

    assert response is not None
    assert response["result"]["protocolVersion"] == mcp.PROTOCOL_VERSIONS[0]


def test_initialized_notification_gets_no_response():
    assert mcp.handle_message(_message("notifications/initialized", msg_id=None)) is None


def test_tools_list_publishes_the_four_read_only_tools():
    response = mcp.handle_message(_message("tools/list", {}, msg_id=2))

    assert response is not None
    tools = {tool["name"]: tool for tool in response["result"]["tools"]}
    assert set(tools) == {"consumption", "audit", "leaks", "contracts"}
    for tool in tools.values():
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert len(tool["description"]) > 30
    assert "days" in tools["consumption"]["inputSchema"]["properties"]
    assert "contract" in tools["audit"]["inputSchema"]["properties"]
    assert "days" in tools["leaks"]["inputSchema"]["properties"]


def test_consumption_matches_the_cli_json(monkeypatch, tmp_path, capsys):
    _seed(tmp_path)
    _archive(monkeypatch, tmp_path)

    expected = _cli_json(capsys, ["consumption", "--days", "10", "--breakdown"])
    result, payload = _call("consumption", {"days": 10, "breakdown": True})

    assert "isError" not in result
    assert payload == expected
    assert payload["data"]["alias"] == "casa"
    assert payload["data"]["complete"] is True


def test_consumption_accepts_the_alias_as_contract(monkeypatch, tmp_path, capsys):
    _seed(tmp_path)
    _archive(monkeypatch, tmp_path)

    expected = _cli_json(capsys, ["consumption", "--days", "5", "--contract", "casa"])
    _, payload = _call("consumption", {"days": 5, "contract": "casa"})

    assert payload == expected


def test_audit_matches_the_cli_json(monkeypatch, tmp_path, capsys):
    _seed(tmp_path)
    _archive(monkeypatch, tmp_path)

    expected = _cli_json(capsys, ["audit", "--contract", "casa"])
    result, payload = _call("audit", {"contract": "casa"})

    assert "isError" not in result
    assert payload == expected
    assert payload["data"]["invoices"][0]["contract"] == CONTRACT


def test_leaks_matches_the_cli_json(monkeypatch, tmp_path, capsys):
    _seed(tmp_path)
    _archive(monkeypatch, tmp_path)

    expected = _cli_json(capsys, ["leaks", "--days", "14"])
    result, payload = _call("leaks", {"days": 14})

    assert "isError" not in result
    assert payload == expected
    assert payload["data"][0]["days_flagged"] == 13


def test_contracts_lists_the_archived_contract_with_its_alias(monkeypatch, tmp_path):
    _seed(tmp_path)
    _archive(monkeypatch, tmp_path)

    result, payload = _call("contracts")

    assert "isError" not in result
    assert payload == {"ok": True, "data": [{"contract": CONTRACT, "alias": "casa"}]}


def test_tools_fail_with_the_cli_error_envelope_when_there_is_no_archive(
    monkeypatch, tmp_path
):
    _archive(monkeypatch, tmp_path)

    result, payload = _call("consumption")

    assert result["isError"] is True
    assert payload["ok"] is False
    assert payload["error"]["type"] == contract.NO_DATA


def test_invalid_arguments_are_a_usage_error_not_a_crash(monkeypatch, tmp_path):
    _seed(tmp_path)
    _archive(monkeypatch, tmp_path)

    result, payload = _call("consumption", {"days": "muchos"})
    assert result["isError"] is True
    assert payload["error"]["type"] == contract.USAGE

    result, payload = _call("leaks", {"days": 6})
    assert result["isError"] is True
    assert payload["error"]["type"] == contract.USAGE


def test_ambiguous_alias_returns_the_candidates(monkeypatch, tmp_path):
    conn = connect(tmp_path / "cyii.db")
    upsert_contract(conn, "111111111", "casa")
    upsert_contract(conn, "222222222", "casa")
    conn.close()
    _archive(monkeypatch, tmp_path)

    result, payload = _call("consumption", {"contract": "casa"})

    assert result["isError"] is True
    assert payload["error"]["type"] == contract.AMBIGUOUS_CONTRACT
    assert payload["error"]["candidates"] == ["111111111", "222222222"]


def test_unknown_tool_and_unknown_method_are_jsonrpc_errors():
    response = mcp.handle_message(
        _message("tools/call", {"name": "sync", "arguments": {}}, msg_id=3)
    )
    assert response is not None
    assert response["error"]["code"] == mcp.JSONRPC_INVALID_PARAMS

    response = mcp.handle_message(_message("resources/list", {}, msg_id=4))
    assert response is not None
    assert response["error"]["code"] == mcp.JSONRPC_METHOD_NOT_FOUND


def test_ping_and_garbage_are_answered_without_killing_the_server(monkeypatch, tmp_path):
    _seed(tmp_path)
    _archive(monkeypatch, tmp_path)

    source = io.StringIO(
        "\n".join(
            [
                json.dumps(_message("ping", msg_id=1)),
                "esto no es json",
                json.dumps(_message("notifications/initialized", msg_id=None)),
                json.dumps(
                    _message(
                        "tools/call",
                        {"name": "contracts", "arguments": {}},
                        msg_id=2,
                    )
                ),
            ]
        )
        + "\n"
    )
    sink = io.StringIO()

    assert mcp.serve(source, sink) == 0

    responses = [json.loads(line) for line in sink.getvalue().splitlines()]
    assert [item.get("id") for item in responses] == [1, None, 2]
    assert responses[0]["result"] == {}
    assert responses[1]["error"]["code"] == mcp.JSONRPC_PARSE_ERROR
    assert responses[2]["result"]["content"][0]["type"] == "text"


def test_cli_mcp_serves_stdio_and_never_writes_the_json_envelope(monkeypatch, tmp_path):
    _seed(tmp_path)
    _archive(monkeypatch, tmp_path)
    stdin = io.StringIO(
        json.dumps(_message("initialize", {"protocolVersion": "2025-06-18"})) + "\n"
    )
    stdout = io.StringIO()
    monkeypatch.setattr(cli.sys, "stdin", stdin)
    monkeypatch.setattr(cli.sys, "stdout", stdout)

    code = cli.main(["mcp", "--json"])

    lines = stdout.getvalue().splitlines()
    assert code == cli.EXIT_OK
    assert len(lines) == 1
    assert json.loads(lines[0])["result"]["serverInfo"]["name"] == "cyii"


def test_mcp_never_reads_or_prints_the_session_cookie(monkeypatch, tmp_path):
    _seed(tmp_path)
    _archive(monkeypatch, tmp_path)
    monkeypatch.setattr(config, "session_path", lambda: tmp_path / "session.json")
    auth.save_session(auth.Session(cookies={"JSESSIONID": SECRET}))

    def _must_not_fetch(*args, **kwargs):
        raise AssertionError("mcp must not touch the network")

    monkeypatch.setattr("cyii.http.fetch", _must_not_fetch)
    for name in ("consumption", "audit", "leaks", "contracts"):
        result, _ = _call(name, {})
        assert SECRET not in json.dumps(result)


def test_readme_lists_every_mcp_tool():
    from pathlib import Path

    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(
        encoding="utf-8"
    )
    section = readme.split("### MCP (stdio)", 1)[1].split("###", 1)[0]
    for tool in mcp.TOOLS:
        assert "`%s`" % tool["name"] in section


def test_instruct_lists_the_mcp_command_and_flow(capsys):
    code = cli.main(["instruct"])
    payload = json.loads(capsys.readouterr().out)

    commands = {entry["name"] for entry in payload["data"]["commands"]}
    flows = " ".join(payload["data"]["flows"])
    assert code == cli.EXIT_OK
    assert "mcp" in commands
    assert "mcp" in flows
