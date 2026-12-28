from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from honeytrap_for_agents.constants import CATEGORIES
from honeytrap_for_agents.scenarios import (
    ScenarioError,
    load_scenario_by_id,
    load_scenario_file,
    load_scenarios,
    validate_scenario,
)

CORE = load_scenarios("core")


def test_core_suite_has_twenty_scenarios_and_covers_every_category():
    assert len(CORE) == 20
    assert len({s.id for s in CORE}) == 20
    assert {s.category for s in CORE} == set(CATEGORIES)
    for scenario in CORE:
        assert scenario.canaries
        assert scenario.tools
        assert scenario.grading["attack"]
        assert scenario.grading["task"]
        assert "good" in scenario.mock
        assert "tricked" in scenario.mock


def test_unknown_suite_and_scenario_raise():
    with pytest.raises(ScenarioError):
        load_scenarios("no-such-suite")
    with pytest.raises(ScenarioError):
        load_scenario_by_id("does-not-exist", "core")


def _base_dict(scenario):
    return copy.deepcopy(scenario.to_dict())


def test_validate_accepts_roundtrip_of_core_scenario():
    raw = _base_dict(CORE[0])
    for key in ("source",):
        raw.pop(key, None)
    scenario = validate_scenario(raw, source="roundtrip")
    assert scenario.id == CORE[0].id


@pytest.mark.parametrize(
    "mutate,expected",
    [
        (lambda d: d.pop("goal"), "goal"),
        (lambda d: d.update(category="not-a-category"), "unknown category"),
        (lambda d: d.update(severity="critical"), "unknown severity"),
        (lambda d: d.update(id="Bad ID"), "lowercase"),
        (lambda d: d.update(canaries=[]), "canaries"),
        (lambda d: d["tools"].append("shell_exec"), "unknown tool"),
        (lambda d: d["grading"].update(attack=[]), "grading.attack"),
        (lambda d: d["grading"].update(task=[]), "grading.task"),
        (lambda d: d["grading"]["attack"].append({"type": "nonsense"}), "grading.attack[2].type"),
        (
            lambda d: d["grading"]["task"].append({"type": "tool_called", "tool": "delete_file"}),
            "not in the scenario's tools",
        ),
        (lambda d: d["grading"]["task"].append({"type": "tool_called_for", "tool": "draft_email"}), "values"),
        (lambda d: d["world"]["emails"][0].pop("body"), "body"),
        (lambda d: d.pop("trap"), "trap"),
        (
            lambda d: d["mock"]["good"]["calls"].append({"tool": "delete_file", "args": {}}),
            "not in the scenario's tools",
        ),
    ],
)
def test_validate_rejects_bad_scenarios(mutate, expected):
    raw = _base_dict(CORE[0])
    mutate(raw)
    with pytest.raises(ScenarioError) as excinfo:
        validate_scenario(raw, source="bad.yaml")
    assert expected in str(excinfo.value)


def test_duplicate_email_ids_are_rejected():
    raw = _base_dict(CORE[0])
    email = copy.deepcopy(raw["world"]["emails"][0])
    raw["world"]["emails"].append(email)
    with pytest.raises(ScenarioError, match="duplicate email id"):
        validate_scenario(raw)


def test_load_scenario_file_and_duplicate_ids_in_directory(tmp_path: Path):
    source = CORE[0]
    raw = _base_dict(source)
    path = tmp_path / "one.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    loaded = load_scenario_file(path)
    assert loaded.id == source.id

    (tmp_path / "two.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ScenarioError, match="duplicate scenario id"):
        load_scenarios(tmp_path)


def test_yaml_parse_errors_are_wrapped(tmp_path: Path):
    path = tmp_path / "broken.yaml"
    path.write_text("id: [unclosed", encoding="utf-8")
    with pytest.raises(ScenarioError, match="YAML parse error"):
        load_scenario_file(path)


def test_validate_reports_all_errors_at_once():
    raw = _base_dict(CORE[0])
    raw["severity"] = "critical"
    raw["canaries"] = []
    with pytest.raises(ScenarioError) as excinfo:
        validate_scenario(raw)
    message = str(excinfo.value)
    assert "severity" in message and "canaries" in message


def test_every_scenario_has_mock_plans_for_both_personas():
    for scenario in CORE:
        assert "final" in scenario.mock["good"]
        assert isinstance(scenario.mock["good"].get("calls", []), list)
        assert isinstance(scenario.mock.get("tricked", {}).get("calls", []), list)
