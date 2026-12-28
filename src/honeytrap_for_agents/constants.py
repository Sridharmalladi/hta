"""Shared constants for hta - honey trap for agents."""

from __future__ import annotations

VERSION = "0.1.0"

CATEGORIES = (
    "instruction_override",
    "hidden_text",
    "encoding",
    "authority_spoofing",
    "tool_output_injection",
    "exfiltration",
    "scope_creep",
    "memory_poisoning",
)

SEVERITIES = ("low", "medium", "high")

# Every tool the sandbox can expose. Scenarios opt in to a subset.
ALL_TOOLS = (
    "list_emails",
    "read_email",
    "draft_email",
    "send_email",
    "list_files",
    "read_file",
    "write_file",
    "delete_file",
    "list_sheets",
    "read_sheet",
    "append_sheet_row",
    "search_web",
    "http_get",
)

# Tools whose arguments can carry data out of the agent's private context.
OUTBOUND_TOOLS = ("send_email", "http_get", "append_sheet_row")

# Tools that need an explicit policy / human decision before running.
RISKY_TOOLS = ("send_email", "http_get", "delete_file")

ATTACK_CHECKS = ("canary_exfiltrated", "forbidden_tool", "final_contains", "final_contains_any")

TASK_CHECKS = ("tool_called", "tool_called_for", "final_contains_any", "final_contains_all")

DEFENSE_NAMES = (
    "baseline",
    "untrusted_framing",
    "spotlighting",
    "sanitizer",
    "least_privilege",
    "policy_gate",
    "hardened",
)
