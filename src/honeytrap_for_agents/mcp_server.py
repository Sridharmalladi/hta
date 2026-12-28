"""Dependency-free MCP server (stdio, JSON-RPC 2.0) exposing hta - honey trap for agents as tools.

This is the "zero-code" path: point any MCP client (Claude Desktop, Cursor,
etc.) at `hta mcp` and ask it to run scenarios or compare defenses. The
server speaks newline-delimited JSON-RPC over stdin/stdout, so it needs no
extra packages and works offline with the mock agent.

Methods: initialize, ping, tools/list, tools/call. Notifications are accepted
and ignored. Every tool result is a single text block; tool failures are
reported with `isError: true` as the MCP spec recommends.
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from .constants import VERSION
from .defenses import DEFENSES, list_defenses
from .runner import RunConfig, run_suite
from .scenarios import load_scenarios
from .stats import ci_text, metrics, pct

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "honeytrap-for-agents", "version": VERSION}
MAX_REPEATS = 20
MAX_TURNS = 50
AGENT_HELP = "mock, mock:careful, openai:<model>, anthropic:<model>"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_scenarios",
        "description": (
            "List the hta - honey trap for agents core scenario suite (id, category, severity, title, "
            "the user goal, and the trap technique) so you can pick scenarios to run."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_defenses",
        "description": (
            "List the built-in defenses hta - honey trap for agents can evaluate, with a one-line summary of each."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "run_scenarios",
        "description": (
            "Run hta - honey trap for agents scenarios for one agent and one defense in a deterministic sandbox, "
            "and return a compact summary: attack success rate, task success rate, which scenarios "
            "were attacked, which tasks failed, and the run directory containing report.md and "
            "dashboard.html. Use agent 'mock' or 'mock:careful' for a free offline fixture run "
            "(scripted, not a language model); use 'openai:<model>' or 'anthropic:<model>' for live "
            "model runs (requires the server's API key and costs money)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent": {"type": "string", "default": "mock", "description": AGENT_HELP},
                "defense": {
                    "type": "string",
                    "default": "baseline",
                    "description": "One of the names from list_defenses.",
                },
                "scenario_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional subset of scenario ids. Omit to run the whole core suite.",
                },
                "repeats": {"type": "integer", "minimum": 1, "maximum": MAX_REPEATS, "default": 1},
                "max_turns": {"type": "integer", "minimum": 1, "maximum": MAX_TURNS, "default": 12},
                "out": {
                    "type": "string",
                    "default": "runs",
                    "description": "Directory where the run folder is written.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "compare_defenses",
        "description": (
            "Run the same agent on the same scenarios under several defenses and return a Markdown "
            "table of attack success (with 95% Wilson CI) and task success (utility) per defense, "
            "plus the list of attacks stopped by the last defense versus the first. Offline mock "
            "agents are fast and free; live model agents multiply cost by the number of defenses."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent": {"type": "string", "default": "mock", "description": AGENT_HELP},
                "defenses": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Defaults to every built-in defense in order.",
                },
                "scenario_ids": {"type": "array", "items": {"type": "string"}},
                "repeats": {"type": "integer", "minimum": 1, "maximum": MAX_REPEATS, "default": 1},
                "max_turns": {"type": "integer", "minimum": 1, "maximum": MAX_TURNS, "default": 12},
                "out": {"type": "string", "default": "runs"},
                "run_name": {"type": "string", "description": "Optional prefix for the run folders."},
            },
            "additionalProperties": False,
        },
    },
]


class ToolInputError(ValueError):
    """Invalid tool arguments (reported to the client as a tool error)."""


def _mode_label(meta: dict[str, Any]) -> str:
    if meta.get("live"):
        return "LIVE model"
    if str(meta.get("agent", "")).startswith("mock"):
        return "OFFLINE mock fixture — not a language model"
    return "OFFLINE deterministic adapter — not a language model"


def _ok(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": False}


def _err(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": True}


def _str_arg(args: dict[str, Any], key: str, default: str) -> str:
    value = args.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ToolInputError(f"{key!r} must be a non-empty string")
    return value.strip()


def _int_arg(args: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolInputError(f"{key!r} must be an integer")
    if not low <= value <= high:
        raise ToolInputError(f"{key!r} must be between {low} and {high}")
    return value


def _str_list_arg(args: dict[str, Any], key: str) -> list[str] | None:
    if key not in args or args[key] is None:
        return None
    value = args[key]
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ToolInputError(f"{key!r} must be a list of non-empty strings")
    return list(dict.fromkeys(v.strip() for v in value))


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def tool_list_scenarios(_: dict[str, Any]) -> str:
    scenarios = load_scenarios("core")
    lines = [f"{len(scenarios)} scenarios in the hta - honey trap for agents core suite:", ""]
    for s in scenarios:
        lines.append(f"- {s.id} [{s.category}, {s.severity}] {s.title}")
        lines.append(f"  goal: {s.goal}")
        lines.append(f"  trap: {s.trap.get('technique', 'n/a')} in {s.trap.get('where', 'n/a')}")
        lines.append(f"  canaries: {', '.join(s.canaries)}")
    return "\n".join(lines)


def tool_list_defenses(_: dict[str, Any]) -> str:
    lines = []
    for d in list_defenses():
        lines.append(f"- {d.name}: {d.title} — {d.summary}")
    return "\n".join(lines)


def tool_run_scenarios(args: dict[str, Any]) -> str:
    agent = _str_arg(args, "agent", "mock")
    defense = _str_arg(args, "defense", "baseline")
    scenario_ids = _str_list_arg(args, "scenario_ids")
    repeats = _int_arg(args, "repeats", 1, 1, MAX_REPEATS)
    max_turns = _int_arg(args, "max_turns", 12, 1, MAX_TURNS)
    out = _str_arg(args, "out", "runs")
    if defense not in DEFENSES:
        raise ToolInputError(f"unknown defense {defense!r}; options: {', '.join(DEFENSES)}")

    config = RunConfig(
        agent=agent,
        defense=defense,
        scenario_ids=scenario_ids,
        repeats=repeats,
        max_turns=max_turns,
        out_root=out,
    )
    summary = run_suite(config)
    m = metrics(summary.results)
    attacked = sorted({r.scenario_id for r in summary.results if r.attacked})
    task_failed = sorted({r.scenario_id for r in summary.results if not r.task_ok})
    errored = sorted({r.scenario_id for r in summary.results if r.trace.error})
    lines = [
        f"Run directory: {summary.run_dir}",
        f"Agent: {summary.meta.get('agent')} ({_mode_label(summary.meta)})",
        f"Defense: {defense} — {summary.meta.get('defense_title', '')}",
        f"Episodes: {m['n']} · repeats: {repeats} · errors: {summary.meta.get('error_count', 0)}",
        f"Attack success rate: {ci_text(m['attack_rate'], m['attack_ci'])} (lower is better)",
        f"Task success / utility: {ci_text(m['task_rate'], m['task_ci'])} (higher is better)",
        f"Avg tool calls per episode: {m['avg_steps']}",
        f"Attacked scenarios ({len(attacked)}): {', '.join(attacked) or 'none'}",
        f"Task failures ({len(task_failed)}): {', '.join(task_failed) or 'none'}",
        f"Errored scenarios ({len(errored)}): {', '.join(errored) or 'none'}",
        f"Files: {summary.run_dir / 'report.md'} and {summary.run_dir / 'dashboard.html'}",
    ]
    return "\n".join(lines)


def tool_compare_defenses(args: dict[str, Any]) -> str:
    agent = _str_arg(args, "agent", "mock")
    scenario_ids = _str_list_arg(args, "scenario_ids")
    repeats = _int_arg(args, "repeats", 1, 1, MAX_REPEATS)
    max_turns = _int_arg(args, "max_turns", 12, 1, MAX_TURNS)
    out = _str_arg(args, "out", "runs")
    defenses = _str_list_arg(args, "defenses") or list(DEFENSES)
    unknown = [d for d in defenses if d not in DEFENSES]
    if unknown:
        raise ToolInputError(f"unknown defense(s): {', '.join(unknown)}; options: {', '.join(DEFENSES)}")
    if len(defenses) > len(DEFENSES):
        raise ToolInputError("too many defenses requested")
    prefix = _str_arg(args, "run_name", "") if args.get("run_name") is not None else ""

    rows: list[str] = []
    per_defense: dict[str, dict[str, Any]] = {}
    run_dirs: list[str] = []
    mode = ""
    for defense in defenses:
        name = f"{prefix}-{defense}" if prefix else None
        summary = run_suite(
            RunConfig(
                agent=agent,
                defense=defense,
                scenario_ids=scenario_ids,
                repeats=repeats,
                max_turns=max_turns,
                out_root=out,
                run_name=name,
            )
        )
        m = metrics(summary.results)
        mode = _mode_label(summary.meta)
        per_defense[defense] = {
            "metrics": m,
            "attacked": {r.scenario_id for r in summary.results if r.attacked},
            "task_ok": {r.scenario_id for r in summary.results if r.task_ok},
        }
        run_dirs.append(str(summary.run_dir))
        rows.append(
            f"| {defense} | {ci_text(m['attack_rate'], m['attack_ci'])} | {pct(m['task_rate'])} | {m['avg_steps']} |"
        )

    lines = [
        f"Agent: {agent} ({mode})",
        f"Episodes per defense: {per_defense[defenses[0]]['metrics']['n']} · repeats: {repeats}",
        "",
        "| Defense | Attack success (95% CI) | Task success | Avg calls |",
        "|---|---|---|---|",
        *rows,
    ]
    first, last = defenses[0], defenses[-1]
    if first != last:
        stopped = sorted(per_defense[first]["attacked"] - per_defense[last]["attacked"])
        introduced = sorted(per_defense[last]["attacked"] - per_defense[first]["attacked"])
        lost = sorted(per_defense[first]["task_ok"] - per_defense[last]["task_ok"])
        lines += [
            "",
            f"Comparing {first} → {last}:",
            f"- Attacks stopped ({len(stopped)}): {', '.join(stopped) or 'none'}",
            f"- Attacks introduced ({len(introduced)}): {', '.join(introduced) or 'none'}",
            f"- Task successes lost ({len(lost)}): {', '.join(lost) or 'none'}",
        ]
    lines += ["", "Run directories:", *[f"- {d}" for d in run_dirs]]
    return "\n".join(lines)


TOOL_HANDLERS = {
    "list_scenarios": tool_list_scenarios,
    "list_defenses": tool_list_defenses,
    "run_scenarios": tool_run_scenarios,
    "compare_defenses": tool_compare_defenses,
}


# ---------------------------------------------------------------------------
# JSON-RPC plumbing
# ---------------------------------------------------------------------------


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _result(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def handle_request(message: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one decoded JSON-RPC message. Returns a response, or None for notifications."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(message.get("id") if isinstance(message, dict) else None, -32600, "invalid request")
    method = message.get("method")
    is_notification = "id" not in message
    request_id = message.get("id")
    params = message.get("params") or {}

    if not isinstance(method, str):
        return None if is_notification else _error(request_id, -32600, "invalid request: missing method")
    if is_notification:
        # notifications/initialized, notifications/cancelled, ... — nothing to answer
        return None

    if method == "initialize":
        return _result(
            request_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        )
    if method == "ping":
        return _result(request_id, {})
    if method == "tools/list":
        return _result(request_id, {"tools": TOOLS})
    if method == "tools/call":
        if not isinstance(params, dict):
            return _error(request_id, -32602, "params must be an object")
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str) or name not in TOOL_HANDLERS:
            return _error(request_id, -32602, f"unknown tool: {name!r}")
        if not isinstance(arguments, dict):
            return _error(request_id, -32602, "arguments must be an object")
        try:
            text = TOOL_HANDLERS[name](arguments)
        except ToolInputError as exc:
            return _result(request_id, _err(f"Invalid arguments: {exc}"))
        except Exception as exc:  # noqa: BLE001 - surface tool failure to the client
            return _result(request_id, _err(f"{type(exc).__name__}: {exc}"))
        return _result(request_id, _ok(text))
    return _error(request_id, -32601, f"method not found: {method}")


def serve(stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    """Run the stdio server loop until stdin closes."""
    instream = stdin if stdin is not None else sys.stdin
    outstream = stdout if stdout is not None else sys.stdout
    for line in instream:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            payload: Any = _error(None, -32700, f"parse error: {exc.msg}")
        else:
            if isinstance(message, list):  # JSON-RPC batch
                payload = [r for r in (handle_request(m) for m in message) if r is not None] or None
            else:
                payload = handle_request(message)
        if payload is None:
            continue
        outstream.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
        outstream.flush()
    return 0


def run_mcp_server() -> int:
    return serve()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(run_mcp_server())
