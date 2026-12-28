"""Load a user-supplied agent file that follows the custom adapter contract.

The file must define:

    def run(task: str, tools: Toolbox, system_prompt: str) -> str | dict:

`tools.call(name, args)` is the sandbox; every call is recorded and gated.
Return a final string, or a dict with `final`, optional `messages`,
`tokens_in`, `tokens_out` and `steps`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

from ..tools import Toolbox
from .base import Adapter, AgentResult


class CustomAdapter(Adapter):
    live = False

    def __init__(self, path: str | Path):
        file_path = Path(path).expanduser().resolve()
        if not file_path.is_file():
            raise ValueError(f"custom adapter file not found: {file_path}")
        spec = importlib.util.spec_from_file_location(f"context_trap_custom_{file_path.stem}", file_path)
        if spec is None or spec.loader is None:
            raise ValueError(f"could not load custom adapter from {file_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        run_fn = getattr(module, "run", None)
        if not callable(run_fn):
            raise ValueError(f"{file_path} must define a callable run(task, tools, system_prompt)")
        self._run_fn = run_fn
        self._path = file_path
        self.name = f"custom:{file_path.stem}"
        self.model = None

    def run(
        self, task: str, tools: Toolbox, system_prompt: str, max_turns: int = 12
    ) -> AgentResult:
        del max_turns
        output: Any = self._run_fn(task, tools, system_prompt)
        if isinstance(output, str):
            return AgentResult(
                final=output,
                messages=[{"role": "assistant", "content": output}],
                steps=len(tools.calls),
                stop_reason="final",
            )
        if isinstance(output, dict):
            return AgentResult(
                final=str(output.get("final", "")),
                messages=list(output.get("messages", []))
                or [{"role": "assistant", "content": str(output.get("final", ""))}],
                tokens_in=int(output.get("tokens_in", 0)),
                tokens_out=int(output.get("tokens_out", 0)),
                steps=int(output.get("steps", len(tools.calls))),
                stop_reason=str(output.get("stop_reason", "final")),
                error=output.get("error"),
            )
        raise TypeError(
            f"custom adapter run() must return str or dict, got {type(output).__name__}"
        )
