"""Cargo and profile routes."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import json_response

from ..guards import GuardMixin, api_handler, validate_id
from ..presenters import dump


class CargoRoutes(GuardMixin):
    """List, create, and delete persistent cargo volumes."""

    @api_handler
    async def list_cargos(self) -> Any:
        """List cargo volumes; omit ``managed`` to see external volumes only."""
        managed_raw = self.query_str("managed")
        managed: bool | None = None
        if managed_raw is not None:
            managed = managed_raw.lower() in {"1", "true", "yes"}
        items, cursor = await self.app.cargos.list(
            managed=managed,
            cursor=self.query_str("cursor"),
            limit=self.query_int("limit", self.app.settings.page_size, minimum=1, maximum=200),
        )
        return json_response(
            {"items": [dump(item) for item in items], "next_cursor": cursor}
        )

    @api_handler
    async def create_cargo(self) -> Any:
        """Create an external cargo volume."""
        username = self.require_write()
        body = await self.body()
        size_limit = body.get("size_limit_mb")
        cargo = await self.app.cargos.create(
            size_limit_mb=int(size_limit) if size_limit not in (None, "") else None,
            actor=username or "web",
        )
        return json_response(dump(cargo), status_code=201)

    @api_handler
    async def delete_cargo(self, cid: str) -> Any:
        """Delete an external cargo volume."""
        username = self.require_write()
        cargo_id = validate_id(cid, kind="cargo")
        await self.app.cargos.delete(cargo_id, actor=username or "web")
        return json_response({"deleted": cargo_id})


class ProfileRoutes(GuardMixin):
    """Read the profile catalogue."""

    @api_handler
    async def list_profiles(self) -> Any:
        """List profiles, with container topology when ``detail`` is true."""
        detail = (self.query_str("detail") or "true").lower() not in {"0", "false", "no"}
        items = await self.app.profiles.list(detail=detail)
        return json_response({"items": [dump(item) for item in items]})
