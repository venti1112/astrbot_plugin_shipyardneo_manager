"""Health, overview aggregation, and garbage-collection control."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from ..core.config import InstanceSettings, Settings
from ..core.errors import NeoError
from ..core.gateway import BayGateway
from ..core.models import GcStatusView, OverviewView, seconds_until
from .audit import AuditLog
from .jobs import JobManager
from .sandboxes import SandboxService, to_view

GC_TASKS = ("idle_session", "expired_sandbox", "orphan_cargo", "orphan_container")
SAFE_GC_TASKS = ("expired_sandbox", "orphan_cargo", "orphan_container")
EXPIRING_SOON_SECONDS = 600
MAX_OVERVIEW_PAGES = 3


class OpsService:
    """Operational read models and the guarded GC trigger."""

    def __init__(
        self,
        gateway: BayGateway,
        sandboxes: SandboxService,
        jobs: JobManager,
        settings: Settings,
        instance: InstanceSettings | None = None,
        audit: AuditLog | None = None,
    ) -> None:
        self._gateway = gateway
        self._sandboxes = sandboxes
        self._jobs = jobs
        self._settings = settings
        self._instance = instance or settings.active
        self._audit = audit

    async def health(self) -> dict[str, Any]:
        """Return a health probe for the active instance."""
        return await self._gateway.health()

    async def gc_status(self) -> GcStatusView:
        """Return garbage-collector state."""
        payload = await self._gateway.gc_status()
        tasks = payload.get("tasks") if isinstance(payload, Mapping) else {}
        return GcStatusView(
            enabled=bool(payload.get("enabled")),
            is_running=bool(payload.get("is_running")),
            instance_id=payload.get("instance_id"),
            interval_seconds=payload.get("interval_seconds"),
            tasks=dict(tasks) if isinstance(tasks, Mapping) else {},
        )

    async def gc_run(
        self,
        *,
        tasks: list[str] | None = None,
        include_idle: bool = False,
        actor: str = "system",
    ) -> dict[str, Any]:
        """Run one GC cycle.

        Args:
            tasks: Requested task names; defaults to the safe subset.
            include_idle: Must be true to allow ``idle_session``, which reclaims
                live sessions (including sandboxes AstrBot is using right now).
        """
        requested = [task.strip() for task in (tasks or []) if task and task.strip()]
        resolved = requested or list(SAFE_GC_TASKS)
        unknown = [task for task in resolved if task not in GC_TASKS]
        if unknown:
            raise NeoError("validation_error", f"Unknown GC tasks: {', '.join(unknown)}")
        if "idle_session" in resolved and not include_idle:
            raise NeoError(
                "idle_session_requires_confirmation",
                "idle_session reclaims live sessions and must be requested explicitly",
            )
        result = await self._gateway.gc_run(resolved)
        if self._audit is not None:
            await self._audit.record(
                "gc.run",
                "gc",
                actor=actor,
                detail={
                    "tasks": resolved,
                    "cleaned": result.get("total_cleaned"),
                    "errors": result.get("total_errors"),
                },
            )
        return result

    async def overview(self) -> OverviewView:
        """Aggregate the landing page data with bounded upstream calls."""
        health = await self.health()

        views = []
        cursor: str | None = None
        for _ in range(MAX_OVERVIEW_PAGES):
            payload = await self._gateway.list_sandboxes(limit=100, cursor=cursor)
            items = payload.get("items") if isinstance(payload, Mapping) else None
            if not items:
                break
            views.extend(to_view(item) for item in items if isinstance(item, Mapping))
            cursor = payload.get("next_cursor") if isinstance(payload, Mapping) else None
            if not cursor:
                break

        counts: dict[str, int] = {}
        for view in views:
            counts[view.status] = counts.get(view.status, 0) + 1

        expiring = [
            view
            for view in views
            if view.expires_at
            and (seconds_until(view.expires_at) is not None)
            and 0 <= (seconds_until(view.expires_at) or 0) <= EXPIRING_SOON_SECONDS
        ]
        expiring.sort(key=lambda item: seconds_until(item.expires_at) or 0)

        gc_state: GcStatusView | None
        try:
            gc_state = await self.gc_status()
        except NeoError:
            gc_state = None

        return OverviewView(
            generated_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            instance=self._instance.public(),
            health=health,
            counts=counts,
            total=len(views),
            expiring_soon=expiring[:8],
            gc=gc_state,
            recent_jobs=self._jobs.list(6),
        )
