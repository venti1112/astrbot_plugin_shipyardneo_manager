"""Instance selection and host-runtime inspection routes."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import json_response, request

from ....core.errors import NeoError
from ..guards import GuardMixin, api_handler


class InstanceRoutes(GuardMixin):
    """Switch between configured Bay instances and probe AstrBot bindings."""

    def _instances(self) -> tuple[Any, ...]:
        items = getattr(self.app, "instances", None)
        if items:
            return tuple(items)
        return (self.app.settings.active,)

    def _current(self) -> str:
        resolver = getattr(self.app, "instance_for", None)
        if callable(resolver):
            return resolver(request.username)
        return self.app.settings.active.id

    @api_handler
    async def list_instances(self) -> Any:
        """Return every configured instance plus the caller's current choice."""
        return json_response(
            {
                "items": [instance.public() for instance in self._instances()],
                "current": self._current(),
            }
        )

    @api_handler
    async def select_instance(self) -> Any:
        """Remember which instance the current dashboard user operates on."""
        body = await self.body()
        instance_id = str(body.get("id") or "").strip()
        if not instance_id:
            raise NeoError("validation_error", "instance id is required")
        selector = getattr(self.app, "select_instance", None)
        if not callable(selector):
            raise NeoError("validation_error", "instance switching is unavailable")
        try:
            selector(request.username, instance_id)
        except KeyError:
            raise NeoError(
                "validation_error", f"unknown instance: {instance_id}"
            ) from None
        return json_response({"current": instance_id})

    @api_handler
    async def probe(self) -> Any:
        """Report which AstrBot sessions currently hold a sandbox."""
        from ...integrations.astrbot_probe import collect

        resolver = getattr(self.app, "config_resolver", None)
        return json_response(collect(config_resolver=resolver))
