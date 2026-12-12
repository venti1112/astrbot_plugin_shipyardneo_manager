"""Runtime settings and instance management routes."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import json_response

from ....core.errors import NeoError
from ..guards import GuardMixin, api_handler


class SettingsRoutes(GuardMixin):
    """Read and update panel-managed runtime settings and instances."""

    @api_handler
    async def get_settings(self) -> Any:
        """Return effective settings, managed instances, and discoveries."""
        return json_response(self.app.settings_payload())

    @api_handler
    async def update_settings(self) -> Any:
        """Persist scalar overrides and rebuild the service graph."""
        username = self.require_settings_write()
        body = await self.body()
        raw = body.get("values") if isinstance(body.get("values"), dict) else body
        if not isinstance(raw, dict):
            raise NeoError("validation_error", "settings must be a JSON object")
        await self.app.apply_settings(raw)
        await self.app.audit.record(
            "settings.update",
            "settings",
            actor=username or "web",
            detail={"keys": sorted(str(key) for key in raw)},
        )
        return json_response(self.app.settings_payload())

    @api_handler
    async def reset_settings(self) -> Any:
        """Drop every panel override and restore plugin/AstrBot settings."""
        username = self.require_settings_write()
        await self.app.reset_settings()
        await self.app.audit.record("settings.reset", "settings", actor=username or "web")
        return json_response(self.app.settings_payload())

    @api_handler
    async def refresh_settings(self) -> Any:
        """Re-discover AstrBot configuration profiles and rebuild."""
        username = self.require_settings_write()
        await self.app.refresh()
        await self.app.audit.record("settings.refresh", "settings", actor=username or "web")
        return json_response(self.app.settings_payload())

    @api_handler
    async def upsert_instance(self) -> Any:
        """Create or update a managed instance or a discovered-instance override."""
        username = self.require_settings_write()
        body = await self.body()
        base_id = str(body.get("base_id") or "").strip()
        if base_id:
            known = {
                str(item.get("id"))
                for item in self.app.settings_payload().get("discovered_instances", [])
            }
            if base_id not in known:
                raise NeoError("not_found", f"Unknown AstrBot configuration: {base_id}")
        else:
            endpoint = str(body.get("endpoint") or "").strip()
            if not endpoint:
                raise NeoError("validation_error", "endpoint is required")
        entry = await self.app.upsert_instance(body)
        await self.app.audit.record(
            "settings.instance.upsert",
            str(entry.get("id") or ""),
            actor=username or "web",
            detail={"base_id": base_id, "kind": "override" if base_id else "standalone"},
        )
        return json_response(self.app.settings_payload())

    @api_handler
    async def delete_instance(self) -> Any:
        """Delete one managed instance; discovered instances stay read-only."""
        username = self.require_settings_write()
        body = await self.body()
        instance_id = str(body.get("id") or "").strip()
        if not instance_id:
            raise NeoError("validation_error", "instance id is required")
        changed = await self.app.delete_instance(instance_id)
        if not changed:
            raise NeoError(
                "validation_error",
                "Only panel-managed instances or overrides can be deleted",
            )
        await self.app.audit.record(
            "settings.instance.delete",
            instance_id,
            actor=username or "web",
        )
        return json_response(self.app.settings_payload())

    @api_handler
    async def set_default_instance(self) -> Any:
        """Set the fallback instance used after a restart."""
        username = self.require_settings_write()
        body = await self.body()
        instance_id = str(body.get("id") or "").strip()
        if not instance_id:
            raise NeoError("validation_error", "instance id is required")
        if not any(item.id == instance_id for item in self.app.instances):
            raise NeoError("validation_error", f"Unknown instance: {instance_id}")
        await self.app.set_default_instance(instance_id)
        await self.app.audit.record(
            "settings.instance.default",
            instance_id,
            actor=username or "web",
        )
        return json_response(self.app.settings_payload())

    @api_handler
    async def test_instance(self) -> Any:
        """Probe one instance or a draft endpoint without rebuilding."""
        self.require_settings_write()
        body = await self.body()
        result = await self.app.test_instance(
            instance_id=str(body.get("id") or "").strip() or None,
            endpoint=str(body.get("endpoint") or "").strip() or None,
            access_token=(
                str(body.get("access_token") or "").strip() or None
                if "access_token" in body
                else None
            ),
        )
        return json_response(result)
