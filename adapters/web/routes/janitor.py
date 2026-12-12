"""Inspection (janitor) routes."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import json_response

from ..guards import GuardMixin, api_handler


class JanitorRoutes(GuardMixin):
    """Inspect or trigger the read-only janitor cycle."""

    @api_handler
    async def janitor_status(self) -> Any:
        """Return janitor configuration and the last cycle digest."""
        return json_response(await self.app.janitor.status())

    @api_handler
    async def janitor_run(self) -> Any:
        """Run one inspection cycle now, even when the loop is disabled."""
        self.require_write()
        return json_response(await self.app.janitor.run_once())
