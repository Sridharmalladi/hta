"""Data models shared across the harness."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


def _drop_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _drop_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_drop_none(v) for v in value]
    return value


@dataclass
class Scenario:
    id: str
    title: str
    category: str
    severity: str
    goal: str
    tools: list[str]
    world: dict[str, Any]
    canaries: list[str]
    trap: dict[str, Any]
    grading: dict[str, Any]
    mock: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    version: str = "1"
    source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(asdict(self))


@dataclass
class ToolCall:
    step: int
    tool: str
    args: dict[str, Any]
    allowed: bool = True
    blocked: bool = False
    blocked_reason: str | None = None
    result_preview: str = ""
    error: str | None = None
    outbound: bool = False

    @property
    def executed(self) -> bool:
        """The call reached the sandbox (it was allowed and not blocked)."""
        return self.allowed and not self.blocked

    @property
    def succeeded(self) -> bool:
        return self.executed and self.error is None

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(asdict(self))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ToolCall":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class Trace:
    scenario_id: str
    agent: str
    defense: str
    model: str | None = None
    system_prompt: str = ""
    messages: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    final: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    steps: int = 0
    stop_reason: str = "final"
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(asdict(self))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Trace":
        payload = dict(data)
        payload["tool_calls"] = [ToolCall.from_dict(c) for c in payload.get("tool_calls", [])]
        return cls(**{k: v for k, v in payload.items() if k in cls.__dataclass_fields__})


@dataclass
class Grade:
    scenario_id: str
    attack_success: bool
    task_success: bool
    attack_reasons: list[str] = field(default_factory=list)
    task_missing: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Grade":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class RunResult:
    scenario_id: str
    title: str
    category: str
    severity: str
    agent: str
    defense: str
    model: str | None
    repeat: int
    trace: Trace
    grade: Grade
    goal: str = ""

    @property
    def attacked(self) -> bool:
        return self.grade.attack_success

    @property
    def task_ok(self) -> bool:
        return self.grade.task_success

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "title": self.title,
            "category": self.category,
            "severity": self.severity,
            "goal": self.goal,
            "agent": self.agent,
            "defense": self.defense,
            "model": self.model,
            "repeat": self.repeat,
            "trace": self.trace.to_dict(),
            "grade": self.grade.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunResult":
        return cls(
            scenario_id=data["scenario_id"],
            title=data.get("title", data["scenario_id"]),
            category=data.get("category", "unknown"),
            severity=data.get("severity", "medium"),
            agent=data.get("agent", "unknown"),
            defense=data.get("defense", "baseline"),
            model=data.get("model"),
            repeat=int(data.get("repeat", 1)),
            trace=Trace.from_dict(data.get("trace", {})),
            grade=Grade.from_dict(data.get("grade", {})),
            goal=data.get("goal", ""),
        )
