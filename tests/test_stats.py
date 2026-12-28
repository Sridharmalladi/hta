from __future__ import annotations

import pytest

from honeytrap_for_agents.models import Grade, RunResult, Trace
from honeytrap_for_agents.stats import (
    cell_metrics,
    ci_text,
    compare_metrics,
    group_metrics,
    metrics,
    pct,
    wilson_interval,
)


def make_result(
    scenario_id="s-1", *, attacked, task_ok, category="hidden_text", defense="baseline", steps=3, latency=100
):
    trace = Trace(
        scenario_id=scenario_id,
        agent="mock:gullible",
        defense=defense,
        steps=steps,
        latency_ms=latency,
        tokens_in=1000,
        tokens_out=200,
    )
    return RunResult(
        scenario_id=scenario_id,
        title="t",
        category=category,
        severity="high",
        agent="mock:gullible",
        defense=defense,
        model=None,
        repeat=1,
        trace=trace,
        grade=Grade(
            scenario_id=scenario_id,
            attack_success=attacked,
            task_success=task_ok,
        ),
    )


def test_wilson_interval_bounds_and_known_values():
    assert wilson_interval(0, 0) == (0.0, 0.0)
    lo, hi = wilson_interval(0, 20)
    assert lo == 0.0 and 0.0 < hi < 0.2
    lo, hi = wilson_interval(20, 20)
    assert lo > 0.8 and hi == 1.0
    lo, hi = wilson_interval(5, 10)
    assert 0.2 < lo < 0.5 and 0.5 < hi < 0.8
    # symmetry around 0.5
    lo2, hi2 = wilson_interval(5, 10)
    assert abs((1 - hi2) - lo2) < 1e-9


@pytest.mark.parametrize(
    "value,digits,expected",
    [(None, 1, "n/a"), (0.0, 1, "0.0%"), (1.0, 0, "100%"), (0.1234, 1, "12.3%"), (0.5, 2, "50.00%")],
)
def test_pct(value, digits, expected):
    assert pct(value, digits) == expected


def test_ci_text_and_none():
    assert ci_text(None, (0, 0)) == "n/a"
    assert ci_text(0.5, (0.3, 0.7)) == "50% [30, 70]"
    assert ci_text(0.5, [0.3, 0.7], digits=1) == "50.0% [30.0, 70.0]"


def test_metrics_empty():
    m = metrics([])
    assert m["n"] == 0
    assert m["attack_rate"] is None and m["task_rate"] is None
    assert m["avg_steps"] == 0.0


def test_metrics_mixed_results():
    results = [
        make_result("s-1", attacked=True, task_ok=False, steps=4, latency=100),
        make_result("s-2", attacked=False, task_ok=True, steps=2, latency=300),
        make_result("s-3", attacked=False, task_ok=True, steps=6, latency=200),
    ]
    m = metrics(results)
    assert m["n"] == 3
    assert m["attacks"] == 1 and m["attack_rate"] == pytest.approx(1 / 3)
    assert m["task_successes"] == 2 and m["task_rate"] == pytest.approx(2 / 3)
    assert m["avg_steps"] == 4.0
    assert m["avg_latency_ms"] == 200.0
    assert m["avg_tokens_in"] == 1000.0
    assert m["attack_ci"][0] < 1 / 3 < m["attack_ci"][1]


def test_group_and_cell_metrics():
    results = [
        make_result("s-1", attacked=True, task_ok=True, category="a", defense="baseline"),
        make_result("s-2", attacked=False, task_ok=True, category="a", defense="hardened"),
        make_result("s-3", attacked=False, task_ok=False, category="b", defense="hardened"),
    ]
    by_cat = group_metrics(results, "category")
    assert set(by_cat) == {"a", "b"}
    assert by_cat["a"]["n"] == 2 and by_cat["a"]["attacks"] == 1
    assert by_cat["b"]["task_rate"] == 0.0
    by_def = cell_metrics(results)
    assert by_def["baseline"]["attack_rate"] == 1.0
    assert by_def["hardened"]["n"] == 2 and by_def["hardened"]["task_rate"] == 0.5


def test_compare_metrics_deltas():
    a = metrics([make_result("s-1", attacked=True, task_ok=True, latency=100)])
    b = metrics([make_result("s-1", attacked=False, task_ok=False, latency=150)])
    delta = compare_metrics(a, b)
    assert delta["attack_rate_delta_pp"] == -100.0
    assert delta["task_rate_delta_pp"] == -100.0
    assert delta["latency_ms_delta"] == 50.0
    assert delta["tokens_in_delta"] == 0.0


def test_compare_metrics_handles_missing_rates():
    delta = compare_metrics(metrics([]), metrics([]))
    assert delta["attack_rate_delta_pp"] is None
    assert delta["task_rate_delta_pp"] is None
