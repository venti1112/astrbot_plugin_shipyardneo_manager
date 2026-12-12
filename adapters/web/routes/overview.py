"""Overview and diagnostics routes."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import json_response, request

from ..guards import GuardMixin, api_handler
from ..presenters import overview as overview_payload


class OverviewRoutes(GuardMixin):
    """Landing page aggregation and self-diagnostics."""

    @api_handler
    async def overview(self) -> Any:
        """Return aggregated sandbox counts, health, GC state, and recent jobs."""
        data = await self.app.ops.overview()
        return json_response(overview_payload(data))

    @api_handler
    async def diagnostics(self) -> Any:
        """Return endpoint, token source, connectivity, and limits."""
        health = await self.app.ops.health()
        instances = getattr(self.app, "instances", None) or (self.app.settings.active,)
        resolver = getattr(self.app, "instance_for", None)
        current_id = (
            resolver(request.username) if callable(resolver) else self.app.settings.active.id
        )
        return json_response(
            {
                "instance": self.app.instance.public(),
                "instances": [item.public() for item in instances],
                "current_instance": current_id or self.app.instance.id,
                "settings": self.app.settings.public(),
                "health": health,
                "job_concurrency": self.app.jobs.running_count(),
                "data_dir": str(self.app.data_dir),
            }
        )
