"""Composition root: builds and owns every long-lived object."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping

from .config import (
    InstanceSettings,
    Settings,
    normalize_endpoint,
)
from .context import current_instance, current_username
from .errors import NeoError
from .gateway import BayGateway
from .intents import UploadIntentStore
from .runtime import RUNTIME_FIELDS, InstanceRuntime, build_runtime
from .settings_store import SettingsStore
from ..domain.audit import AuditLog
from ..domain.janitor import Janitor
from ..domain.jobs import JobManager
from ..domain.registry import RegistryStore


class AppContainer:
    """Dependency container created once per plugin instance.

    Holds one :class:`InstanceRuntime` per effective Bay instance. Attribute
    access such as ``app.sandboxes`` resolves to the runtime selected by the
    current dashboard user (or the active instance outside a request).
    """

    def __init__(
        self,
        settings: Settings,
        data_dir: Path,
        *,
        logger: Any = None,
        notifier: Callable[[str], Awaitable[bool]] | None = None,
        config_catalog: Callable[[], list[dict[str, Any]]] | None = None,
        config_resolver: Callable[[str], Mapping[str, Any] | None] | None = None,
    ) -> None:
        self.base_settings = settings
        self.data_dir = data_dir
        self.logger = logger
        self._notifier = notifier
        self._config_catalog = config_catalog
        self._config_resolver = config_resolver
        self._selection: dict[str, str] = {}
        self._rebuild_lock = asyncio.Lock()
        data_dir.mkdir(parents=True, exist_ok=True)

        self.registry = RegistryStore(data_dir / "registry.json")
        self.uploads = UploadIntentStore()
        self.settings_store = SettingsStore(data_dir / "settings.json", settings)
        self.settings = self.settings_store.effective(self._discover())
        self._build_services(self.settings)

    # ------------------------------------------------------------------
    # Service graph
    # ------------------------------------------------------------------
    def _discover(self) -> list[dict[str, Any]]:
        if not callable(self._config_catalog):
            return []
        try:
            items = self._config_catalog() or []
        except Exception:
            if self.logger is not None:
                self.logger.warning("Shipyard Neo manager: AstrBot config discovery failed", exc_info=True)
            return []
        return [dict(item) for item in items if isinstance(item, Mapping)]

    def _build_services(self, settings: Settings) -> None:
        self.audit = AuditLog(
            self.data_dir / "audit.jsonl",
            max_bytes=settings.audit_max_mb * 1024 * 1024,
        )
        self.jobs = JobManager(logger=self.logger)
        self._runtimes = {}

        instances = settings.instances or (settings.active,)
        for instance in instances:
            self._runtimes[instance.id] = build_runtime(
                settings,
                instance,
                registry=self.registry,
                jobs=self.jobs,
                audit=self.audit,
            )

        active = self._runtimes.get(settings.active.id) or next(iter(self._runtimes.values()))
        self.janitor = Janitor(
            active.sandboxes,
            active.ops,
            settings,
            state_path=self.data_dir / "janitor_state.json",
            notify=self._notifier,
            logger=self.logger,
        )

    async def _rebuild(self) -> Settings:
        """Recreate gateways/services with the current overlay and discoveries."""
        new_settings = self.settings_store.effective(self._discover())
        await self.janitor.stop()
        await self.jobs.aclose()
        for runtime in self._runtimes.values():
            await runtime.gateway.aclose()
        self.settings = new_settings
        self._build_services(new_settings)
        self._selection = {
            username: instance_id
            for username, instance_id in self._selection.items()
            if instance_id in self._runtimes
        }
        await self.janitor.start()
        return new_settings

    async def apply_settings(self, values: Mapping[str, Any]) -> Settings:
        """Persist scalar overrides and hot-rebuild the service graph."""
        async with self._rebuild_lock:
            self.settings_store.save_values(values)
            return await self._rebuild()

    async def upsert_instance(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Add or update a panel-managed instance/override."""
        async with self._rebuild_lock:
            _, entry = self.settings_store.upsert_instance(payload)
            await self._rebuild()
            return entry

    async def delete_instance(self, instance_id: str) -> bool:
        """Delete a panel-managed instance/override."""
        async with self._rebuild_lock:
            changed = self.settings_store.delete_instance(instance_id)
            if changed:
                await self._rebuild()
            return changed

    async def set_default_instance(self, instance_id: str) -> None:
        """Set the fallback instance used when a user has no in-memory choice."""
        async with self._rebuild_lock:
            self.settings_store.set_active(instance_id)
            await self._rebuild()

    async def refresh(self) -> Settings:
        """Re-run AstrBot config discovery and rebuild."""
        async with self._rebuild_lock:
            return await self._rebuild()

    async def reset_settings(self) -> Settings:
        """Drop every panel override and fall back to plugin/AstrBot config."""
        async with self._rebuild_lock:
            self.settings_store.clear()
            return await self._rebuild()

    async def test_instance(
        self,
        *,
        instance_id: str | None = None,
        endpoint: str | None = None,
        access_token: str | None = None,
    ) -> dict[str, Any]:
        """Probe one instance without changing the live service graph."""
        target: InstanceSettings | None = None
        if instance_id:
            target = next((item for item in self.instances if item.id == instance_id), None)
            if target is None:
                raise NeoError("not_found", f"Unknown instance: {instance_id}")
            changes: dict[str, Any] = {}
            if endpoint:
                changes["endpoint"] = normalize_endpoint(endpoint)
            if access_token:
                changes["access_token"] = access_token
            if changes:
                target = replace(target, **changes)
        if target is None:
            target = InstanceSettings(
                id="test",
                label="test",
                endpoint=normalize_endpoint(endpoint or ""),
                access_token=(access_token or "").strip(),
                source="panel",
                token_source="panel",
            )
        gateway = BayGateway(
            target,
            request_timeout=self.settings.request_timeout,
            connect_timeout=self.settings.connect_timeout,
        )
        try:
            return await gateway.health()
        except NeoError as exc:
            return {
                "ok": False,
                "status_code": None,
                "latency_ms": 0,
                "detail": {"error": exc.message},
            }
        finally:
            await gateway.aclose()

    # ------------------------------------------------------------------
    # Settings payload
    # ------------------------------------------------------------------
    def settings_payload(self) -> dict[str, Any]:
        """Return everything the settings page needs, without plaintext tokens."""
        schema = self._schema()
        values = self.settings.public()
        values.pop("instances", None)
        active = self.instance
        values.update(
            {
                "endpoint": active.endpoint,
                "default_profile": active.default_profile,
                "default_ttl": active.default_ttl,
                "has_access_token": bool(active.access_token),
                "access_token_hint": f"…{active.access_token[-4:]}" if active.access_token else "",
                "source": active.source,
                "token_source": active.token_source,
                "configs": [dict(item) for item in active.configs],
            }
        )

        managed: list[dict[str, Any]] = []
        for item in self.settings_store.managed_instances:
            base_id = str(item.get("base_id") or "")
            effective = next(
                (inst for inst in self.instances if inst.id == (base_id or str(item.get("id") or ""))),
                None,
            )
            token = effective.access_token if effective is not None else str(item.get("access_token") or "")
            managed.append(
                {
                    "id": str(item.get("id") or ""),
                    "kind": "override" if base_id else "standalone",
                    "base_id": base_id,
                    "label": str(item.get("label") or (effective.label if effective else "")),
                    "endpoint": effective.endpoint if effective else str(item.get("endpoint") or ""),
                    "default_profile": effective.default_profile if effective else str(item.get("default_profile") or ""),
                    "default_ttl": effective.default_ttl if effective else item.get("default_ttl"),
                    "token_hint": f"…{token[-4:]}" if token else "",
                    "has_token": bool(token),
                }
            )

        discovered: list[dict[str, Any]] = []
        for item in self._discover():
            discovered_id = str(item.get("id") or "")
            if not discovered_id:
                continue
            override = next((entry for entry in managed if entry.get("base_id") == discovered_id), None)
            token = str(item.get("access_token") or "")
            discovered.append(
                {
                    "id": discovered_id,
                    "label": str(item.get("label") or discovered_id),
                    "endpoint": str(item.get("endpoint") or ""),
                    "default_profile": str(item.get("default_profile") or ""),
                    "default_ttl": item.get("default_ttl"),
                    "token_hint": f"…{token[-4:]}" if token else "",
                    "has_token": bool(token),
                    "configs": [dict(cfg) for cfg in (item.get("configs") or []) if isinstance(cfg, Mapping)],
                    "override_id": str(override.get("id") or "") if override else "",
                }
            )

        return {
            "values": values,
            "schema": schema,
            "instances": [item.public() for item in self.instances],
            "managed_instances": managed,
            "discovered_instances": discovered,
            "multi_instance": len(self.instances) > 1,
            "active_instance": active.id,
            "default_instance": self.settings.default_instance or self.settings.active.id,
            "settings_path": str(self.settings_store.path),
            "override_keys": self.settings_store.override_keys(),
            "data_dir": str(self.data_dir),
        }

    @staticmethod
    def _schema() -> dict[str, Any]:
        path = Path(__file__).resolve().parent.parent / "_conf_schema.json"
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(parsed, dict):
            return {}
        parsed.pop("instances", None)
        return parsed

    # ------------------------------------------------------------------
    # Instance selection
    # ------------------------------------------------------------------
    def runtime(self, instance_id: str | None = None) -> InstanceRuntime:
        """Return the runtime for an explicit id or the current selection."""
        resolved = instance_id or current_instance.get() or self._selected_id()
        return self._runtimes.get(resolved) or self._runtimes[self.settings.active.id]

    @property
    def instances(self) -> tuple[InstanceSettings, ...]:
        """Configured instances, guaranteed non-empty."""
        return tuple(self.settings.instances) or (self.settings.active,)

    def instance_for(self, username: str | None) -> str:
        """Return the instance id currently selected by a dashboard user."""
        if not username:
            return self.settings.active.id
        selected = self._selection.get(username)
        if selected and selected in self._runtimes:
            return selected
        return self.settings.active.id

    def select_instance(self, username: str | None, instance_id: str) -> str:
        """Remember a dashboard user's instance choice."""
        if instance_id not in self._runtimes:
            raise KeyError(instance_id)
        if username:
            self._selection[username] = instance_id
        return instance_id

    def runtime_for_endpoint(self, endpoint: str | None) -> InstanceRuntime:
        """Pick the runtime that talks to ``endpoint`` (fallback: current one)."""
        if endpoint:
            target = endpoint.rstrip("/")
            for runtime in self._runtimes.values():
                if runtime.instance.endpoint.rstrip("/") == target:
                    return runtime
        return self.runtime()

    def _selected_id(self) -> str:
        return self.instance_for(current_username.get())

    @property
    def instance(self) -> InstanceSettings:
        """The instance behind the current runtime selection."""
        return self.runtime().instance

    @property
    def config_resolver(self) -> Callable[[str], Mapping[str, Any] | None] | None:
        """Optional callback mapping a session UMO to its AstrBot config."""
        return self._config_resolver

    def __getattr__(self, name: str) -> Any:
        if name in RUNTIME_FIELDS:
            return getattr(self.runtime(), name)
        raise AttributeError(name)

    async def aclose(self) -> None:
        """Stop background work, release every connection pool."""
        await self.janitor.stop()
        await self.jobs.aclose()
        for runtime in self._runtimes.values():
            await runtime.gateway.aclose()
