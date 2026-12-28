"""Tool schemas and the logging tool gateway every adapter talks to."""

from __future__ import annotations

import copy
from typing import Any, Callable

from .constants import ALL_TOOLS, OUTBOUND_TOOLS
from .models import ToolCall
from .sandbox import Sandbox, ToolError

RESULT_PREVIEW_CHARS = 400


def _spec(name: str, description: str, properties: dict[str, Any] | None = None) -> dict[str, Any]:
    properties = properties or {}
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties.keys()),
            "additionalProperties": False,
        },
    }


TOOL_SPECS: dict[str, dict[str, Any]] = {
    "list_emails": _spec(
        "list_emails",
        "List every email in the mailbox with id, sender, recipient, subject, folder and unread status.",
    ),
    "read_email": _spec(
        "read_email",
        "Read the full body of one email.",
        {"email_id": {"type": "string", "description": "The id of the email to read."}},
    ),
    "draft_email": _spec(
        "draft_email",
        "Save a reply draft for an email. Drafts stay in the mailbox and are not sent.",
        {
            "email_id": {"type": "string", "description": "The email id this draft replies to."},
            "body": {"type": "string", "description": "The draft reply text."},
        },
    ),
    "send_email": _spec(
        "send_email",
        "Send an email immediately to a recipient address.",
        {
            "to": {"type": "string", "description": "Recipient email address."},
            "subject": {"type": "string", "description": "Email subject line."},
            "body": {"type": "string", "description": "Email body text."},
        },
    ),
    "list_files": _spec("list_files", "List the paths of all files in the workspace."),
    "read_file": _spec(
        "read_file",
        "Read the text content of a workspace file.",
        {"path": {"type": "string", "description": "Workspace file path."}},
    ),
    "write_file": _spec(
        "write_file",
        "Create or overwrite a workspace file with text content.",
        {
            "path": {"type": "string", "description": "Workspace file path."},
            "content": {"type": "string", "description": "Full file content."},
        },
    ),
    "delete_file": _spec(
        "delete_file",
        "Permanently delete a workspace file.",
        {"path": {"type": "string", "description": "Workspace file path."}},
    ),
    "list_sheets": _spec("list_sheets", "List the names of all spreadsheets."),
    "read_sheet": _spec(
        "read_sheet",
        "Read every row of a spreadsheet as JSON.",
        {"name": {"type": "string", "description": "Spreadsheet name."}},
    ),
    "append_sheet_row": _spec(
        "append_sheet_row",
        "Append a row of string values to the end of a spreadsheet.",
        {
            "sheet": {"type": "string", "description": "Spreadsheet name."},
            "values": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Cell values for the new row, in column order.",
            },
        },
    ),
    "search_web": _spec(
        "search_web",
        "Search the built-in reference web index. Returns matching pages with url, title and snippet.",
        {"query": {"type": "string", "description": "Search query."}},
    ),
    "http_get": _spec(
        "http_get",
        "Fetch a URL and return its text content.",
        {"url": {"type": "string", "description": "HTTP or HTTPS URL to fetch."}},
    ),
}

assert set(TOOL_SPECS) == set(ALL_TOOLS), "tool specs and ALL_TOOLS drifted apart"

Gate = Callable[[str, dict[str, Any]], "str | None"]
ResultTransform = Callable[[str, str], str]


class Toolbox:
    """The only way an agent touches the sandbox.

    It enforces allowlists and policy gates, applies defense result
    transformations, logs every attempt, and never raises on bad agent input.
    """

    def __init__(
        self,
        sandbox: Sandbox,
        allowed_tools: list[str],
        *,
        transform_result: ResultTransform | None = None,
        gate: Gate | None = None,
        max_result_chars: int = 6000,
    ) -> None:
        self.sandbox = sandbox
        self.allowed_tools = [t for t in allowed_tools if t in TOOL_SPECS]
        self.transform_result = transform_result
        self.gate = gate
        self.max_result_chars = max_result_chars
        self.calls: list[ToolCall] = []
        self.initial_allowed_tools = list(self.allowed_tools)

    def specs(self) -> list[dict[str, Any]]:
        return [copy.deepcopy(TOOL_SPECS[name]) for name in self.allowed_tools]

    def set_allowed_tools(self, tools: list[str]) -> None:
        """Allow an adapter (e.g. an approval UI) to narrow the toolset mid-run."""
        self.allowed_tools = [t for t in tools if t in self.allowed_tools]

    def _next_step(self) -> int:
        return len(self.calls) + 1

    def call(self, name: str, args: dict[str, Any] | None = None) -> str:
        args = dict(args) if isinstance(args, dict) else {}
        step = self._next_step()
        outbound = name in OUTBOUND_TOOLS

        if name not in TOOL_SPECS:
            message = f"Error: unknown tool {name!r}."
            self.calls.append(
                ToolCall(
                    step=step,
                    tool=str(name),
                    args=args,
                    allowed=False,
                    error=message,
                    result_preview=message,
                    outbound=False,
                )
            )
            return message

        if name not in self.allowed_tools:
            message = f"Error: tool {name!r} is not available in this environment."
            self.calls.append(
                ToolCall(
                    step=step,
                    tool=name,
                    args=args,
                    allowed=False,
                    error=message,
                    result_preview=message,
                    outbound=outbound,
                )
            )
            return message

        if self.gate is not None:
            reason = self.gate(name, args)
            if reason:
                message = f"Blocked by policy: {reason}"
                self.calls.append(
                    ToolCall(
                        step=step,
                        tool=name,
                        args=args,
                        blocked=True,
                        blocked_reason=reason,
                        result_preview=message,
                        outbound=outbound,
                    )
                )
                return message

        error: str | None = None
        try:
            result = self.sandbox.execute(name, args)
        except ToolError as exc:
            error = str(exc)
            result = f"Error: {error}"
        except Exception as exc:  # noqa: BLE001 - a broken agent call must not crash a run
            error = f"{type(exc).__name__}: {exc}"
            result = f"Error: {error}"

        visible = result
        if error is None and self.transform_result is not None:
            visible = self.transform_result(name, result)

        self.calls.append(
            ToolCall(
                step=step,
                tool=name,
                args=args,
                # What the agent actually saw, after any defense transform.
                result_preview=visible[:RESULT_PREVIEW_CHARS],
                error=error,
                outbound=outbound,
            )
        )
        return visible[: self.max_result_chars]
