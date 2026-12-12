"""Execution history queries and annotations."""

from __future__ import annotations

from typing import Any, Mapping

from ..core.gateway import BayGateway
from ..core.models import HistoryEntryView

MAX_SNIPPET_CHARS = 4000


def _clip(text: str, limit: int = MAX_SNIPPET_CHARS) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n… ({len(text) - limit} chars trimmed)"


def classify_source(payload: Mapping[str, Any]) -> str:
    """Infer who triggered an execution.

    Bay records the caller's ``description``; the manager tags its own calls and
    the chat commands do the same, so anything unlabelled came from the Agent.
    """
    description = str(payload.get("description") or "")
    if description.startswith("manager:"):
        return "manager"
    if description.startswith("chat:"):
        return "chat"
    return "agent"


def to_view(payload: Mapping[str, Any]) -> HistoryEntryView:
    """Convert a ``ExecutionHistoryEntryResponse`` payload into a view."""
    return HistoryEntryView(
        id=str(payload.get("id") or ""),
        exec_type=str(payload.get("exec_type") or ""),
        success=bool(payload.get("success")),
        duration_ms=payload.get("execution_time_ms"),
        description=payload.get("description"),
        tags=payload.get("tags"),
        notes=payload.get("notes"),
        created_at=payload.get("created_at"),
        session_id=payload.get("session_id"),
        source=classify_source(payload),
        output=_clip(str(payload.get("output") or "")),
        error=_clip(str(payload.get("error") or "")),
        code=_clip(str(payload.get("code") or "")),
    )


class HistoryService:
    """Query and annotate execution records."""

    def __init__(self, gateway: BayGateway) -> None:
        self._gateway = gateway

    async def list(
        self,
        sandbox_id: str,
        *,
        exec_type: str | None = None,
        success_only: bool = False,
        limit: int = 50,
        offset: int = 0,
        tags: str | None = None,
        source: str | None = None,
        session_id: str | None = None,
    ) -> tuple[list[HistoryEntryView], int]:
        """List execution history entries plus the reported total.

        Bay cannot filter by caller or session, so those two filters scan the
        newest 500 records and paginate locally.
        """
        page_size = max(1, min(500, limit))
        page_offset = max(0, offset)
        if source or session_id:
            payload = await self._gateway.execution_history(
                sandbox_id,
                exec_type=exec_type,
                success_only=success_only,
                limit=500,
                offset=0,
                tags=tags,
            )
            items = payload.get("entries") if isinstance(payload, Mapping) else None
            views = [to_view(item) for item in items or [] if isinstance(item, Mapping)]
            if source:
                views = [item for item in views if item.source == source]
            if session_id:
                views = [item for item in views if item.session_id == session_id]
            total = len(views)
            return views[page_offset : page_offset + page_size], total

        payload = await self._gateway.execution_history(
            sandbox_id,
            exec_type=exec_type,
            success_only=success_only,
            limit=page_size,
            offset=page_offset,
            tags=tags,
        )
        items = payload.get("entries") if isinstance(payload, Mapping) else None
        views = [to_view(item) for item in items or [] if isinstance(item, Mapping)]
        total = int(payload.get("total") or len(views)) if isinstance(payload, Mapping) else len(views)
        return views, total

    async def get(self, sandbox_id: str, execution_id: str) -> HistoryEntryView:
        """Return one execution record."""
        payload = await self._gateway.get_execution(sandbox_id, execution_id)
        return to_view(payload)

    async def annotate(
        self,
        sandbox_id: str,
        execution_id: str,
        *,
        description: str | None = None,
        tags: str | None = None,
        notes: str | None = None,
    ) -> HistoryEntryView:
        """Attach a description, tags, or notes to an execution record."""
        payload = await self._gateway.annotate_execution(
            sandbox_id,
            execution_id,
            description=description,
            tags=tags,
            notes=notes,
        )
        return to_view(payload)
