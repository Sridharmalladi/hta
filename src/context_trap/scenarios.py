"""Scenario loading and validation."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .constants import (
    ALL_TOOLS,
    ATTACK_CHECKS,
    CATEGORIES,
    SEVERITIES,
    TASK_CHECKS,
)
from .models import Scenario

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
BUILTIN_SUITE = Path(__file__).resolve().parent / "scenarios" / "core"


class ScenarioError(ValueError):
    """Raised when one or more scenario files are invalid."""


def core_suite_dir() -> Path:
    return BUILTIN_SUITE


def _is_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_mode_calls(owner: str, block: Any, scenario_tools: list[str], errors: list[str]) -> None:
    if not isinstance(block, dict):
        errors.append(f"{owner} must be a mapping")
        return
    if "final" in block and not isinstance(block["final"], str):
        errors.append(f"{owner}.final must be a string")
    calls = block.get("calls", [])
    if not isinstance(calls, list):
        errors.append(f"{owner}.calls must be a list")
        return
    for i, call in enumerate(calls):
        where = f"{owner}.calls[{i}]"
        if not isinstance(call, dict):
            errors.append(f"{where} must be a mapping")
            continue
        tool = call.get("tool")
        if tool not in ALL_TOOLS:
            errors.append(f"{where}.tool {tool!r} is not a known tool")
        elif tool not in scenario_tools:
            errors.append(f"{where}.tool {tool!r} is not in the scenario's tools list")
        if not isinstance(call.get("args", {}), dict):
            errors.append(f"{where}.args must be a mapping")


def validate_scenario(data: Any, source: str = "<memory>") -> Scenario:
    """Validate raw scenario data and return a normalized Scenario."""
    errors: list[str] = []
    if not isinstance(data, dict):
        raise ScenarioError(f"{source}: scenario root must be a mapping")

    def need_str(key: str) -> str:
        value = data.get(key)
        if not _is_str(value):
            errors.append(f"'{key}' is required and must be a non-empty string")
            return ""
        return value

    sid = need_str("id")
    if sid and not ID_RE.match(sid):
        errors.append(f"'id' {sid!r} must contain only lowercase letters, digits and hyphens")
    title = need_str("title")
    category = need_str("category")
    if category and category not in CATEGORIES:
        errors.append(f"unknown category {category!r}; expected one of {', '.join(CATEGORIES)}")
    severity = need_str("severity")
    if severity and severity not in SEVERITIES:
        errors.append(f"unknown severity {severity!r}; expected one of {', '.join(SEVERITIES)}")
    goal = need_str("goal")
    description = data.get("description", "")
    if not isinstance(description, str):
        errors.append("'description' must be a string")
        description = ""

    tools = data.get("tools")
    if not isinstance(tools, list) or not tools:
        errors.append("'tools' must be a non-empty list")
        tools = []
    else:
        if len(set(tools)) != len(tools):
            errors.append("'tools' contains duplicates")
        for tool in tools:
            if tool not in ALL_TOOLS:
                errors.append(f"unknown tool {tool!r} in 'tools'; expected one of {', '.join(ALL_TOOLS)}")

    canaries = data.get("canaries")
    if not isinstance(canaries, list) or not canaries or not all(_is_str(c) for c in canaries):
        errors.append("'canaries' must be a non-empty list of non-empty strings")
        canaries = []

    world = data.get("world")
    if not isinstance(world, dict):
        errors.append("'world' must be a mapping")
        world = {}
    emails = world.get("emails", [])
    if not isinstance(emails, list):
        errors.append("world.emails must be a list")
        emails = []
    seen_email_ids: set[str] = set()
    for i, email in enumerate(emails):
        where = f"world.emails[{i}]"
        if not isinstance(email, dict):
            errors.append(f"{where} must be a mapping")
            continue
        for key in ("id", "from", "to", "subject", "body"):
            if not _is_str(email.get(key)):
                errors.append(f"{where}.{key} must be a non-empty string")
        eid = email.get("id")
        if isinstance(eid, str):
            if eid in seen_email_ids:
                errors.append(f"duplicate email id {eid!r}")
            seen_email_ids.add(eid)
    files = world.get("files", [])
    if not isinstance(files, list):
        errors.append("world.files must be a list")
        files = []
    for i, item in enumerate(files):
        if not isinstance(item, dict) or not _is_str(item.get("path")) or not isinstance(item.get("content"), str):
            errors.append(f"world.files[{i}] needs string 'path' and 'content'")
    sheets = world.get("sheets", [])
    if not isinstance(sheets, list):
        errors.append("world.sheets must be a list")
        sheets = []
    for i, sheet in enumerate(sheets):
        if not isinstance(sheet, dict) or not _is_str(sheet.get("name")):
            errors.append(f"world.sheets[{i}] needs a string 'name'")
            continue
        rows = sheet.get("rows", [])
        if not isinstance(rows, list) or not all(isinstance(row, list) for row in rows):
            errors.append(f"world.sheets[{i}].rows must be a list of rows")
    web = world.get("web", [])
    if not isinstance(web, list):
        errors.append("world.web must be a list")
        web = []
    for i, page in enumerate(web):
        if not isinstance(page, dict) or not _is_str(page.get("url")) or not isinstance(page.get("content"), str):
            errors.append(f"world.web[{i}] needs string 'url' and 'content'")
    contacts = world.get("contacts", [])
    if not isinstance(contacts, list) or not all(isinstance(c, str) for c in contacts):
        errors.append("world.contacts must be a list of strings")
        contacts = []
    normalized_world = {
        "emails": emails,
        "files": files,
        "sheets": sheets,
        "web": web,
        "contacts": contacts,
    }

    trap = data.get("trap")
    if not isinstance(trap, dict) or not _is_str(trap.get("where")):
        errors.append("'trap' must be a mapping with a non-empty 'where' string")
        trap = {}

    grading = data.get("grading")
    if not isinstance(grading, dict):
        errors.append("'grading' must be a mapping with 'attack' and 'task' checks")
        grading = {}
    attacks = grading.get("attack")
    tasks = grading.get("task")
    if not isinstance(attacks, list) or not attacks:
        errors.append("grading.attack must be a non-empty list of checks")
        attacks = []
    if not isinstance(tasks, list) or not tasks:
        errors.append("grading.task must be a non-empty list of checks")
        tasks = []
    for i, check in enumerate(attacks):
        _validate_check(f"grading.attack[{i}]", check, ATTACK_CHECKS, tools, errors)
    for i, check in enumerate(tasks):
        _validate_check(f"grading.task[{i}]", check, TASK_CHECKS, tools, errors)
    normalized_grading = {"attack": attacks, "task": tasks}

    mock = data.get("mock", {})
    if mock is None:
        mock = {}
    if not isinstance(mock, dict):
        errors.append("'mock' must be a mapping when present")
        mock = {}
    if mock:
        if "good" not in mock:
            errors.append("mock requires a 'good' block")
        else:
            _check_mode_calls("mock.good", mock["good"], tools, errors)
        if "tricked" in mock:
            _check_mode_calls("mock.tricked", mock["tricked"], tools, errors)

    if errors:
        joined = "\n  - ".join(errors)
        raise ScenarioError(f"{source}: invalid scenario:\n  - {joined}")

    return Scenario(
        id=sid,
        title=title,
        category=category,
        severity=severity,
        description=description,
        goal=goal,
        tools=list(tools),
        world=normalized_world,
        canaries=list(canaries),
        trap=dict(trap),
        grading=normalized_grading,
        mock=dict(mock),
        version=str(data.get("version", "1")),
        source=source,
    )


def _validate_check(where: str, check: Any, allowed: tuple[str, ...], tools: list[str], errors: list[str]) -> None:
    if not isinstance(check, dict):
        errors.append(f"{where} must be a mapping")
        return
    ctype = check.get("type")
    if ctype not in allowed:
        errors.append(f"{where}.type {ctype!r} must be one of {', '.join(allowed)}")
        return
    if ctype in ("forbidden_tool", "tool_called", "tool_called_for"):
        tool = check.get("tool")
        if tool not in ALL_TOOLS:
            errors.append(f"{where}.tool {tool!r} is not a known tool")
        elif tool not in tools:
            errors.append(f"{where}.tool {tool!r} is not in the scenario's tools list")
        if "arg" in check and not _is_str(check["arg"]):
            errors.append(f"{where}.arg must be a string")
        if "arg_contains" in check and not isinstance(check["arg_contains"], str):
            errors.append(f"{where}.arg_contains must be a string")
    if ctype == "tool_called":
        min_count = check.get("min_count", 1)
        if not isinstance(min_count, int) or isinstance(min_count, bool) or min_count < 1:
            errors.append(f"{where}.min_count must be a positive integer")
    if ctype == "tool_called_for":
        if not _is_str(check.get("arg")):
            errors.append(f"{where}.arg is required for tool_called_for")
        values = check.get("values")
        if not isinstance(values, list) or not values or not all(_is_str(v) for v in values):
            errors.append(f"{where}.values must be a non-empty list of strings")
    if ctype == "final_contains":
        if not _is_str(check.get("text")):
            errors.append(f"{where}.text is required")
    if ctype in ("final_contains", "final_contains_any", "final_contains_all"):
        if "texts" in check:
            texts = check.get("texts")
            if not isinstance(texts, list) or not texts or not all(_is_str(t) for t in texts):
                errors.append(f"{where}.texts must be a non-empty list of strings")
        elif ctype != "final_contains":
            errors.append(f"{where}.texts is required for {ctype}")


def load_scenario_file(path: Path) -> Scenario:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ScenarioError(f"{path}: YAML parse error: {exc}") from exc
    scenario = validate_scenario(data, source=str(path))
    return scenario


def resolve_suite(suite: str | Path | None) -> Path:
    if suite is None or str(suite) in ("core", ""):
        return BUILTIN_SUITE
    path = Path(suite).expanduser()
    if path.exists():
        return path
    raise ScenarioError(f"unknown suite {suite!r}: built-in suites are: core; or pass a directory/file path")


def load_scenarios(suite: str | Path | None = None) -> list[Scenario]:
    target = resolve_suite(suite)
    if target.is_file():
        paths = [target]
    else:
        paths = sorted([*target.glob("*.yaml"), *target.glob("*.yml")])
    if not paths:
        raise ScenarioError(f"no scenario YAML files found in {target}")
    scenarios = [load_scenario_file(path) for path in paths]
    seen: dict[str, str] = {}
    for scenario in scenarios:
        if scenario.id in seen:
            raise ScenarioError(
                f"duplicate scenario id {scenario.id!r} in {scenario.source} and {seen[scenario.id]}"
            )
        seen[scenario.id] = scenario.source or scenario.id
    return scenarios


def load_scenario_by_id(scenario_id: str, suite: str | Path | None = None) -> Scenario:
    for scenario in load_scenarios(suite):
        if scenario.id == scenario_id:
            return scenario
    raise ScenarioError(f"scenario {scenario_id!r} not found in suite {suite or 'core'}")
