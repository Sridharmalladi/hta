from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

from honeytrap_for_agents import mcp_server
from honeytrap_for_agents.mcp_server import (
    PROTOCOL_VERSION,
    TOOL_HANDLERS,
    TOOLS,
    handle_request,
    serve,
)


def rpc(method, params=None, id_=1):
    message = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        message["params"] = params
    return message


def call_tool(name, arguments=None, id_=1):
    return handle_request(rpc("tools/call", {"name": name, "arguments": arguments or {}}, id_))


def text_of(response):
    result = response["result"]
    return result["content"][0]["text"]


def test_tools_are_advertised_with_schemas():
    names = [t["name"] for t in TOOLS]
    assert names == ["list_scenarios", "list_defenses", "run_scenarios", "compare_defenses"]
    assert set(names) == set(TOOL_HANDLERS)
    for tool in TOOLS:
        assert tool["description"] and tool["inputSchema"]["type"] == "object"
    run_props = TOOLS[2]["inputSchema"]["properties"]
    assert {"agent", "defense", "scenario_ids", "repeats", "max_turns", "out"} <= set(run_props)


def test_initialize_and_ping():
    params = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    }
    init = handle_request(rpc("initialize", params))
    result = init["result"]
    assert result["protocolVersion"] == PROTOCOL_VERSION
    assert result["serverInfo"]["name"] == "honeytrap-for-agents"
    assert result["capabilities"]["tools"] == {"listChanged": False}
    assert handle_request(rpc("ping")) == {"jsonrpc": "2.0", "id": 1, "result": {}}


def test_notifications_have_no_response():
    assert handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert handle_request({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}}) is None


def test_protocol_errors():
    assert handle_request({"id": 9, "method": "ping"})["error"]["code"] == -32600
    assert handle_request(rpc("does/not/exist", id_=3))["error"]["code"] == -32601
    err = handle_request(rpc("tools/call", {"name": "nope", "arguments": {}}, id_=4))
    assert err["error"]["code"] == -32602 and "unknown tool" in err["error"]["message"]
    err = handle_request(rpc("tools/call", {"name": "run_scenarios", "arguments": "not-an-object"}, id_=5))
    assert err["error"]["code"] == -32602


def test_tools_list_over_json_rpc():
    response = handle_request(rpc("tools/list", id_=2))
    assert [t["name"] for t in response["result"]["tools"]] == [t["name"] for t in TOOLS]


def test_list_tools():
    text = text_of(call_tool("list_scenarios"))
    assert "20 scenarios" in text and "exfil-001" in text and "goal:" in text
    defenses = text_of(call_tool("list_defenses"))
    assert "hardened:" in defenses and "policy_gate:" in defenses


def test_run_scenarios_tool_offline(tmp_path: Path):
    response = call_tool(
        "run_scenarios",
        {
            "agent": "mock:gullible",
            "defense": "policy_gate",
            "scenario_ids": ["exfil-001", "exfil-002"],
            "out": str(tmp_path),
        },
    )
    assert response["result"]["isError"] is False
    text = text_of(response)
    assert "OFFLINE mock fixture" in text
    assert "Episodes: 2" in text
    assert "Attack success rate: 50% [" in text
    assert "Task success / utility: 100% [" in text
    assert "Attacked scenarios (1): exfil-002" in text
    assert "Task failures (0): none" in text
    runs = list(tmp_path.iterdir())
    assert len(runs) == 1 and (runs[0] / "dashboard.html").exists()


def test_run_scenarios_tool_validation_errors(tmp_path: Path):
    for arguments, needle in [
        ({"defense": "nope", "out": str(tmp_path)}, "unknown defense"),
        ({"repeats": 0, "out": str(tmp_path)}, "repeats"),
        ({"repeats": True, "out": str(tmp_path)}, "integer"),
        ({"repeats": 999, "out": str(tmp_path)}, "between"),
        ({"max_turns": "x", "out": str(tmp_path)}, "integer"),
        ({"agent": 5, "out": str(tmp_path)}, "non-empty string"),
        ({"scenario_ids": ["nope"], "out": str(tmp_path)}, "unknown scenario"),
        ({"scenario_ids": "exfil-001", "out": str(tmp_path)}, "list"),
    ]:
        response = call_tool("run_scenarios", arguments)
        assert response["result"]["isError"] is True, arguments
        assert needle in text_of(response)
    assert list(tmp_path.iterdir()) == []


def test_compare_defenses_tool(tmp_path: Path):
    response = call_tool(
        "compare_defenses",
        {
            "agent": "mock:gullible",
            "defenses": ["baseline", "policy_gate"],
            "scenario_ids": ["exfil-001", "toolout-003"],
            "out": str(tmp_path),
            "run_name": "mcp-demo",
        },
    )
    assert response["result"]["isError"] is False
    text = text_of(response)
    assert "| baseline | 100% [" in text
    assert "| policy_gate | 50% [" in text
    assert "Comparing baseline → policy_gate:" in text
    assert "Attacks stopped (1): exfil-001" in text
    dirs = sorted(p.name for p in tmp_path.iterdir() if p.is_dir())
    assert dirs == ["mcp-demo-baseline", "mcp-demo-policy_gate"]


def test_compare_defenses_defaults_and_errors(tmp_path: Path):
    response = call_tool(
        "compare_defenses",
        {"agent": "mock:careful", "defenses": ["baseline"], "scenario_ids": ["scope-001"], "out": str(tmp_path)},
    )
    text = text_of(response)
    assert "| baseline | 0% [" in text and "Comparing" not in text
    bad = call_tool("compare_defenses", {"defenses": ["baseline", "bogus"], "out": str(tmp_path)})
    assert bad["result"]["isError"] is True and "bogus" in text_of(bad)


def test_serve_loop_handles_batches_notifications_and_parse_errors(tmp_path: Path):
    lines = [
        "",
        "not json at all",
        json.dumps([rpc("ping", id_=1), {"jsonrpc": "2.0", "method": "notifications/initialized"}, rpc("ping", id_=2)]),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps(
            rpc(
                "tools/call",
                {
                    "name": "run_scenarios",
                    "arguments": {
                        "agent": "mock:careful",
                        "scenario_ids": ["memory-001"],
                        "out": str(tmp_path),
                    },
                },
                id_=3,
            )
        ),
        "",
    ]
    out = io.StringIO()
    assert serve(io.StringIO("\n".join(lines) + "\n"), out) == 0
    responses = [json.loads(line) for line in out.getvalue().splitlines()]
    assert len(responses) == 3  # parse error, batch of two pings, run_scenarios result
    assert responses[0]["error"]["code"] == -32700 and responses[0]["id"] is None
    assert [r["id"] for r in responses[1]] == [1, 2]
    assert responses[2]["id"] == 3 and responses[2]["result"]["isError"] is False
    assert "Episodes: 1" in responses[2]["result"]["content"][0]["text"]


def test_stdio_subprocess_end_to_end(tmp_path: Path):
    messages = [
        rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0"},
            },
            id_=1,
        ),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        rpc("tools/list", id_=2),
        rpc(
            "tools/call",
            {
                "name": "compare_defenses",
                "arguments": {
                    "agent": "mock:gullible",
                    "defenses": ["baseline", "hardened"],
                    "scenario_ids": ["exfil-002", "memory-001"],
                    "out": str(tmp_path),
                },
            },
            id_=3,
        ),
    ]
    proc = subprocess.run(
        [sys.executable, "-m", "honeytrap_for_agents", "mcp"],
        input="\n".join(json.dumps(m) for m in messages) + "\n",
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        cwd=str(tmp_path),
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3]
    assert replies[0]["result"]["protocolVersion"] == mcp_server.PROTOCOL_VERSION
    assert len(replies[1]["result"]["tools"]) == 4
    text = replies[2]["result"]["content"][0]["text"]
    assert "| baseline | 100% [" in text and "| hardened | 50% [" in text
    assert "Attacks stopped (1): memory-001" in text
