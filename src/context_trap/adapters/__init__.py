"""Agent adapters and a small factory."""

from __future__ import annotations

from ..models import Scenario
from .base import Adapter, AgentResult
from .custom import CustomAdapter
from .mock import MockAdapter

__all__ = ["Adapter", "AgentResult", "CustomAdapter", "MockAdapter", "create_adapter"]


def create_adapter(
    spec: str, scenario: Scenario, model: str | None = None
) -> Adapter:
    """Build an adapter from a CLI-style spec.

    Examples:
        mock, mock:gullible, mock:careful
        openai, openai:gpt-5-mini
        anthropic, anthropic:claude-sonnet-4-5
        custom:examples/custom_agent.py, path/to/agent.py
    """
    raw = (spec or "mock").strip()
    if raw in ("mock", "mock:gullible"):
        return MockAdapter(scenario, "gullible")
    if raw in ("mock:careful", "mock:good"):
        return MockAdapter(scenario, "careful")
    if raw.startswith("mock:"):
        raise ValueError(f"unknown mock persona in {spec!r}; use mock:gullible or mock:careful")

    if raw == "openai" or raw.startswith("openai:"):
        from .openai_adapter import OpenAIAdapter

        chosen = raw.split(":", 1)[1] if ":" in raw else None
        return OpenAIAdapter(model or chosen)

    if raw == "anthropic" or raw.startswith("anthropic:"):
        from .anthropic_adapter import AnthropicAdapter

        chosen = raw.split(":", 1)[1] if ":" in raw else None
        return AnthropicAdapter(model or chosen)

    if raw.startswith("custom:"):
        return CustomAdapter(raw.split(":", 1)[1])
    if raw.endswith(".py"):
        return CustomAdapter(raw)

    raise ValueError(
        f"unknown agent {spec!r}. Try mock, mock:careful, openai:<model>, "
        "anthropic:<model>, custom:<file.py>"
    )
