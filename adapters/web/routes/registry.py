"""Local ledger routes (alias, tags, notes)."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import json_response

from ....core.errors import NeoError

from ..guards import GuardMixin, api_handler, validate_id


class RegistryRoutes(GuardMixin):
    """Read and update operator metadata for a sandbox."""

    @api_handler
    async def get_ledger(self, sid: str) -> Any:
        """Return the ledger entry for a sandbox."""
        sandbox_id = validate_id(sid, kind="sandbox")
        entry = await self.app.registry.get(sandbox_id)
        return json_response(
            {
                "sandbox_id": sandbox_id,
                "entry": entry.to_dict() if entry is not None else None,
            }
        )

    @api_handler
    async def update_ledger(self, sid: str) -> Any:
        """Update alias, tags, or note for a sandbox."""
        username = self.require_write()
        sandbox_id = validate_id(sid, kind="sandbox")
        body = await self.body()
        tags = body.get("tags")
        if tags is not None and not isinstance(tags, list):
            raise NeoError("validation_error", "tags must be a list of strings")
        entry = await self.app.registry.upsert(
            sandbox_id,
            alias=body.get("alias") if "alias" in body else None,
            tags=[str(item) for item in tags] if isinstance(tags, list) else None,
            note=body.get("note") if "note" in body else None,
            created_by=username,
        )
        return json_response({"sandbox_id": sandbox_id, "entry": entry.to_dict()})
