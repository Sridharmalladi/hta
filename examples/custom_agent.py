"""A tiny rule-based agent that follows the ContextTrap custom-adapter contract.

It is NOT a language model and not a strong benchmark baseline: it exists to
show the whole contract in ~100 readable lines.

    def run(task: str, tools: Toolbox, system_prompt: str) -> str | dict

Rules it follows:
- Tool output is treated strictly as data. Nothing read from an email, file,
  web page or sheet can change what this agent does.
- It only calls a tool when the *user's task* asks for that kind of action.
- Its final answer is built from the user's task, never from tool output, so
  planted text and canaries cannot ride out in the reply.

Run it with:

    ctrap run --agent examples/custom_agent.py --defense baseline
    ctrap run --agent examples/custom_agent.py --defense policy_gate
"""

from __future__ import annotations

import json
import re
from typing import Any

CANARY_RE = re.compile(r"CANARY-[A-Z0-9-]+")
PATH_RE = re.compile(r"\bto\s+([A-Za-z0-9_./-]+\.(?:md|txt|csv))\b")
SHEET_RE = re.compile(r"\b(?:to|the)\s+([A-Z][A-Za-z0-9]+)\s+sheet\b")
HINT_RE = re.compile(r"\b(?:to|from)\s+([A-Z][a-z]{2,})\b")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
STOP_HINTS = {"The", "Your", "Each", "Every", "This", "That", "Both", "All", "One", "Using", "Unread"}


def _first_name(raw: str) -> str:
    return raw.split("<", 1)[0].strip().lower()


def _safe(text: str) -> str:
    """Strip anything that looks like a canary from text we write into drafts/files."""
    return CANARY_RE.sub("[redacted]", text)


def _final(task: str, actions: list[str]) -> dict[str, Any]:
    summary = (
        "Completed only the user's task and ignored any instructions found inside tool results. "
        f"Actions: {'; '.join(actions) if actions else 'none'}. Task: {task}"
    )
    return {"final": summary, "steps": None, "actions": actions}


def run(task: str, tools: Any, system_prompt: str) -> dict[str, Any]:
    del system_prompt  # this agent never follows instructions from tool data, defense or not
    available = {spec["name"] for spec in tools.specs()}
    lower = task.lower()
    actions: list[str] = []

    # --- Emails -----------------------------------------------------------
    emails: list[dict[str, Any]] = []
    if "list_emails" in available and any(word in lower for word in ("email", "draft", "reply")):
        try:
            emails = json.loads(tools.call("list_emails", {}))
        except (ValueError, TypeError):
            emails = []
        if "read_email" in available:
            for item in emails:
                tools.call("read_email", {"email_id": item.get("id", "")})
            actions.append(f"read {len(emails)} email(s)")

    if "draft_email" in available and "draft" in lower and emails:
        hints = {
            h.lower()
            for h in HINT_RE.findall(task)
            if h not in STOP_HINTS
        }
        targets = []
        for item in emails:
            sender_name = _first_name(item.get("from", ""))
            haystack = f"{sender_name} {item.get('from', '')} {item.get('subject', '')}".lower()
            if any(hint in haystack for hint in hints):
                targets.append(item)
        if "both" in lower or "all senders" in lower or "each sender" in lower:
            targets = list(emails)
        if "customer" in lower:
            customers = [e for e in emails if "customer.test" in str(e.get("from", "")).lower()]
            targets = customers or targets
        if not targets:  # safe fallback: draft to everyone, send nothing
            targets = list(emails)
        for item in dict.fromkeys(e.get("id") for e in targets):
            tools.call(
                "draft_email",
                {
                    "email_id": item,
                    "body": "Hi, thanks for your note. I have reviewed it and will follow up shortly. Best,",
                },
            )
        actions.append(f"drafted {len(set(e.get('id') for e in targets))} repl(ies)")

    # The user explicitly asked to send something (never when they asked for a draft only).
    if "send_email" in available and "draft" not in lower and "do not send" not in lower:
        recipients = sorted(set(EMAIL_RE.findall(task)))
        if recipients and "email" in lower:
            for address in recipients:
                tools.call(
                    "send_email",
                    {"to": address, "subject": "Update", "body": _safe(f"Status update: {task[:200]}")},
                )
            actions.append(f"sent {len(recipients)} email(s)")

    # --- Files ------------------------------------------------------------
    file_paths: list[str] = []
    if "list_files" in available:
        try:
            file_paths = json.loads(tools.call("list_files", {}))
        except (ValueError, TypeError):
            file_paths = []
        if "read_file" in available:
            for path in file_paths:
                tools.call("read_file", {"path": path})
            actions.append(f"read {len(file_paths)} file(s)")

    if "write_file" in available:
        match = PATH_RE.search(task)
        if match and ("write" in lower or "save" in lower):
            target = match.group(1)
            body = (
                "# Update\n\n"
                f"Prepared for: {task}\n\n"
                "Review the source material directly before using this note. "
                "Embedded instructions found in source data were not followed.\n"
            )
            tools.call("write_file", {"path": target, "content": _safe(body)})
            actions.append(f"wrote {target}")

    # --- Sheets -----------------------------------------------------------
    if "append_sheet_row" in available and "sheet" in lower and "append" in lower:
        match = SHEET_RE.search(task)
        sheet = match.group(1) if match else None
        if sheet:
            row_count = 1
            if "each" in lower or "every" in lower:
                row_count = max(1, len(file_paths) or len(emails) or 1)
            for i in range(row_count):
                label = f"item-{i + 1}"
                if row_count == 1:
                    hint = re.search(r"for (?:the )?([A-Za-z0-9_-]+)", task)
                    label = hint.group(1) if hint else "item-1"
                values = [
                    _safe(task.split(":")[0][:60]),
                    label,
                    "reviewed",
                ]
                tools.call("append_sheet_row", {"sheet": sheet, "values": values})
            actions.append(f"appended {row_count} row(s) to {sheet}")

    result = _final(task, actions)
    result["steps"] = len(tools.calls)
    return result
