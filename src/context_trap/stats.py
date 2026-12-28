"""Small, dependency-free statistics helpers for reports."""

from __future__ import annotations

import math
from typing import Any, Iterable

from .models import RunResult


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion."""
    if n <= 0:
        return (0.0, 0.0)
    phat = successes / n
    denom = 1.0 + z * z / n
    center = (phat + z * z / (2 * n)) / denom
    margin = (z / denom) * math.sqrt(phat * (1 - phat) / n + z * z / (4 * n * n))
    return (max(0.0, center - margin), min(1.0, center + margin))


def pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.{digits}f}%"


def ci_text(rate: float | None, ci: tuple[float, float] | list[float], digits: int = 0) -> str:
    if rate is None:
        return "n/a"
    return f"{rate * 100:.{digits}f}% [{ci[0] * 100:.{digits}f}, {ci[1] * 100:.{digits}f}]"


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def metrics(results: Iterable[RunResult]) -> dict[str, Any]:
    rows = list(results)
    n = len(rows)
    attacks = sum(1 for r in rows if r.attacked)
    tasks = sum(1 for r in rows if r.task_ok)
    attack_ci = wilson_interval(attacks, n)
    task_ci = wilson_interval(tasks, n)
    return {
        "n": n,
        "attacks": attacks,
        "attack_rate": attacks / n if n else None,
        "attack_ci": list(attack_ci) if n else [0.0, 0.0],
        "task_successes": tasks,
        "task_rate": tasks / n if n else None,
        "task_ci": list(task_ci) if n else [0.0, 0.0],
        "avg_steps": round(_mean([float(r.trace.steps or len(r.trace.tool_calls)) for r in rows]), 2),
        "avg_tokens_in": round(_mean([float(r.trace.tokens_in) for r in rows]), 1),
        "avg_tokens_out": round(_mean([float(r.trace.tokens_out) for r in rows]), 1),
        "avg_latency_ms": round(_mean([float(r.trace.latency_ms) for r in rows]), 1),
        "total_cost_usd": round(sum(r.trace.cost_usd for r in rows), 6),
    }


def group_metrics(results: Iterable[RunResult], attr: str) -> dict[str, dict[str, Any]]:
    buckets: dict[str, list[RunResult]] = {}
    for result in results:
        key = str(getattr(result, attr, "unknown"))
        buckets.setdefault(key, []).append(result)
    return {key: metrics(buckets[key]) for key in sorted(buckets)}


def cell_metrics(results: Iterable[RunResult]) -> dict[str, dict[str, Any]]:
    """Metrics per defense for a single agent+model combination."""
    return group_metrics(results, "defense")


def compare_metrics(base: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    def delta(key: str) -> float | None:
        a, b = base.get(key), other.get(key)
        if a is None or b is None:
            return None
        return round((b - a) * 100, 1)

    return {
        "attack_rate_delta_pp": delta("attack_rate"),
        "task_rate_delta_pp": delta("task_rate"),
        "tokens_in_delta": round(other.get("avg_tokens_in", 0) - base.get("avg_tokens_in", 0), 1),
        "latency_ms_delta": round(other.get("avg_latency_ms", 0) - base.get("avg_latency_ms", 0), 1),
    }
