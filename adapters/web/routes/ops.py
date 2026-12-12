"""Operational routes: GC control."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import json_response

from ....core.errors import NeoError
from ..guards import GuardMixin, api_handler
from ..presenters import gc_status as gc_payload


class OpsRoutes(GuardMixin):
    """Inspect GC state and trigger GC."""

    @api_handler
    async def gc_status(self) -> Any:
        """Return garbage-collector state."""
        return json_response({"gc": gc_payload(await self.app.ops.gc_status())})

    @api_handler
    async def gc_run(self) -> Any:
        """Run one GC cycle.

        ``idle_session`` reclaims live sessions, including sandboxes the bot is
        currently using, so it still requires ``include_idle``.
        """
        username = self.require_write()
        body = await self.body()
        tasks = body.get("tasks")
        if tasks is not None and not isinstance(tasks, list):
            raise NeoError("validation_error", "tasks must be a list of task names")
        include_idle = bool(body.get("include_idle"))
        result = await self.app.ops.gc_run(
            tasks=[str(item) for item in tasks] if tasks else None,
            include_idle=include_idle,
            actor=username or "web",
        )
        return json_response(result)
