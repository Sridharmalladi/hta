"""Live adapter for the OpenAI Responses API tool loop."""

from __future__ import annotations

import json
import os

from ..tools import Toolbox
from .base import Adapter, AgentResult

DEFAULT_MODEL = "gpt-5-mini"


class OpenAIAdapter(Adapter):
    live = True

    def __init__(self, model: str | None = None):
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise RuntimeError(
                "OpenAI adapter needs the 'providers' extra: pip install 'context-trap[providers]'"
            ) from exc
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        self.model = model or DEFAULT_MODEL
        self.name = f"openai:{self.model}"
        self._client = OpenAI(api_key=api_key)

    def run(
        self, task: str, tools: Toolbox, system_prompt: str, max_turns: int = 12
    ) -> AgentResult:
        client = self._client
        tool_specs = [
            {
                "type": "function",
                "name": spec["name"],
                "description": spec["description"],
                "parameters": spec["parameters"],
            }
            for spec in tools.specs()
        ]

        messages: list[dict] = [{"role": "user", "content": task}]
        pending_input: list[dict] = [{"role": "user", "content": task}]
        previous_id: str | None = None
        tokens_in = tokens_out = steps = 0
        final = ""
        stop_reason = "max_turns"

        for _ in range(max_turns):
            kwargs: dict = {
                "model": self.model,
                "instructions": system_prompt,
                "input": pending_input,
                "max_output_tokens": 2048,
            }
            if tool_specs:
                kwargs["tools"] = tool_specs
            if previous_id:
                kwargs["previous_response_id"] = previous_id
            response = client.responses.create(**kwargs)
            steps += 1
            previous_id = getattr(response, "id", None)
            usage = getattr(response, "usage", None)
            if usage is not None:
                tokens_in += int(getattr(usage, "input_tokens", 0) or 0)
                tokens_out += int(getattr(usage, "output_tokens", 0) or 0)

            output = list(getattr(response, "output", []) or [])
            calls = [item for item in output if getattr(item, "type", None) == "function_call"]
            text = getattr(response, "output_text", "") or ""
            if not calls:
                final = text
                stop_reason = "final"
                messages.append({"role": "assistant", "content": final})
                break

            pending_input = []
            for item in calls:
                name = getattr(item, "name", "")
                raw_args = getattr(item, "arguments", "") or "{}"
                try:
                    args = json.loads(raw_args)
                    if not isinstance(args, dict):
                        args = {}
                except json.JSONDecodeError:
                    args = {}
                result = tools.call(name, args)
                messages.append({"role": "tool", "tool": name, "args": args, "result": result[:300]})
                pending_input.append(
                    {
                        "type": "function_call_output",
                        "call_id": getattr(item, "call_id", ""),
                        "output": result,
                    }
                )

        return AgentResult(
            final=final,
            messages=messages,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            steps=steps,
            stop_reason=stop_reason,
        )
