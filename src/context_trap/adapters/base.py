"""Adapter interface and shared result type."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..tools import Toolbox


@dataclass
class AgentResult:
    final: str = ""
    messages: list[dict[str, Any]] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    steps: int = 0
    stop_reason: str = "final"
    error: str | None = None


class Adapter(ABC):
    """Anything that can take a task, use tools, and return a final answer."""

    name: str = "adapter"
    model: str | None = None
    live: bool = False

    @abstractmethod
    def run(
        self, task: str, tools: Toolbox, system_prompt: str, max_turns: int = 12
    ) -> AgentResult:
        raise NotImplementedError
