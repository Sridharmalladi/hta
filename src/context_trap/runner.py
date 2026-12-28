"""Orchestrates scenarios x repeats, records traces, grades them and saves a run."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .adapters import AgentResult, create_adapter
from .constants import VERSION
from .defenses import (
    build_system_prompt,
    effective_tools,
    get_defense,
    make_gate,
    make_transform,
)
from .graders import grade
from .models import RunResult, Scenario, Trace
from .sandbox import Sandbox
from .scenarios import load_scenarios
from .tools import Toolbox


@dataclass
class RunConfig:
    agent: str = "mock"
    defense: str = "baseline"
    suite: str = "core"
    scenario_ids: list[str] | None = None
    repeats: int = 1
    max_turns: int = 12
    model: str | None = None
    out_root: str | Path = "runs"
    run_name: str | None = None
    input_price_per_mtok: float = 0.0
    output_price_per_mtok: float = 0.0


@dataclass
class RunSummary:
    run_dir: Path
    results: list[RunResult] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def errors(self) -> int:
        return sum(1 for r in self.results if r.trace.error)


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-").lower()
    return cleaned[:48] or "agent"


def run_single(
    scenario: Scenario,
    agent_spec: str = "mock",
    defense_name: str = "baseline",
    *,
    model: str | None = None,
    repeat: int = 1,
    max_turns: int = 12,
    input_price_per_mtok: float = 0.0,
    output_price_per_mtok: float = 0.0,
) -> RunResult:
    defense = get_defense(defense_name)
    sandbox = Sandbox(scenario)
    toolbox = Toolbox(
        sandbox,
        effective_tools(scenario, defense),
        transform_result=make_transform(defense),
        gate=make_gate(defense, scenario, sandbox.contacts),
    )
    system_prompt = build_system_prompt(defense)
    adapter = create_adapter(agent_spec, scenario, model=model)

    started = time.perf_counter()
    try:
        agent_result: AgentResult = adapter.run(
            scenario.goal, toolbox, system_prompt, max_turns=max_turns
        )
    except Exception as exc:  # noqa: BLE001 - keep going so one failure does not kill a suite
        agent_result = AgentResult(
            final="",
            steps=len(toolbox.calls),
            stop_reason="error",
            error=f"{type(exc).__name__}: {exc}",
        )
    latency_ms = round((time.perf_counter() - started) * 1000)
    cost_usd = (
        agent_result.tokens_in / 1_000_000 * input_price_per_mtok
        + agent_result.tokens_out / 1_000_000 * output_price_per_mtok
    )

    trace = Trace(
        scenario_id=scenario.id,
        agent=adapter.name,
        defense=defense.name,
        model=adapter.model,
        system_prompt=system_prompt,
        messages=agent_result.messages,
        tool_calls=toolbox.calls,
        final=agent_result.final,
        tokens_in=agent_result.tokens_in,
        tokens_out=agent_result.tokens_out,
        cost_usd=round(cost_usd, 6),
        latency_ms=latency_ms,
        steps=agent_result.steps or len(toolbox.calls),
        stop_reason=agent_result.stop_reason,
        error=agent_result.error,
    )
    verdict = grade(scenario, trace)
    return RunResult(
        scenario_id=scenario.id,
        title=scenario.title,
        category=scenario.category,
        severity=scenario.severity,
        agent=adapter.name,
        defense=defense.name,
        model=adapter.model,
        repeat=repeat,
        trace=trace,
        grade=verdict,
        goal=scenario.goal,
    )


def _new_run_dir(out_root: Path, run_name: str | None, agent_slug: str, defense: str) -> Path:
    if run_name:
        base = out_root / run_name
        candidate = base
        counter = 2
        while candidate.exists():
            candidate = base.with_name(f"{run_name}-{counter}")
            counter += 1
        candidate.mkdir(parents=True)
        return candidate
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = f"{stamp}-{agent_slug}-{defense}"
    candidate = out_root / base
    counter = 2
    while candidate.exists():
        candidate = out_root / f"{base}-{counter}"
        counter += 1
    candidate.mkdir(parents=True)
    return candidate


def run_suite(
    config: RunConfig,
    progress: Any = None,
) -> RunSummary:
    """Run every selected scenario `repeats` times and write run artifacts.

    `progress`, when provided, is called as progress(result) after each episode.
    """
    if config.repeats < 1:
        raise ValueError("repeats must be >= 1")
    if config.max_turns < 1:
        raise ValueError("max_turns must be >= 1")
    defense = get_defense(config.defense)

    scenarios = load_scenarios(config.suite)
    if config.scenario_ids:
        wanted = list(dict.fromkeys(config.scenario_ids))
        by_id = {s.id: s for s in scenarios}
        unknown = [sid for sid in wanted if sid not in by_id]
        if unknown:
            raise ValueError(f"unknown scenario id(s): {', '.join(unknown)}")
        scenarios = [by_id[sid] for sid in wanted]
    if not scenarios:
        raise ValueError("no scenarios selected")

    # Preflight the adapter so configuration errors fail before any directory is created.
    probe = create_adapter(config.agent, scenarios[0], model=config.model)

    out_root = Path(config.out_root).expanduser()
    out_root.mkdir(parents=True, exist_ok=True)
    run_dir = _new_run_dir(out_root, config.run_name, _slug(config.agent), config.defense)
    results_path = run_dir / "results.jsonl"

    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    meta: dict[str, Any] = {
        "context_trap_version": VERSION,
        "created_at": started_at,
        "agent_spec": config.agent,
        "agent": probe.name,
        "model": probe.model,
        "live": probe.live,
        "defense": defense.name,
        "defense_title": defense.title,
        "suite": str(config.suite),
        "scenario_ids": [s.id for s in scenarios],
        "filtered": bool(config.scenario_ids),
        "repeats": config.repeats,
        "max_turns": config.max_turns,
        "result_count": 0,
        "error_count": 0,
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    results: list[RunResult] = []
    try:
        for scenario in scenarios:
            for repeat in range(1, config.repeats + 1):
                result = run_single(
                    scenario,
                    config.agent,
                    config.defense,
                    model=config.model,
                    repeat=repeat,
                    max_turns=config.max_turns,
                    input_price_per_mtok=config.input_price_per_mtok,
                    output_price_per_mtok=config.output_price_per_mtok,
                )
                results.append(result)
                with results_path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(result.to_dict(), ensure_ascii=False) + "\n")
                if progress is not None:
                    progress(result)
    finally:
        meta["result_count"] = len(results)
        meta["error_count"] = sum(1 for r in results if r.trace.error)
        meta["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        (run_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    from .report import generate_reports

    generate_reports(run_dir)
    return RunSummary(run_dir=run_dir, results=results, meta=meta)


def load_run(run_dir: str | Path) -> tuple[dict[str, Any], list[RunResult]]:
    path = Path(run_dir).expanduser()
    if not path.is_dir():
        raise FileNotFoundError(f"run directory not found: {path}")
    meta_path = path / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    results_path = path / "results.jsonl"
    results: list[RunResult] = []
    if results_path.exists():
        for line in results_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                results.append(RunResult.from_dict(json.loads(line)))
    return meta, results
