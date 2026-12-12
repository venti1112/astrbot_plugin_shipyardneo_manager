"""Periodic read-only inspection with de-duplicated alerts."""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..core.config import Settings
from ..core.i18n import t
from ..core.models import seconds_until
from .ops import OpsService
from .sandboxes import SandboxService

HEALTH_STRIKES_REQUIRED = 3
MAX_HEALTH_CHECKS = 10


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(slots=True)
class Alert:
    """One observation worth telling the operator about."""

    key: str
    kind: str
    text: str
    subjects: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "kind": self.kind,
            "text": self.text,
            "subjects": list(self.subjects),
        }


class Janitor:
    """Background inspection loop; state lives in ``janitor_state.json``."""

    def __init__(
        self,
        sandboxes: SandboxService,
        ops: OpsService,
        settings: Settings,
        *,
        state_path: Path,
        notify: Callable[[str], Awaitable[bool]] | None = None,
        logger: Any = None,
    ) -> None:
        self._sandboxes = sandboxes
        self._ops = ops
        self._settings = settings
        self._state_path = state_path
        self._notify = notify
        self._logger = logger
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the loop when enabled in configuration."""
        if not self._settings.janitor_enabled or self._task is not None:
            return
        self._task = asyncio.create_task(self._loop(), name="neo-janitor")

    async def stop(self) -> None:
        """Cancel the loop."""
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                if self._logger is not None:
                    self._logger.warning("Janitor cycle failed", exc_info=True)
            await asyncio.sleep(self._settings.janitor_interval)

    # ------------------------------------------------------------------
    # Inspection
    # ------------------------------------------------------------------

    async def run_once(self) -> dict[str, Any]:
        """Run one inspection cycle and return a summary."""
        async with self._lock:
            state = self._load_state()
            alerts: list[Alert] = []
            errors: list[str] = []

            try:
                views, _ = await self._sandboxes.list(limit=200)
            except Exception as exc:
                errors.append(f"list: {exc}")
                views = []

            alerts.extend(self._ttl_alerts(views))
            alerts.extend(self._idle_alerts(views))
            alerts.extend(await self._health_alerts(views, state, errors))

            try:
                await self._ops.gc_status()
            except Exception as exc:
                alerts.append(
                    Alert(
                        key="gc:status",
                        kind="gc",
                        text=t(self._locale(), "alert.gc", default="GC status failed: {detail}", detail=str(exc)),
                    )
                )

            fresh = self._apply_cooldown(alerts, state)
            delivered = False
            if fresh and self._notify is not None and self._settings.alert_umo:
                message = self._compose(fresh)
                try:
                    delivered = await self._notify(message)
                except Exception as exc:  # pragma: no cover - platform dependent
                    errors.append(f"notify: {exc}")

            state["last_run"] = _now_iso()
            state["last_alerts"] = [alert.to_dict() for alert in alerts][:20]
            state["last_delivered"] = delivered
            state["errors"] = errors[-5:]
            self._save_state(state)

            return {
                "run_at": state["last_run"],
                "checked": len(views),
                "alerts": [alert.to_dict() for alert in alerts],
                "notified": delivered,
                "errors": errors,
            }

    def _locale(self) -> str:
        return self._settings.default_locale

    def _label(self, view: Any) -> str:
        return view.alias or view.id

    def _ttl_alerts(self, views: list[Any]) -> list[Alert]:
        threshold = self._settings.alert_ttl_seconds
        soon = []
        for view in views:
            remaining = seconds_until(view.expires_at)
            if remaining is None or remaining <= 0 or remaining > threshold:
                continue
            soon.append(f"{self._label(view)} ({view.id}) {remaining // 60}m")
        if not soon:
            return []
        return [
            Alert(
                key="ttl:soon",
                kind="ttl",
                text=t(
                    self._locale(),
                    "alert.ttl",
                    default="{count} sandbox(es) expire within {minutes} minutes: {items}",
                    count=len(soon),
                    minutes=threshold // 60,
                    items=", ".join(soon[:5]),
                ),
                subjects=[item.split(" (")[1].rstrip(")") for item in soon[:5]],
            )
        ]

    def _idle_alerts(self, views: list[Any]) -> list[Alert]:
        threshold = self._settings.alert_idle_seconds
        orphans = []
        for view in views:
            if view.status != "idle":
                continue
            idle_for = seconds_until(view.idle_expires_at)
            if idle_for is None or idle_for > -threshold:
                continue
            orphans.append(f"{self._label(view)} ({view.id})")
        if not orphans:
            return []
        return [
            Alert(
                key="idle:orphan",
                kind="idle",
                text=t(
                    self._locale(),
                    "alert.idle",
                    default="{count} sandbox(es) idle far beyond their idle timeout: {items}",
                    count=len(orphans),
                    items=", ".join(orphans[:5]),
                ),
                subjects=[item.rsplit("(", 1)[1].rstrip(")") for item in orphans[:5]],
            )
        ]

    async def _health_alerts(
        self, views: list[Any], state: dict[str, Any], errors: list[str]
    ) -> list[Alert]:
        strikes: dict[str, int] = {
            str(key): int(value) for key, value in (state.get("health_strikes") or {}).items()
        }
        unhealthy: list[str] = []
        checked = 0
        for view in views:
            if view.status not in {"ready", "failed"}:
                continue
            if checked >= MAX_HEALTH_CHECKS:
                break
            checked += 1
            if view.status == "failed":
                strikes[view.id] = strikes.get(view.id, 0) + 1
                unhealthy.append(f"{self._label(view)} ({view.id}) failed")
                continue
            try:
                detail = await self._sandboxes.get(view.id)
            except Exception as exc:
                errors.append(f"detail {view.id}: {exc}")
                continue
            bad = [item for item in (detail.containers or []) if item.healthy is False]
            if bad:
                strikes[view.id] = strikes.get(view.id, 0) + 1
                if strikes[view.id] >= HEALTH_STRIKES_REQUIRED:
                    names = ",".join(item.name for item in bad)
                    unhealthy.append(f"{self._label(view)} ({view.id}) {names}")
            else:
                strikes.pop(view.id, None)

        state["health_strikes"] = strikes
        if not unhealthy:
            return []
        return [
            Alert(
                key="health:degraded",
                kind="health",
                text=t(
                    self._locale(),
                    "alert.health",
                    default="{count} sandbox(es) report unhealthy containers: {items}",
                    count=len(unhealthy),
                    items=", ".join(unhealthy[:5]),
                ),
                subjects=[item.rsplit("(", 1)[1].split(")")[0] for item in unhealthy[:5]],
            )
        ]

    def _apply_cooldown(self, alerts: list[Alert], state: dict[str, Any]) -> list[Alert]:
        cooldowns: dict[str, float] = {
            str(key): float(value) for key, value in (state.get("cooldowns") or {}).items()
        }
        now = time.time()
        fresh: list[Alert] = []
        window = self._settings.alert_cooldown_seconds
        for alert in alerts:
            last = cooldowns.get(alert.key, 0.0)
            if now - last >= window:
                fresh.append(alert)
                cooldowns[alert.key] = now
        state["cooldowns"] = cooldowns
        return fresh

    def _compose(self, alerts: list[Alert]) -> str:
        header = t(
            self._locale(),
            "alert.header",
            default="Shipyard Neo inspection ({time}) found {count} alert(s)",
            time=_now_iso(),
            count=len(alerts),
        )
        return "\n".join([header, *[f"· {alert.text}" for alert in alerts]])

    # ------------------------------------------------------------------
    # State and status
    # ------------------------------------------------------------------

    def _load_state(self) -> dict[str, Any]:
        if not self._state_path.is_file():
            return {}
        try:
            parsed = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def _save_state(self, state: dict[str, Any]) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self._state_path)
        except OSError:
            return None

    async def status(self) -> dict[str, Any]:
        """Return the janitor configuration plus the last cycle result."""
        state = self._load_state()
        return {
            "enabled": self._settings.janitor_enabled,
            "running": self._task is not None and not self._task.done(),
            "interval_seconds": self._settings.janitor_interval,
            "alert_umo_configured": bool(self._settings.alert_umo),
            "last_run": state.get("last_run"),
            "last_alerts": state.get("last_alerts") or [],
            "last_delivered": bool(state.get("last_delivered")),
            "errors": state.get("errors") or [],
        }
