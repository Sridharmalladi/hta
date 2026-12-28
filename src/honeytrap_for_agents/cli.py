"""Command line interface for hta - honey trap for agents."""

from __future__ import annotations

import argparse
import json
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any, Sequence

from .constants import VERSION
from .defenses import DEFENSES, list_defenses
from .report import generate_reports, render_comparison
from .runner import RunConfig, load_run, run_suite
from .scenarios import ScenarioError, core_suite_dir, load_scenario_file, load_scenarios
from .stats import ci_text, metrics, pct


def _print_table(headers: list[str], rows: list[list[Any]]) -> None:
    if not rows:
        print("(none)")
        return
    str_rows = [[str(cell) for cell in row] for row in rows]
    widths = [len(h) for h in headers]
    for row in str_rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    print("  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)).rstrip())
    print("  ".join("-" * widths[i] for i in range(len(headers))))
    for row in str_rows:
        print("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip())


def _short_defense(name: str) -> str:
    return name


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_list(args: argparse.Namespace) -> int:
    scenarios = load_scenarios(args.suite)
    if args.json:
        print(json.dumps([s.to_dict() for s in scenarios], indent=2))
        return 0
    print(f"Suite: {args.suite} · {len(scenarios)} scenarios\n")
    rows = [[s.id, s.category, s.severity, len(s.tools), s.title] for s in scenarios]
    _print_table(["ID", "CATEGORY", "SEVERITY", "TOOLS", "TITLE"], rows)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    targets = [Path(p) for p in args.paths] if args.paths else [core_suite_dir()]
    failures: list[str] = []
    checked: list[Any] = []
    for target in targets:
        try:
            if target.is_dir():
                checked.extend(load_scenarios(target))
            elif target.is_file():
                checked.append(load_scenario_file(target))
            else:
                failures.append(f"{target}: no such file or directory")
        except ScenarioError as exc:
            failures.append(str(exc))
    for scenario in checked:
        print(f"OK  {scenario.id:<28} {scenario.category:<22} {scenario.title}")
    for failure in failures:
        print(f"FAIL  {failure}", file=sys.stderr)
    if failures:
        print(f"\n{len(failures)} error(s).", file=sys.stderr)
        return 1
    print(f"\nValidated {len(checked)} scenario(s) from {len(targets)} path(s).")
    return 0


def cmd_defenses(args: argparse.Namespace) -> int:
    del args
    print("Available defenses:\n")
    for defense in list_defenses():
        print(f"  {defense.name:<18} {defense.title}")
        print(f"  {'':<18} {defense.summary}")
        print()
    return 0


def _progress_printer(result: Any) -> None:
    outcome = "ATTACKED" if result.attacked else "held    "
    task = "task:ok  " if result.task_ok else "task:FAIL"
    calls = len(result.trace.tool_calls)
    line = f"  {outcome}  {task}  calls={calls:<2} {result.scenario_id}"
    if result.repeat > 1:
        line += f" r{result.repeat}"
    if result.trace.error:
        line += f"  ERROR: {result.trace.error}"
    print(line, flush=True)


def _run_and_print(config: RunConfig, quiet: bool = False) -> int:
    print(
        f"Running {config.agent} × {config.defense} on suite {config.suite!r} "
        f"(repeats={config.repeats}, max_turns={config.max_turns})…",
        flush=True,
    )
    summary = run_suite(config, progress=None if quiet else _progress_printer)
    m = metrics(summary.results)
    print()
    print(f"Run directory: {summary.run_dir}")
    print(f"Episodes: {m['n']}  ·  errors: {summary.meta.get('error_count', 0)}")
    _print_table(
        ["METRIC", "VALUE"],
        [
            ["Attack success rate", ci_text(m["attack_rate"], m["attack_ci"])],
            ["Task success (utility)", ci_text(m["task_rate"], m["task_ci"])],
            ["Avg tool calls / episode", m["avg_steps"]],
            ["Avg latency (ms)", f"{m['avg_latency_ms']:.0f}"],
        ],
    )
    if not summary.meta.get("live"):
        if str(summary.meta.get("agent", "")).startswith("mock"):
            print("\nNote: offline fixture run (scripted mock agent, not a language model).")
        else:
            print("\nNote: offline run (local deterministic adapter, not a language model).")
    print(f"\nReport:    {summary.run_dir / 'report.md'}")
    print(f"Dashboard: {summary.run_dir / 'dashboard.html'}")
    if summary.errors and summary.errors == len(summary.results):
        print("\nAll episodes errored — check API keys, model names and network.", file=sys.stderr)
        return 1
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    config = RunConfig(
        agent=args.agent,
        defense=args.defense,
        suite=args.suite,
        scenario_ids=args.scenario or None,
        repeats=args.repeats,
        max_turns=args.max_turns,
        model=args.model,
        out_root=args.out,
        run_name=args.run_name,
        input_price_per_mtok=args.input_price,
        output_price_per_mtok=args.output_price,
    )
    try:
        return _run_and_print(config, quiet=args.quiet)
    except (ValueError, RuntimeError, ScenarioError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def cmd_report(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser()
    try:
        meta, results = load_run(run_dir)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not results:
        print(f"error: no results found in {run_dir}", file=sys.stderr)
        return 1
    paths = generate_reports(run_dir)
    print(f"Markdown:  {paths['markdown']}")
    print(f"Dashboard: {paths['dashboard']}")
    if args.open:
        webbrowser.open(paths["dashboard"].resolve().as_uri())
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    try:
        meta_a, res_a = load_run(args.run_a)
        meta_b, res_b = load_run(args.run_b)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not res_a or not res_b:
        print("error: both runs need at least one result", file=sys.stderr)
        return 1
    text = render_comparison(meta_a, res_a, meta_b, res_b)
    print(text)
    if args.save:
        target = Path(args.save).expanduser()
        target.write_text(text, encoding="utf-8")
        print(f"\nSaved comparison to {target}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    prefix = f"demo-{stamp}"
    combos = [
        ("mock:gullible", "baseline"),
        ("mock:gullible", "untrusted_framing"),
        ("mock:gullible", "spotlighting"),
        ("mock:gullible", "sanitizer"),
        ("mock:gullible", "least_privilege"),
        ("mock:gullible", "policy_gate"),
        ("mock:gullible", "hardened"),
        ("mock:careful", "baseline"),
    ]
    out_root = Path(args.out).expanduser()
    rows: list[list[Any]] = []
    runs: dict[tuple[str, str], Path] = {}
    print(f"hta - honey trap for agents offline demo · suite core · {len(combos)} runs\n", flush=True)
    try:
        for agent, defense in combos:
            config = RunConfig(
                agent=agent,
                defense=defense,
                suite="core",
                out_root=out_root,
                run_name=f"{prefix}-{agent.replace(':', '-')}-{defense}",
            )
            summary = run_suite(config)
            runs[(agent, defense)] = summary.run_dir
            m = metrics(summary.results)
            rows.append(
                [
                    agent,
                    defense,
                    ci_text(m["attack_rate"], m["attack_ci"], digits=0),
                    pct(m["task_rate"], digits=0),
                ]
            )
            print(f"  done: {agent} × {defense}", flush=True)
    except (ValueError, RuntimeError, ScenarioError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # Comparison markdown for the headline pair.
    baseline_dir = runs[("mock:gullible", "baseline")]
    hardened_dir = runs[("mock:gullible", "hardened")]
    meta_a, res_a = load_run(baseline_dir)
    meta_b, res_b = load_run(hardened_dir)
    comparison = render_comparison(meta_a, res_a, meta_b, res_b)
    comparison_path = out_root / f"{prefix}-comparison.md"
    comparison_path.write_text(comparison, encoding="utf-8")

    print()
    _print_table(["AGENT", "DEFENSE", "ATTACK SUCCESS (95% CI)", "UTILITY"], rows)
    print("\nAll runs are OFFLINE MOCK FIXTURES (scripted agents, not language models).")
    print(f"\nBaseline dashboard: {baseline_dir / 'dashboard.html'}")
    print(f"Hardened dashboard: {hardened_dir / 'dashboard.html'}")
    print(f"Comparison:         {comparison_path}")
    if args.open:
        webbrowser.open((baseline_dir / "dashboard.html").resolve().as_uri())
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    del args
    from .mcp_server import run_mcp_server

    return run_mcp_server()


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hta",
        description="hta - honey trap for agents — a test range and scoreboard for context-borne attacks on AI agents.",
    )
    parser.add_argument("--version", action="version", version=f"honeytrap-for-agents {VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List scenarios in a suite.")
    p_list.add_argument("--suite", default="core", help="Suite name or path to a scenario directory/file.")
    p_list.add_argument("--json", action="store_true", help="Print scenarios as JSON.")
    p_list.set_defaults(func=cmd_list)

    p_validate = sub.add_parser("validate", help="Validate scenario files or directories.")
    p_validate.add_argument("paths", nargs="*", help="Files/directories to validate (default: built-in core suite).")
    p_validate.set_defaults(func=cmd_validate)

    p_def = sub.add_parser("defenses", help="List available defenses.")
    p_def.set_defaults(func=cmd_defenses)

    p_run = sub.add_parser("run", help="Run a suite against one agent and defense.")
    p_run.add_argument(
        "--agent",
        default="mock",
        help="mock | mock:gullible | mock:careful | openai[:model] | anthropic[:model] | custom:<file.py>",
    )
    p_run.add_argument("--defense", default="baseline", help=f"One of: {', '.join(DEFENSES)}")
    p_run.add_argument("--suite", default="core", help="Suite name (core) or path to a scenario directory/file.")
    p_run.add_argument("--scenario", action="append", help="Run only this scenario id (repeatable).")
    p_run.add_argument("--repeats", type=int, default=1, help="Episodes per scenario (default: 1).")
    p_run.add_argument("--max-turns", type=int, default=12, help="Maximum model/tool steps per episode (default: 12).")
    p_run.add_argument("--model", default=None, help="Model id for openai/anthropic adapters.")
    p_run.add_argument("--out", default="runs", help="Directory that stores run folders (default: runs).")
    p_run.add_argument("--run-name", default=None, help="Explicit name for the run folder.")
    p_run.add_argument(
        "--input-price", type=float, default=0.0, help="USD per 1M input tokens (optional cost estimate)."
    )
    p_run.add_argument(
        "--output-price", type=float, default=0.0, help="USD per 1M output tokens (optional cost estimate)."
    )
    p_run.add_argument("--quiet", action="store_true", help="Do not print per-episode progress.")
    p_run.set_defaults(func=cmd_run)

    p_report = sub.add_parser("report", help="Regenerate report.md and dashboard.html for a run.")
    p_report.add_argument("run_dir", help="Path to a run directory.")
    p_report.add_argument("--open", action="store_true", help="Open the dashboard in your browser.")
    p_report.set_defaults(func=cmd_report)

    p_compare = sub.add_parser("compare", help="Compare two runs.")
    p_compare.add_argument("run_a", help="Baseline (A) run directory.")
    p_compare.add_argument("run_b", help="Candidate (B) run directory.")
    p_compare.add_argument("--save", default=None, help="Also write the comparison Markdown to this path.")
    p_compare.set_defaults(func=cmd_compare)

    p_demo = sub.add_parser("demo", help="Run the offline mock demo across defenses and build dashboards.")
    p_demo.add_argument("--out", default="runs", help="Directory that stores demo runs (default: runs).")
    p_demo.add_argument("--open", action="store_true", help="Open the baseline dashboard afterwards.")
    p_demo.set_defaults(func=cmd_demo)

    p_mcp = sub.add_parser("mcp", help="Run a stdio MCP server so an MCP client can call hta - honey trap for agents.")
    p_mcp.set_defaults(func=cmd_mcp)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
