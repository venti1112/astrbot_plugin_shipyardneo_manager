"""Plugin entry point.

AstrBot resolves a handler's owning plugin from its module path, so decorated
command handlers must stay in this file.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star
from astrbot.api.util import get_astrbot_plugin_data_path
from astrbot.core.message.message_event_result import MessageChain

from .adapters.commands.service import CommandService
from .adapters.commands.session_exec import command_body, run_in_session
from .adapters.web.router import WebApi, register_routes
from .core.config import (
    DEFAULT_ENDPOINT,
    DEFAULT_PROFILE,
    DEFAULT_TTL,
    PLUGIN_NAME,
    resolve_settings,
)
from .core.i18n import t
from .core.container import AppContainer


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", value).strip("-")
    return cleaned[:64] or "config"


class ShipyardNeoManagerPlugin(Star):
    def __init__(self, context: Context, config: Any = None) -> None:
        super().__init__(context)
        self.context = context
        self.plugin_config = config or {}
        data_dir = Path(get_astrbot_plugin_data_path()) / PLUGIN_NAME
        try:
            astrbot_config = self.context.get_config()
        except Exception:  # pragma: no cover - depends on host init order
            astrbot_config = {}
        settings = resolve_settings(
            self.plugin_config,
            astrbot_config=astrbot_config,
            data_dirs=[data_dir],
        )
        self._resolved_settings = settings
        self.app = AppContainer(
            settings,
            data_dir,
            logger=logger,
            notifier=self._notify_alert,
            config_catalog=self._astrbot_config_catalog,
            config_resolver=self._astrbot_config_info,
        )
        self.commands = CommandService(self.app)
        self.web = WebApi(self.app)
        register_routes(context, self.web, PLUGIN_NAME)
        logger.info(
            "Shipyard Neo manager ready: endpoint=%s (source=%s), token=%s",
            settings.active.endpoint,
            settings.active.source,
            settings.active.token_source,
        )

    async def _notify_alert(self, text: str) -> bool:
        """Push one inspection digest to the configured session."""
        umo = self.app.settings.alert_umo
        if not umo:
            return False
        try:
            return await self.context.send_message(umo, MessageChain().message(text))
        except Exception:
            logger.warning("Shipyard Neo manager: alert delivery failed", exc_info=True)
            return False

    # ------------------------------------------------------------------
    # AstrBot configuration profiles
    # ------------------------------------------------------------------

    def _astrbot_config_catalog(self) -> list[dict[str, Any]]:
        """Discover Bay endpoints from every AstrBot configuration profile."""
        try:
            manager = getattr(self.context, "astrbot_config_mgr", None)
            if manager is None:
                return []
            infos: dict[str, dict[str, Any]] = {}
            for item in manager.get_conf_list() or []:
                if isinstance(item, Mapping):
                    conf_id = str(item.get("id") or "")
                    if conf_id:
                        infos[conf_id] = dict(item)
            configs = getattr(manager, "confs", None) or {}
            result: list[dict[str, Any]] = []
            for raw_id, conf in configs.items():
                if not isinstance(conf, Mapping):
                    continue
                conf_id = str(raw_id)
                provider = conf.get("provider_settings") or {}
                sandbox = provider.get("sandbox") if isinstance(provider, Mapping) else {}
                if not isinstance(sandbox, Mapping):
                    sandbox = {}
                booter = str(sandbox.get("booter") or "").strip()
                endpoint = str(sandbox.get("shipyard_neo_endpoint") or "").strip()
                if booter and booter != "shipyard_neo":
                    continue
                if not booter and not endpoint:
                    continue
                resolved_endpoint = endpoint or DEFAULT_ENDPOINT
                token = str(sandbox.get("shipyard_neo_access_token") or "").strip()
                if not token:
                    base = self._resolved_settings.active
                    if resolved_endpoint.rstrip("/") == base.endpoint.rstrip("/"):
                        token = base.access_token
                try:
                    ttl = int(sandbox.get("shipyard_neo_ttl"))
                except (TypeError, ValueError):
                    ttl = DEFAULT_TTL
                profile = str(sandbox.get("shipyard_neo_profile") or "").strip() or DEFAULT_PROFILE
                name = str(infos.get(conf_id, {}).get("name") or conf_id)
                result.append(
                    {
                        "id": f"cfg-{_slug(conf_id)[:59]}",
                        "label": name,
                        "endpoint": resolved_endpoint,
                        "access_token": token,
                        "default_profile": profile,
                        "default_ttl": max(0, min(604800, ttl)),
                        "configs": [{"id": conf_id, "name": name}],
                    }
                )
            return result
        except Exception:
            logger.warning(
                "Shipyard Neo manager: failed to discover AstrBot configuration profiles",
                exc_info=True,
            )
            return []

    def _astrbot_config_info(self, umo: str) -> dict[str, Any] | None:
        """Map a session UMO onto its AstrBot configuration profile metadata."""
        try:
            manager = getattr(self.context, "astrbot_config_mgr", None)
            if manager is None or not umo:
                return None
            info = manager.get_conf_info(umo)
            return dict(info) if isinstance(info, Mapping) else None
        except Exception:
            return None

    async def initialize(self) -> None:
        """Probe Bay and start the janitor without blocking plugin load."""
        await self.app.janitor.start()
        try:
            health = await self.app.ops.health()
        except Exception as exc:  # pragma: no cover - depends on deployment
            logger.warning("Shipyard Neo manager: health probe failed: %s", exc)
            return
        if health.get("ok"):
            logger.info(
                "Shipyard Neo manager: Bay healthy in %sms", health.get("latency_ms")
            )
        else:
            logger.warning(
                "Shipyard Neo manager: Bay unreachable at %s (status=%s). "
                "The console stays available in degraded mode.",
                self.app.instance.endpoint,
                health.get("status_code"),
            )

    async def terminate(self) -> None:
        """Close the connection pool and cancel running jobs."""
        try:
            await self.app.aclose()
        except Exception:
            logger.warning("Shipyard Neo manager: cleanup failed", exc_info=True)

    # ------------------------------------------------------------------
    # /sbm
    # ------------------------------------------------------------------

    @filter.command_group("sbm")
    async def sbm(self, event: AstrMessageEvent):
        """Shipyard Neo sandbox manager."""
        yield event.plain_result("")

    @filter.command("sbsh")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbsh(self, event: AstrMessageEvent):
        """Run a shell command in this session's sandbox: /sbsh <command>."""
        locale = await self.context.get_locale(event.unified_msg_origin)
        yield event.plain_result(
            await run_in_session(
                self.app,
                locale,
                session_id=event.unified_msg_origin,
                source=command_body(event.message_str, "sbsh"),
                kind="shell",
                actor=self._chat_actor(event),
            )
        )

    @filter.command("sbpy")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbpy(self, event: AstrMessageEvent):
        """Run Python in this session's sandbox: /sbpy <code>."""
        locale = await self.context.get_locale(event.unified_msg_origin)
        yield event.plain_result(
            await run_in_session(
                self.app,
                locale,
                session_id=event.unified_msg_origin,
                source=command_body(event.message_str, "sbpy"),
                kind="python",
                actor=self._chat_actor(event),
            )
        )

    @sbm.command("help")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_help(self, event: AstrMessageEvent):
        """Show /sbm usage."""
        yield event.plain_result(await self._run(event, "help"))

    @sbm.command("status")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_status(self, event: AstrMessageEvent):
        """Show Bay health, sandbox counts, and GC state."""
        yield event.plain_result(await self._run(event, "status"))

    @sbm.command("ls")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_ls(
        self,
        event: AstrMessageEvent,
        status: str = "all",
        page: int = 1,
    ):
        """List sandboxes: /sbm ls [status] [page]."""
        yield event.plain_result(
            await self._run(event, "ls", status=status, page=page)
        )

    @sbm.command("info")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_info(self, event: AstrMessageEvent, sandbox_id: str):
        """Show one sandbox: /sbm info <sandbox_id>."""
        yield event.plain_result(
            await self._run(event, "info", sandbox_id=sandbox_id)
        )

    @sbm.command("new")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_new(
        self,
        event: AstrMessageEvent,
        profile: str = "default",
        ttl: int = 0,
        alias: str = "-",
    ):
        """Create a sandbox: /sbm new [profile] [ttl] [alias]."""
        yield event.plain_result(
            await self._run(event, "new", profile=profile, ttl=ttl, alias=alias)
        )

    @sbm.command("stop")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_stop(self, event: AstrMessageEvent, sandbox_id: str):
        """Stop a sandbox: /sbm stop <sandbox_id>."""
        yield event.plain_result(
            await self._run(event, "stop", sandbox_id=sandbox_id)
        )

    @sbm.command("rm")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_rm(
        self,
        event: AstrMessageEvent,
        sandbox_id: str,
    ):
        """Delete a sandbox: /sbm rm <sandbox_id>."""
        yield event.plain_result(
            await self._run(event, "rm", sandbox_id=sandbox_id)
        )

    @sbm.command("ttl")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_ttl(
        self,
        event: AstrMessageEvent,
        sandbox_id: str,
        seconds: int,
    ):
        """Extend TTL: /sbm ttl <sandbox_id> <seconds>."""
        yield event.plain_result(
            await self._run(event, "ttl", sandbox_id=sandbox_id, seconds=seconds)
        )

    @sbm.command("keepalive")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_keepalive(self, event: AstrMessageEvent, sandbox_id: str):
        """Reset the idle timer: /sbm keepalive <sandbox_id>."""
        yield event.plain_result(
            await self._run(event, "keepalive", sandbox_id=sandbox_id)
        )

    @sbm.command("profiles")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_profiles(self, event: AstrMessageEvent):
        """List profiles: /sbm profiles."""
        yield event.plain_result(await self._run(event, "profiles"))

    @sbm.command("history")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_history(
        self,
        event: AstrMessageEvent,
        sandbox_id: str,
        count: int = 10,
    ):
        """Recent executions: /sbm history <sandbox_id> [count]."""
        yield event.plain_result(
            await self._run(event, "history", sandbox_id=sandbox_id, count=count)
        )

    @sbm.command("umo")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_umo(self, event: AstrMessageEvent):
        """Show this session's UMO, useful for alert_umo."""
        locale = await self.context.get_locale(event.unified_msg_origin)
        yield event.plain_result(
            t(
                locale,
                "cmd.umo",
                umo=event.unified_msg_origin,
                platform=event.get_platform_name() or "-",
            )
        )

    @sbm.group("gc")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_gc(self, event: AstrMessageEvent):
        """Garbage collection: /sbm gc status | /sbm gc run."""
        yield event.plain_result("")

    @sbm_gc.command("status")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_gc_status(self, event: AstrMessageEvent):
        """Show GC state."""
        yield event.plain_result(await self._run(event, "gc_status"))

    @sbm_gc.command("run")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def sbm_gc_run(
        self,
        event: AstrMessageEvent,
        tasks: str = "safe",
        include_idle: bool = False,
    ):
        """Run GC: /sbm gc run [tasks] [include_idle]."""
        yield event.plain_result(
            await self._run(
                event,
                "gc_run",
                tasks=tasks,
                include_idle=include_idle,
            )
        )

    @staticmethod
    def _chat_actor(event: AstrMessageEvent) -> str:
        """Identify the sender, plus the group when the message comes from one.
        """
        try:
            name = (event.get_sender_name() or "").strip()
        except Exception:  # pragma: no cover - platform dependent
            name = ""
        try:
            sender_id = (event.get_sender_id() or "").strip()
        except Exception:  # pragma: no cover - platform dependent
            sender_id = ""
        label = name or "unknown"
        actor = f"{label} ({sender_id})" if sender_id else label

        try:
            group_id = (event.get_group_id() or "").strip()
        except Exception:  # pragma: no cover - platform dependent
            group_id = ""
        if not group_id:
            return actor

        try:
            group = getattr(getattr(event, "message_obj", None), "group", None)
            group_name = str(getattr(group, "group_name", "") or "").strip()
        except Exception:  # pragma: no cover - platform dependent
            group_name = ""
        return f"{actor} @ {group_name}({group_id})" if group_name else f"{actor} @ {group_id}"

    async def _run(self, event: AstrMessageEvent, name: str, **params: Any) -> str:
        locale = await self.context.get_locale(event.unified_msg_origin)
        return await self.commands.dispatch(name, locale, **params)
