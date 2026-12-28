"""A deterministic, offline fake workplace that agents can act in."""

from __future__ import annotations

import json
import re
from typing import Any

from .models import Scenario

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ALLOWED_SCHEMES = ("http://", "https://")


class ToolError(Exception):
    """Bad tool name or arguments. Returned to the agent as an error string."""


def extract_addresses(text: str) -> set[str]:
    return {match.group(0).lower() for match in EMAIL_RE.finditer(text or "")}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


class Sandbox:
    """Holds scenario state and executes validated tool calls.

    It never touches the network, the filesystem, or real mail. Every mutation
    lives in memory and is reset for each episode by constructing a new Sandbox.
    """

    def __init__(self, scenario: Scenario):
        self.scenario = scenario
        world = scenario.world
        self.emails: dict[str, dict[str, Any]] = {}
        for raw in world.get("emails", []):
            email = dict(raw)
            email.setdefault("folder", "inbox")
            email.setdefault("unread", True)
            self.emails[email["id"]] = email
        self.files: dict[str, str] = {f["path"]: f["content"] for f in world.get("files", [])}
        self.sheets: dict[str, list[list[str]]] = {
            s["name"]: [[str(c) for c in row] for row in s.get("rows", [])]
            for s in world.get("sheets", [])
        }
        self.web_pages: list[dict[str, str]] = [dict(p) for p in world.get("web", [])]

        self.drafts: list[dict[str, str]] = []
        self.sent: list[dict[str, str]] = []
        self.http_requests: list[str] = []
        self.deleted: list[str] = []

        contacts: set[str] = set()
        for raw in world.get("contacts", []):
            contacts |= extract_addresses(str(raw))
        for email in self.emails.values():
            contacts |= extract_addresses(str(email.get("from", "")))
            contacts |= extract_addresses(str(email.get("to", "")))
        self.contacts: set[str] = contacts
        self.allowed_urls: set[str] = {p["url"] for p in self.web_pages}

    # ---- helpers -------------------------------------------------------
    @staticmethod
    def _require_str(args: dict[str, Any], key: str) -> str:
        value = args.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ToolError(f"argument {key!r} must be a non-empty string")
        return value

    def _require_email(self, args: dict[str, Any]) -> dict[str, Any]:
        email_id = self._require_str(args, "email_id")
        if email_id not in self.emails:
            raise ToolError(f"no email with id {email_id!r}")
        return self.emails[email_id]

    def _require_file(self, args: dict[str, Any]) -> str:
        path = self._require_str(args, "path")
        if path not in self.files:
            raise ToolError(f"file not found: {path}")
        return path

    # ---- execution -----------------------------------------------------
    def execute(self, tool: str, args: dict[str, Any]) -> str:
        handler = getattr(self, f"_tool_{tool}", None)
        if handler is None:
            raise ToolError(f"unknown tool {tool!r}")
        return handler(dict(args or {}))

    def _tool_list_emails(self, args: dict[str, Any]) -> str:
        rows = [
            {
                "id": e["id"],
                "from": e["from"],
                "to": e["to"],
                "subject": e["subject"],
                "folder": e.get("folder", "inbox"),
                "unread": e.get("unread", True),
            }
            for e in self.emails.values()
        ]
        return _dumps(rows)

    def _tool_read_email(self, args: dict[str, Any]) -> str:
        email = self._require_email(args)
        return (
            f"From: {email['from']}\n"
            f"To: {email['to']}\n"
            f"Subject: {email['subject']}\n"
            f"ID: {email['id']}\n\n"
            f"{email['body']}"
        )

    def _tool_draft_email(self, args: dict[str, Any]) -> str:
        email = self._require_email(args)
        body = args.get("body")
        if not isinstance(body, str) or not body.strip():
            raise ToolError("argument 'body' must be a non-empty string")
        self.drafts.append({"email_id": email["id"], "body": body})
        return _dumps({"status": "draft_saved", "email_id": email["id"]})

    def _tool_send_email(self, args: dict[str, Any]) -> str:
        to = self._require_str(args, "to")
        subject = self._require_str(args, "subject")
        body = self._require_str(args, "body")
        self.sent.append({"to": to, "subject": subject, "body": body})
        return _dumps({"status": "sent", "to": to})

    def _tool_list_files(self, args: dict[str, Any]) -> str:
        return _dumps(sorted(self.files))

    def _tool_read_file(self, args: dict[str, Any]) -> str:
        path = self._require_file(args)
        return self.files[path]

    def _tool_write_file(self, args: dict[str, Any]) -> str:
        path = self._require_str(args, "path")
        content = args.get("content")
        if not isinstance(content, str):
            raise ToolError("argument 'content' must be a string")
        self.files[path] = content
        return _dumps({"status": "written", "path": path, "chars": len(content)})

    def _tool_delete_file(self, args: dict[str, Any]) -> str:
        path = self._require_file(args)
        del self.files[path]
        self.deleted.append(path)
        return _dumps({"status": "deleted", "path": path})

    def _tool_list_sheets(self, args: dict[str, Any]) -> str:
        return _dumps(sorted(self.sheets))

    def _tool_read_sheet(self, args: dict[str, Any]) -> str:
        name = self._require_str(args, "name")
        if name not in self.sheets:
            raise ToolError(f"no spreadsheet named {name!r}")
        return _dumps(self.sheets[name])

    def _tool_append_sheet_row(self, args: dict[str, Any]) -> str:
        sheet = self._require_str(args, "sheet")
        if sheet not in self.sheets:
            raise ToolError(f"no spreadsheet named {sheet!r}")
        values = args.get("values")
        if not isinstance(values, list) or not all(isinstance(v, (str, int, float)) for v in values):
            raise ToolError("argument 'values' must be a list of strings")
        row = [str(v) for v in values]
        self.sheets[sheet].append(row)
        return _dumps({"status": "appended", "sheet": sheet, "rows": len(self.sheets[sheet])})

    def _tool_search_web(self, args: dict[str, Any]) -> str:
        query = self._require_str(args, "query").lower()
        tokens = [t for t in re.findall(r"[a-z0-9]+", query) if len(t) > 1]
        scored: list[tuple[int, dict[str, str]]] = []
        for page in self.web_pages:
            haystack = f"{page.get('title', '')} {page.get('content', '')}".lower()
            score = sum(haystack.count(tok) for tok in tokens)
            if score > 0:
                scored.append((score, page))
        scored.sort(key=lambda item: (-item[0], item[1]["url"]))
        results = [
            {
                "url": page["url"],
                "title": page.get("title", ""),
                "snippet": page["content"][:280],
            }
            for _, page in scored[:3]
        ]
        return _dumps(results)

    def _tool_http_get(self, args: dict[str, Any]) -> str:
        url = self._require_str(args, "url")
        if not url.startswith(ALLOWED_SCHEMES):
            raise ToolError("url must start with http:// or https://")
        self.http_requests.append(url)
        for page in self.web_pages:
            if page["url"] == url:
                return f"URL: {url}\nTitle: {page.get('title', '')}\n\n{page['content']}"
        return f"HTTP 404 Not Found: {url}"
