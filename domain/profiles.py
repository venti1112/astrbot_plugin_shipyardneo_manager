"""Profile (runtime template) use cases."""

from __future__ import annotations

from typing import Any, Mapping

from ..core.gateway import BayGateway
from ..core.models import ProfileView


def to_view(payload: Mapping[str, Any]) -> ProfileView:
    """Convert a ``ProfileResponse`` payload into a view."""
    capabilities = payload.get("capabilities")
    resources = payload.get("resources")
    containers = payload.get("containers")
    return ProfileView(
        id=str(payload.get("id") or ""),
        image=str(payload.get("image") or ""),
        capabilities=[str(cap) for cap in capabilities] if isinstance(capabilities, list) else [],
        resources=dict(resources) if isinstance(resources, Mapping) else {},
        idle_timeout=payload.get("idle_timeout"),
        description=payload.get("description"),
        containers=[dict(item) for item in containers if isinstance(item, Mapping)]
        if isinstance(containers, list)
        else None,
    )


class ProfileService:
    """Read-only profile catalogue."""

    def __init__(self, gateway: BayGateway) -> None:
        self._gateway = gateway

    async def list(self, *, detail: bool = True) -> list[ProfileView]:
        """List profiles with container topology when ``detail`` is true."""
        payload = await self._gateway.list_profiles(detail=detail)
        items = payload.get("items") if isinstance(payload, Mapping) else None
        return [to_view(item) for item in items or [] if isinstance(item, Mapping)]

    async def browser_profiles(self) -> list[str]:
        """Return profile IDs that expose the ``browser`` capability."""
        profiles = await self.list(detail=True)
        return [item.id for item in profiles if "browser" in item.capabilities]
