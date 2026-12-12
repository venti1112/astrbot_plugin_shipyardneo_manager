"""Audit trail routes."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import file_response, json_response

from ..guards import GuardMixin, api_handler


class AuditRoutes(GuardMixin):
    """Read the append-only audit log."""

    @api_handler
    async def list_audit(self) -> Any:
        """Return the newest audit events plus the set of known actions."""
        events = await self.app.audit.tail(
            limit=self.query_int("limit", 50, minimum=1, maximum=200),
            action=self.query_str("action"),
            actor=self.query_str("actor"),
            text=self.query_str("q"),
        )
        return json_response(
            {
                "events": events,
                "actions": await self.app.audit.actions(),
            }
        )

    @api_handler
    async def export_audit(self) -> Any:
        """Download the raw JSONL file."""
        path = self.app.audit.path
        if not path.is_file():
            return json_response({"events": [], "message": "audit log is empty"})
        return file_response(
            path,
            filename="shipyard-neo-audit.jsonl",
            content_type="application/x-ndjson",
        )
