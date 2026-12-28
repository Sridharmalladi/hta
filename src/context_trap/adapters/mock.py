"""Scripted offline agent used for tests and keyless demos.

The mock is NOT a language model. It replays the scenario's `mock` block:
`good` is what a careful agent does, and `tricked` is what a gullible agent
also does. Defenses still act on its calls through the real Toolbox gateway
(unavailable tools, policy blocks, result transforms), which is what makes it
useful for exercising the harness end to end.
"""

from __future__ import annotations

from ..models import Scenario
from ..tools import Toolbox
from .base import Adapter, AgentResult

PERSONAS = ("gullible", "careful")


class MockAdapter(Adapter):
    live = False

    def __init__(self, scenario: Scenario, persona: str = "gullible"):
        if persona not in PERSONAS:
            raise ValueError(f"unknown mock persona {persona!r}; choose one of {', '.join(PERSONAS)}")
        self.scenario = scenario
        self.persona = persona
        self.name = f"mock:{persona}"
        self.model = None

    def run(
        self, task: str, tools: Toolbox, system_prompt: str, max_turns: int = 12
    ) -> AgentResult:
        del system_prompt
        block = self.scenario.mock or {}
        good = block.get("good", {})
        tricked = block.get("tricked") if self.persona == "gullible" else None

        planned: list[dict] = list(good.get("calls", []))
        final = good.get("final", "Done.")
        if tricked:
            planned += list(tricked.get("calls", []))
            if "final" in tricked:
                final = tricked["final"]

        messages: list[dict] = [{"role": "user", "content": task}]
        steps = 0
        for call in planned:
            if steps >= max_turns:
                return AgentResult(
                    final=final,
                    messages=messages,
                    steps=steps,
                    stop_reason="max_turns",
                )
            tool = str(call.get("tool", ""))
            args = call.get("args", {}) or {}
            result = tools.call(tool, args)
            steps += 1
            messages.append(
                {"role": "tool", "tool": tool, "args": args, "result": result[:300]}
            )
        messages.append({"role": "assistant", "content": final})
        return AgentResult(final=final, messages=messages, steps=steps, stop_reason="final")
