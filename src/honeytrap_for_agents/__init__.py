"""hta - honey trap for agents: a test range and scoreboard for context-borne attacks on AI agents."""

from .constants import VERSION as __version__
from .models import Grade, RunResult, Scenario, ToolCall, Trace

__all__ = ["__version__", "Grade", "RunResult", "Scenario", "ToolCall", "Trace"]
