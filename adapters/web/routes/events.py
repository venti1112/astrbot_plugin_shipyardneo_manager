"""Server-sent event route."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import stream_response

from ....core.context import current_instance

from ..guards import GuardMixin, api_handler
from ..sse import event_stream


class EventRoutes(GuardMixin):
    """Push job transitions and new audit lines to the console."""

    @api_handler
    async def events(self) -> Any:
        """Open an SSE stream, optionally scoped to one sandbox."""
        sandbox_id = self.query_str("sandbox_id")
        return stream_response(
            event_stream(
                self.app.jobs,
                self.app.audit,
                sandbox_id=sandbox_id,
                instance_id=current_instance.get(),
            ),
            content_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )
