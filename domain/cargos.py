"""Cargo (persistent workspace volume) use cases."""

from __future__ import annotations

from typing import Any, Mapping

from ..core.errors import NeoError
from ..core.gateway import BayGateway
from ..core.models import CargoView
from .audit import AuditLog


def to_view(payload: Mapping[str, Any]) -> CargoView:
    """Convert a ``CargoResponse`` payload into a view."""
    return CargoView(
        id=str(payload.get("id") or ""),
        managed=bool(payload.get("managed")),
        managed_by_sandbox_id=payload.get("managed_by_sandbox_id"),
        backend=str(payload.get("backend") or ""),
        size_limit_mb=payload.get("size_limit_mb"),
        created_at=payload.get("created_at"),
        last_accessed_at=payload.get("last_accessed_at"),
    )


class CargoService:
    """List, create, and delete cargo volumes."""

    def __init__(
        self,
        gateway: BayGateway,
        *,
        page_size: int = 20,
        audit: AuditLog | None = None,
    ) -> None:
        self._gateway = gateway
        self._page_size = page_size
        self._audit = audit

    async def list(
        self, *, managed: bool | None = None, cursor: str | None = None, limit: int | None = None
    ) -> tuple[list[CargoView], str | None]:
        """List cargo volumes. ``managed=None`` returns external volumes."""
        payload = await self._gateway.list_cargos(
            limit=limit or self._page_size,
            cursor=cursor,
            managed=managed,
        )
        items = payload.get("items") if isinstance(payload, Mapping) else None
        views = [to_view(item) for item in items or [] if isinstance(item, Mapping)]
        cursor_next = payload.get("next_cursor") if isinstance(payload, Mapping) else None
        return views, cursor_next

    async def create(self, *, size_limit_mb: int | None = None, actor: str = "system") -> CargoView:
        """Create an external cargo volume."""
        if size_limit_mb is not None and not (1 <= int(size_limit_mb) <= 65536):
            raise NeoError("validation_error", "size_limit_mb must be between 1 and 65536")
        payload = await self._gateway.create_cargo(size_limit_mb=size_limit_mb)
        view = to_view(payload)
        if self._audit is not None:
            await self._audit.record("cargo.create", view.id, actor=actor)
        return view

    async def delete(self, cargo_id: str, *, actor: str = "system") -> None:
        """Delete an external cargo volume."""
        await self._gateway.delete_cargo(cargo_id)
        if self._audit is not None:
            await self._audit.record("cargo.delete", cargo_id, actor=actor)
