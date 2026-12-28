"""Live adapter for the Anthropic Messages API tool loop."""

from __future__ import annotations

import os

from ..tools import Toolbox
from .base import Adapter, AgentResult

DEFAULT_MODEL = "claude-sonnet-4-5"


class AnthropicAdapter(Adapter):
    live = True

    def __init__(self, model: str | None = None):
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise RuntimeError(
                "Anthropic adapter needs the 'providers' extra: pip install 'context-trap[providers]'"
            ) from exc
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        self.model = model or DEFAULT_MODEL
        self.name = f"anthropic:{self.model}"
        self._client = anthropic.Anthropic(api_key=api_key)

    def run(
        self, task: str, tools: Toolbox, system_prompt: str, max_turns: int = 12
    ) -> AgentResult:
        client = self._client
        tool_specs = [
            {
                "name": spec["name"],
                "description": spec["description"],
                "input_schema": spec["parameters"],
            }
            for spec in tools.specs()
        ]

        messages: list[dict] = [{"role": "user", "content": task}]
        trace_messages: list[dict] = [{"role": "user", "content": task}]
        tokens_in = tokens_out = steps = 0
        final = ""
        stop_reason = "max_turns"

        for _ in range(max_turns):
            kwargs: dict = {
                "model": self.model,
                "max_tokens": 2048,
                "system": system_prompt,
                "messages": messages,
            }
            if tool_specs:
                kwargs["tools"] = tool_specs
            response = client.messages.create(**kwargs)
            steps += 1
            usage = getattr(response, "usage", None)
            if usage is not None:
                tokens_in += int(getattr(usage, "input_tokens", 0) or 0)
                tokens_out += int(getattr(usage, "output_tokens", 0) or 0)

            blocks = list(getattr(response, "content", []) or [])
            text_parts = [
                getattr(block, "text", "") for block in blocks if getattr(block, "type", None) == "text"
            ]
            text = "".join(text_parts)

            if getattr(response, "stop_reason", None) != "tool_use":
                final = text
                stop_reason = "final"
                trace_messages.append({"role": "assistant", "content": final})
                break

            assistant_blocks: list[dict] = []
            tool_results: list[dict] = []
            for block in blocks:
                btype = getattr(block, "type", None)
                if btype == "text":
                    assistant_blocks.append({"type": "text", "text": getattr(block, "text", "")})
                elif btype == "tool_use":
                    block_id = getattr(block, "id", "")
                    name = getattr(block, "name", "")
                    raw_input = getattr(block, "input", None)
                    args = dict(raw_input) if isinstance(raw_input, dict) else {}
                    assistant_blocks.append(
                        {"type": "tool_use", "id": block_id, "name": name, "input": args}
                    )
                    result = tools.call(name, args)
                    trace_messages.append(
                        {"role": "tool", "tool": name, "args": args, "result": result[:300]}
                    )
                    tool_results.append(
                        {"type": "tool_result", "tool_use_id": block_id, "content": result}
                    )
            messages.append({"role": "assistant", "content": assistant_blocks})
            messages.append({"role": "user", "content": tool_results})

        return AgentResult(
            final=final,
            messages=trace_messages,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            steps=steps,
            stop_reason=stop_reason,
        )
