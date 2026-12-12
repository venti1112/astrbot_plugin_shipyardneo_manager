"""Sandbox lifecycle operations."""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Mapping, TypeVar

from ..core.errors import NeoError
from ..core.gateway import BayGateway
from ..core.models import ContainerView, SandboxView
from .audit import AuditLog
from .registry import RegistryStore

BATCH_CONCURRENCY = 4
MAX_CONTAINER_AGGREGATE = 50
T = TypeVar("T")


def _containers(payload: Mapping[str, Any]) -> list[ContainerView] | None:
    raw = payload.get("containers")
    if not isinstance(raw, list):
        return None
    result: list[ContainerView] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        capabilities = item.get("capabilities")
        result.append(
            ContainerView(
                name=str(item.get("name") or ""),
                runtime_type=str(item.get("runtime_type") or ""),
                status=str(item.get("status") or ""),
                capabilities=[str(cap) for cap in capabilities] if isinstance(capabilities, list) else [],
                version=item.get("version"),
                healthy=item.get("healthy"),
            )
        )
    return result


def to_view(payload: Mapping[str, Any]) -> SandboxView:
    """Convert a ``SandboxResponse`` payload into a view."""
    capabilities = payload.get("capabilities")
    return SandboxView(
        id=str(payload.get("id") or ""),
        status=str(payload.get("status") or "unknown"),
        profile=str(payload.get("profile") or ""),
        cargo_id=payload.get("cargo_id"),
        capabilities=[str(cap) for cap in capabilities] if isinstance(capabilities, list) else [],
        created_at=payload.get("created_at"),
        expires_at=payload.get("expires_at"),
        idle_expires_at=payload.get("idle_expires_at"),
        containers=_containers(payload),
    )


class SandboxService:
    """Create, inspect, and dispose sandboxes, with per-sandbox serialization."""

    def __init__(
        self,
        gateway: BayGateway,
        registry: RegistryStore,
        *,
        page_size: int = 20,
        audit: AuditLog | None = None,
    ) -> None:
        self._gateway = gateway
        self._registry = registry
        self._page_size = page_size
        self._audit = audit
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock(self, sandbox_id: str) -> asyncio.Lock:
        lock = self._locks.get(sandbox_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[sandbox_id] = lock
        return lock

    async def _audited(
        self,
        action: str,
        target: str,
        actor: str,
        runner: Callable[[], Awaitable[T]],
    ) -> T:
        """Run a mutation, recording both success and failure when auditing."""
        if self._audit is None:
            return await runner()
        try:
            result = await runner()
        except NeoError as exc:
            await self._audit.record(action, target, actor=actor, result="error", code=exc.code)
            raise
        await self._audit.record(action, target, actor=actor)
        return result

    async def _enrich(self, view: SandboxView) -> SandboxView:
        entry = await self._registry.get(view.id)
        if entry is not None:
            view.alias = entry.alias
            view.tags = list(entry.tags)
            view.note = entry.note
            view.source = entry.source
        return view

    async def list(
        self,
        *,
        status: str | None = None,
        cursor: str | None = None,
        limit: int | None = None,
        query: str | None = None,
        include_containers: bool = False,
    ) -> tuple[list[SandboxView], str | None]:
        """List sandboxes, optionally filtered by status and ledger text."""
        page = limit or self._page_size
        if query:
            hits = await self._registry.search(query)
            if not hits:
                return [], None
            views = await self._fetch_many(sorted(hits))
            if status:
                views = [item for item in views if item.status == status]
            if include_containers:
                await self._aggregate_containers(views)
            return views[:page], None

        payload = await self._gateway.list_sandboxes(limit=page, cursor=cursor, status=status)
        items = payload.get("items") if isinstance(payload, Mapping) else None
        views = [to_view(item) for item in items or [] if isinstance(item, Mapping)]
        for view in views:
            await self._enrich(view)
        if include_containers:
            await self._aggregate_containers(views)
        await self._registry.observe(
            {view.id for view in views if view.status != "expired"},
            known_sources={"manager"},
        )
        return views, payload.get("next_cursor") if isinstance(payload, Mapping) else None

    async def _aggregate_containers(self, views: list[SandboxView]) -> None:
        """Fill container health for a bounded prefix of the list."""
        targets = [
            view
            for view in views[:MAX_CONTAINER_AGGREGATE]
            if view.status in {"ready", "starting"} and view.containers is None
        ]
        if not targets:
            return
        semaphore = asyncio.Semaphore(8)

        async def fill(view: SandboxView) -> None:
            async with semaphore:
                try:
                    payload = await self._gateway.get_sandbox(view.id)
                except NeoError:
                    return
                view.containers = _containers(payload)

        await asyncio.gather(*(fill(view) for view in targets))

    async def _fetch_many(self, sandbox_ids: list[str]) -> list[SandboxView]:
        semaphore = asyncio.Semaphore(8)

        async def fetch(sandbox_id: str) -> SandboxView | None:
            async with semaphore:
                try:
                    payload = await self._gateway.get_sandbox(sandbox_id)
                except NeoError as exc:
                    if exc.code in {"not_found", "sandbox_expired"}:
                        await self._registry.remove(sandbox_id)
                        return None
                    raise
                return await self._enrich(to_view(payload))

        results = await asyncio.gather(*(fetch(item) for item in sandbox_ids))
        return [item for item in results if item is not None]

    async def get(self, sandbox_id: str) -> SandboxView:
        """Return a sandbox with container health when a session is ready."""
        payload = await self._gateway.get_sandbox(sandbox_id)
        return await self._enrich(to_view(payload))

    async def create(
        self,
        *,
        profile: str | None = None,
        ttl: int | None = None,
        cargo_id: str | None = None,
        alias: str | None = None,
        actuator: str | None = None,
        wait_seconds: int = 0,
        default_profile: str = "python-default",
        default_ttl: int = 3600,
    ) -> SandboxView:
        """Create a sandbox and register it in the ledger."""
        resolved_profile = (profile or default_profile or "python-default").strip()
        resolved_ttl = default_ttl if ttl is None else ttl

        async def runner() -> SandboxView:
            payload = await self._gateway.create_sandbox(
                profile=resolved_profile,
                ttl=resolved_ttl,
                cargo_id=cargo_id,
            )
            return to_view(payload)

        view = await self._audited(
            "sandbox.create", resolved_profile, actuator or "system", runner
        )
        await self._registry.upsert(
            view.id,
            alias=alias or view.id,
            source="manager",
            created_by=actuator,
        )
        if wait_seconds > 0:
            view = await self.wait_ready(view.id, timeout=wait_seconds)
        return await self._enrich(view)

    async def wait_ready(self, sandbox_id: str, *, timeout: int = 60, interval: float = 2.0) -> SandboxView:
        """Poll until the sandbox is ready, failed, or expired."""
        deadline = asyncio.get_running_loop().time() + max(1, timeout)
        last: SandboxView | None = None
        while True:
            last = await self.get(sandbox_id)
            if last.status in {"ready", "failed", "expired", "idle"}:
                return last
            if asyncio.get_running_loop().time() >= deadline:
                return last
            await asyncio.sleep(interval)

    async def extend_ttl(self, sandbox_id: str, extend_by: int, *, actor: str = "system") -> SandboxView:
        """Extend the absolute TTL in seconds."""
        if extend_by <= 0:
            raise NeoError("validation_error", "extend_by must be positive")

        async def runner() -> SandboxView:
            async with self._lock(sandbox_id):
                payload = await self._gateway.extend_ttl(sandbox_id, extend_by)
                return await self._enrich(to_view(payload))

        return await self._audited("sandbox.extend_ttl", sandbox_id, actor, runner)

    async def keepalive(self, sandbox_id: str, *, actor: str = "system") -> SandboxView:
        """Reset the idle timer without extending the TTL."""

        async def runner() -> SandboxView:
            async with self._lock(sandbox_id):
                await self._gateway.keepalive(sandbox_id)
                return await self.get(sandbox_id)

        return await self._audited("sandbox.keepalive", sandbox_id, actor, runner)

    async def stop(self, sandbox_id: str, *, actor: str = "system") -> SandboxView:
        """Stop containers, keeping the cargo volume."""

        async def runner() -> SandboxView:
            async with self._lock(sandbox_id):
                await self._gateway.stop_sandbox(sandbox_id)
                return await self.get(sandbox_id)

        return await self._audited("sandbox.stop", sandbox_id, actor, runner)

    async def delete(self, sandbox_id: str, *, actor: str = "system") -> None:
        """Delete a sandbox and forget its ledger entry."""

        async def runner() -> None:
            async with self._lock(sandbox_id):
                await self._gateway.delete_sandbox(sandbox_id)
                await self._registry.remove(sandbox_id)

        await self._audited("sandbox.delete", sandbox_id, actor, runner)

    async def batch(
        self,
        action: str,
        sandbox_ids: list[str],
        *,
        extend_by: int | None = None,
        actor: str = "system",
    ) -> list[dict[str, Any]]:
        """Apply one action to several sandboxes, reporting per-target results."""
        if action not in {"stop", "delete", "keepalive", "ttl"}:
            raise NeoError("validation_error", f"Unknown batch action: {action}")
        if action == "ttl" and (extend_by is None or extend_by <= 0):
            raise NeoError("validation_error", "extend_by must be positive")
        if not sandbox_ids:
            raise NeoError("validation_error", "sandbox_ids must not be empty")

        semaphore = asyncio.Semaphore(BATCH_CONCURRENCY)

        async def one(sandbox_id: str) -> dict[str, Any]:
            async with semaphore:
                try:
                    if action == "stop":
                        await self.stop(sandbox_id, actor=actor)
                    elif action == "delete":
                        await self.delete(sandbox_id, actor=actor)
                    elif action == "keepalive":
                        await self.keepalive(sandbox_id, actor=actor)
                    else:
                        await self.extend_ttl(sandbox_id, int(extend_by or 0), actor=actor)
                except NeoError as exc:
                    return {"id": sandbox_id, "ok": False, "code": exc.code, "message": exc.message}
                except Exception as exc:  # pragma: no cover - defensive
                    return {
                        "id": sandbox_id,
                        "ok": False,
                        "code": "internal_error",
                        "message": str(exc),
                    }
                return {"id": sandbox_id, "ok": True}

        return list(await asyncio.gather(*(one(item) for item in sandbox_ids)))
