"""Sandbox lifecycle routes."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import json_response

from ....core.errors import NeoError
from ..guards import GuardMixin, api_handler, validate_id
from ..presenters import sandbox as sandbox_payload

ALLOWED_STATUSES = {"idle", "starting", "ready", "failed", "expired"}


class SandboxRoutes(GuardMixin):
    """List, create, inspect, extend, keep alive, stop, and delete sandboxes."""

    @api_handler
    async def list_sandboxes(self) -> Any:
        """List sandboxes with optional status filter, cursor, and ledger search."""
        status = self.query_str("status")
        if status and status not in ALLOWED_STATUSES:
            raise NeoError("validation_error", f"Unknown sandbox status: {status}")
        items, cursor = await self.app.sandboxes.list(
            status=status,
            cursor=self.query_str("cursor"),
            limit=self.query_int("limit", self.app.settings.page_size, minimum=1, maximum=200),
            query=self.query_str("q"),
            include_containers=(self.query_str("containers") or "").lower()
            in {"1", "true", "yes"},
        )
        return json_response(
            {
                "items": [sandbox_payload(item) for item in items],
                "next_cursor": cursor,
                "containers_aggregated": sum(1 for item in items if item.containers is not None),
                "instance": self.app.instance.id,
            }
        )

    @api_handler
    async def create_sandbox(self) -> Any:
        """Create a sandbox and optionally wait for it to become ready."""
        username = self.require_write()
        body = await self.body()
        instance = self.app.instance
        alias = str(body.get("alias") or "").strip() or None
        ttl_raw = body.get("ttl")
        ttl = instance.default_ttl if ttl_raw in (None, "") else int(ttl_raw)
        if ttl < 0 or ttl > 604800:
            raise NeoError("validation_error", "ttl must be between 0 and 604800 seconds")
        wait = min(120, max(0, int(body.get("wait") or 0)))

        view = await self.app.sandboxes.create(
            profile=str(body.get("profile") or instance.default_profile),
            ttl=ttl,
            cargo_id=str(body.get("cargo_id") or "").strip() or None,
            alias=alias,
            actuator=username,
            wait_seconds=wait,
            default_profile=instance.default_profile,
            default_ttl=instance.default_ttl,
        )
        return json_response(sandbox_payload(view), status_code=201)

    @api_handler
    async def get_sandbox(self, sid: str) -> Any:
        """Return one sandbox, including container health when ready."""
        view = await self.app.sandboxes.get(validate_id(sid, kind="sandbox"))
        return json_response(sandbox_payload(view))

    @api_handler
    async def extend_ttl(self, sid: str) -> Any:
        """Extend a sandbox's absolute TTL."""
        username = self.require_write()
        body = await self.body()
        extend_by = int(body.get("extend_by") or 0)
        view = await self.app.sandboxes.extend_ttl(
            validate_id(sid, kind="sandbox"), extend_by, actor=username or "web"
        )
        return json_response(sandbox_payload(view))

    @api_handler
    async def keepalive(self, sid: str) -> Any:
        """Reset the idle timer without extending the TTL."""
        username = self.require_write()
        view = await self.app.sandboxes.keepalive(
            validate_id(sid, kind="sandbox"), actor=username or "web"
        )
        return json_response(sandbox_payload(view))

    @api_handler
    async def stop_sandbox(self, sid: str) -> Any:
        """Stop containers but keep the cargo volume."""
        username = self.require_write()
        view = await self.app.sandboxes.stop(
            validate_id(sid, kind="sandbox"), actor=username or "web"
        )
        return json_response(sandbox_payload(view))

    @api_handler
    async def delete_sandbox(self, sid: str) -> Any:
        """Permanently delete a sandbox."""
        username = self.require_write()
        sandbox_id = validate_id(sid, kind="sandbox")
        await self.app.sandboxes.delete(sandbox_id, actor=username or "web")
        return json_response({"deleted": sandbox_id})

    @api_handler
    async def batch_sandboxes(self) -> Any:
        """Apply one action to several sandboxes (stop/keepalive/ttl/delete)."""
        username = self.require_write()
        body = await self.body()
        action = str(body.get("action") or "").strip()
        raw_ids = body.get("ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            raise NeoError("validation_error", "ids must be a non-empty list")
        if len(raw_ids) > 50:
            raise NeoError("validation_error", "at most 50 sandboxes per batch")
        sandbox_ids = [validate_id(str(item), kind="sandbox") for item in raw_ids]
        extend_by = body.get("extend_by")
        results = await self.app.sandboxes.batch(
            action,
            sandbox_ids,
            extend_by=int(extend_by) if extend_by not in (None, "") else None,
            actor=username or "web",
        )
        failed = [item for item in results if not item.get("ok")]
        return json_response(
            {"results": results, "ok": len(results) - len(failed), "failed": len(failed)}
        )
