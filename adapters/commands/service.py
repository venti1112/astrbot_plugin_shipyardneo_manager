"""Chat command implementations.

AstrBot resolves a handler's owning plugin by its module path, so the decorated
methods must live in ``main.py``. This module holds the logic they call, keeping
``main.py`` a thin wiring file.
"""

from __future__ import annotations

from typing import Any

from ...core.container import AppContainer
from ...core.errors import NeoError
from ...core.i18n import t
from ...core.models import seconds_until

MAX_LIST_ROWS = 10


def _fmt_ttl(value: str | None) -> str:
    remaining = seconds_until(value)
    if remaining is None:
        return "∞"
    if remaining <= 0:
        return "0s"
    hours, rest = divmod(remaining, 3600)
    minutes, seconds = divmod(rest, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes:
        return f"{minutes}m{seconds:02d}s"
    return f"{seconds}s"


class CommandService:
    """Render command output for one locale at a time."""

    def __init__(self, app: AppContainer) -> None:
        self._app = app

    async def dispatch(self, name: str, locale: str, **params: Any) -> str:
        """Route a subcommand name to its implementation."""
        handler = getattr(self, f"cmd_{name}", None)
        if handler is None:
            return self._help(locale)
        try:
            return await handler(locale, **params)
        except NeoError as exc:
            return self._error(locale, exc)

    # ------------------------------------------------------------------
    # Renderers
    # ------------------------------------------------------------------

    def _error(self, locale: str, exc: NeoError) -> str:
        message = t(locale, f"error.{exc.code}", default=exc.message or exc.code, **exc.params)
        hint = t(locale, exc.hint_key, default="")
        return f"✗ {message}\n· {hint}" if hint else f"✗ {message}"

    def _help(self, locale: str, name: str | None = None) -> str:
        return t(locale, "cmd.help", name=name or "")

    async def cmd_help(self, locale: str) -> str:
        """Show command usage."""
        return self._help(locale)

    async def cmd_status(self, locale: str) -> str:
        """Show instance health and sandbox counts."""
        overview = await self._app.ops.overview()
        health = overview.health
        health_line = (
            t(
                locale,
                "cmd.status.health_ok",
                latency=health.get("latency_ms", 0),
            )
            if health.get("ok")
            else t(locale, "cmd.status.health_fail", detail=health.get("status_code") or "n/a")
        )
        counts = ", ".join(f"{key}={value}" for key, value in sorted(overview.counts.items())) or "-"
        gc_state = "-"
        if overview.gc is not None:
            gc_state = t(
                locale,
                "cmd.status.gc",
                enabled=t(locale, "common.on" if overview.gc.enabled else "common.off"),
                running=t(locale, "common.yes" if overview.gc.is_running else "common.no"),
                interval=overview.gc.interval_seconds or "-",
            )
        instance = overview.instance
        return "\n".join(
            [
                t(locale, "cmd.status.title", endpoint=instance.get("endpoint", "")),
                f"· {health_line}",
                t(locale, "cmd.status.counts", total=overview.total, counts=counts),
                f"· {gc_state}",
                t(
                    locale,
                    "cmd.status.instance",
                    source=instance.get("source_label", ""),
                    token_source=instance.get("token_source", ""),
                ),
            ]
        )

    async def cmd_ls(self, locale: str, status: str = "all", page: int = 1) -> str:
        """List sandboxes, optionally filtered by status and page."""
        status = (status or "").strip()
        if status.lower() in {"", "all", "*", "-"}:
            status = ""
        page = max(1, page)

        items, _cursor = await self._app.sandboxes.list(
            status=status or None, limit=self._app.settings.page_size
        )
        if not items:
            return t(locale, "cmd.ls.empty")

        start = (page - 1) * MAX_LIST_ROWS
        window = items[start : start + MAX_LIST_ROWS]
        if not window:
            return t(locale, "cmd.ls.empty")

        lines = [t(locale, "cmd.ls.title", count=len(items), page=page)]
        for item in window:
            alias = item.alias or item.id
            lines.append(
                t(
                    locale,
                    "cmd.ls.row",
                    alias=alias[:18],
                    id=item.id,
                    status=item.status,
                    profile=item.profile,
                    ttl=_fmt_ttl(item.expires_at),
                )
            )
        if len(items) > start + MAX_LIST_ROWS:
            lines.append(
                t(locale, "cmd.ls.more", page=page + 1, status=status or "all")
            )
        return "\n".join(lines)

    async def cmd_info(self, locale: str, sandbox_id: str) -> str:
        """Show one sandbox in detail."""
        view = await self._app.sandboxes.get(sandbox_id)
        lines = [
            t(locale, "cmd.info.title", id=view.id),
            t(locale, "cmd.info.alias", alias=view.alias or "-"),
            t(locale, "cmd.info.status", status=view.status, profile=view.profile),
            t(locale, "cmd.info.cargo", cargo=view.cargo_id or "-"),
            t(locale, "cmd.info.capabilities", capabilities=", ".join(view.capabilities) or "-"),
            t(locale, "cmd.info.expires", ttl=_fmt_ttl(view.expires_at)),
            t(locale, "cmd.info.idle", idle=_fmt_ttl(view.idle_expires_at)),
        ]
        if view.containers:
            for container in view.containers:
                lines.append(
                    t(
                        locale,
                        "cmd.info.container",
                        name=container.name,
                        type=container.runtime_type,
                        status=container.status,
                        version=container.version or "-",
                        healthy=t(
                            locale,
                            "common.unknown"
                            if container.healthy is None
                            else ("common.yes" if container.healthy else "common.no"),
                        ),
                    )
                )
        return "\n".join(lines)

    async def cmd_new(
        self,
        locale: str,
        profile: str = "default",
        ttl: int = 0,
        alias: str = "-",
    ) -> str:
        """Create a sandbox."""
        profile = (profile or "").strip()
        if profile.lower() in {"", "default", "-"}:
            profile = None
        alias = (alias or "").strip()
        if alias in {"", "-"}:
            alias = None
        instance = self._app.instance
        view = await self._app.sandboxes.create(
            profile=profile,
            ttl=ttl if ttl > 0 else instance.default_ttl,
            alias=alias,
            actuator="command",
            wait_seconds=45,
            default_profile=instance.default_profile,
            default_ttl=instance.default_ttl,
        )
        return t(
            locale,
            "cmd.new.created",
            id=view.id,
            alias=view.alias or view.id,
            profile=view.profile,
            status=view.status,
            ttl=_fmt_ttl(view.expires_at),
        )

    async def cmd_stop(self, locale: str, sandbox_id: str) -> str:
        """Stop a sandbox."""
        view = await self._app.sandboxes.stop(sandbox_id, actor="command")
        return t(locale, "cmd.stop.done", id=view.id, status=view.status)

    async def cmd_rm(self, locale: str, sandbox_id: str) -> str:
        """Delete a sandbox."""
        await self._app.sandboxes.delete(sandbox_id, actor="command")
        return t(locale, "cmd.rm.done", id=sandbox_id)

    async def cmd_ttl(self, locale: str, sandbox_id: str, seconds: int) -> str:
        """Extend a sandbox TTL."""
        view = await self._app.sandboxes.extend_ttl(sandbox_id, seconds, actor="command")
        return t(locale, "cmd.ttl.done", id=view.id, ttl=_fmt_ttl(view.expires_at))

    async def cmd_keepalive(self, locale: str, sandbox_id: str) -> str:
        """Reset the idle timer."""
        view = await self._app.sandboxes.keepalive(sandbox_id, actor="command")
        return t(locale, "cmd.keepalive.done", id=view.id, idle=_fmt_ttl(view.idle_expires_at))

    async def cmd_profiles(self, locale: str) -> str:
        """List profiles."""
        profiles = await self._app.profiles.list(detail=True)
        if not profiles:
            return t(locale, "cmd.profiles.empty")
        lines = [t(locale, "cmd.profiles.title", count=len(profiles))]
        for profile in profiles[:15]:
            lines.append(
                t(
                    locale,
                    "cmd.profiles.line",
                    id=profile.id,
                    capabilities=", ".join(profile.capabilities) or "-",
                    idle=profile.idle_timeout or "-",
                )
            )
        return "\n".join(lines)

    async def cmd_history(self, locale: str, sandbox_id: str, count: int = 10) -> str:
        """Show recent executions for a sandbox."""
        limit = max(1, min(30, count))
        entries, total = await self._app.history.list(sandbox_id, limit=limit)
        if not entries:
            return t(locale, "cmd.history.empty", id=sandbox_id)
        lines = [t(locale, "cmd.history.title", id=sandbox_id, total=total)]
        for entry in entries:
            stamp = (entry.created_at or "")[11:19] or "-"
            lines.append(
                t(
                    locale,
                    "cmd.history.line",
                    time=stamp,
                    source=t(
                        locale,
                        f"cmd.history.source.{entry.source}",
                        default=entry.source or "?",
                    ),
                    type=entry.exec_type or "-",
                    result=t(locale, "common.yes" if entry.success else "common.no"),
                    ms=entry.duration_ms if entry.duration_ms is not None else "-",
                    desc=(entry.description or entry.tags or "-")[:24],
                )
            )
        return "\n".join(lines)

    async def cmd_gc_status(self, locale: str) -> str:
        """Show GC status."""
        status = await self._app.ops.gc_status()
        return t(
            locale,
            "cmd.gc.status",
            enabled=t(locale, "common.on" if status.enabled else "common.off"),
            running=t(locale, "common.yes" if status.is_running else "common.no"),
            interval=status.interval_seconds or "-",
        )

    async def cmd_gc_run(
        self,
        locale: str,
        tasks: str = "safe",
        include_idle: bool = False,
    ) -> str:
        """Run a GC cycle."""
        raw = (tasks or "").strip()
        task_list = None
        if raw.lower() not in {"", "safe", "default", "-"}:
            task_list = [part for part in raw.replace(",", " ").split() if part]

        result = await self._app.ops.gc_run(
            tasks=task_list,
            include_idle=bool(include_idle),
            actor="command",
        )
        return t(
            locale,
            "cmd.gc.done",
            cleaned=result.get("total_cleaned", 0),
            errors=result.get("total_errors", 0),
            duration=result.get("duration_ms", 0),
        )
