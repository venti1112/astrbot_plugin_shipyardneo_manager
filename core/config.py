"""Base settings resolution; the panel overlay is merged on top by ``settings_store``."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

DEFAULT_ENDPOINT = "http://127.0.0.1:8114"
DEFAULT_PROFILE = "python-default"
DEFAULT_TTL = 3600
PLUGIN_NAME = "astrbot_plugin_shipyardneo_manager"

_SOURCE_LABELS = {
    "plugin": "config.instance",
    "plugin_legacy": "config.endpoint",
    "astrbot": "astrbot.provider_settings",
    "credentials": "credentials.json",
    "default": "builtin.default",
    "panel": "panel.instances",
}


@dataclass(frozen=True, slots=True)
class InstanceSettings:
    """A single Bay endpoint plus the credentials used to reach it."""

    id: str
    label: str
    endpoint: str
    access_token: str
    default_profile: str = DEFAULT_PROFILE
    default_ttl: int = DEFAULT_TTL
    source: str = "default"
    token_source: str = "none"
    configs: tuple[dict[str, Any], ...] = ()

    @property
    def configured(self) -> bool:
        """Whether an access token is available."""
        return bool(self.access_token)

    def public(self) -> dict[str, Any]:
        """Return a JSON-safe view without the secret."""
        return {
            "id": self.id,
            "label": self.label,
            "endpoint": self.endpoint,
            "default_profile": self.default_profile,
            "default_ttl": self.default_ttl,
            "source": self.source,
            "source_label": _SOURCE_LABELS.get(self.source, self.source),
            "token_source": self.token_source,
            "token_hint": f"…{self.access_token[-4:]}" if self.access_token else "",
            "configured": self.configured,
            "configs": [dict(item) for item in self.configs],
        }


@dataclass(frozen=True, slots=True)
class Settings:
    """Immutable runtime settings shared by every service."""

    instances: tuple[InstanceSettings, ...] = ()
    request_timeout: float = 20.0
    connect_timeout: float = 5.0
    page_size: int = 20
    max_upload_mb: int = 32
    max_text_kb: int = 1024
    read_only: bool = False
    default_locale: str = "zh-CN"
    janitor_enabled: bool = False
    janitor_interval: int = 300
    alert_umo: str = ""
    alert_ttl_seconds: int = 600
    alert_idle_seconds: int = 1800
    alert_cooldown_seconds: int = 21600
    audit_max_mb: int = 5
    default_instance: str = ""

    @property
    def active(self) -> InstanceSettings:
        """Return the instance the manager UI operates on."""
        if not self.instances:
            return InstanceSettings(
                id="default",
                label="Bay",
                endpoint=DEFAULT_ENDPOINT,
                access_token="",
                source="default",
            )
        if self.default_instance:
            for item in self.instances:
                if item.id == self.default_instance:
                    return item
        return self.instances[0]

    def instance(self, instance_id: str | None) -> InstanceSettings:
        """Return a named instance, falling back to the active one."""
        if not instance_id:
            return self.active
        for item in self.instances:
            if item.id == instance_id:
                return item
        return self.active

    def public(self) -> dict[str, Any]:
        """Return a JSON-safe view of the settings."""
        return {
            "instances": [item.public() for item in self.instances],
            "active_instance": self.active.id,
            "default_instance": self.default_instance,
            "request_timeout": self.request_timeout,
            "page_size": self.page_size,
            "max_upload_mb": self.max_upload_mb,
            "max_text_kb": self.max_text_kb,
            "read_only": self.read_only,
            "janitor_enabled": self.janitor_enabled,
            "janitor_interval": self.janitor_interval,
            "alert_umo": self.alert_umo,
            "alert_ttl_seconds": self.alert_ttl_seconds,
            "alert_idle_seconds": self.alert_idle_seconds,
            "alert_cooldown_seconds": self.alert_cooldown_seconds,
            "audit_max_mb": self.audit_max_mb,
        }


def normalize_endpoint(raw: str | None) -> str:
    """Normalize a Bay endpoint to ``scheme://host[:port][/path]``."""
    value = (raw or "").strip()
    if not value:
        return DEFAULT_ENDPOINT
    if "://" not in value:
        value = f"http://{value}"
    return value.rstrip("/")


def discover_token(directories: list[Path]) -> str:
    """Read a Bay API key from ``credentials.json`` in the given directories."""
    for directory in directories:
        path = directory / "credentials.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for key in ("api_key", "access_token", "token"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _as_int(value: Any, default: int, *, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _as_float(value: Any, default: float, *, minimum: float, maximum: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _parse_instances(raw: Any) -> list[InstanceSettings]:
    if not raw:
        return []
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return []
    elif isinstance(raw, (list, tuple)):
        parsed = list(raw)
    else:
        return []
    result: list[InstanceSettings] = []
    for index, item in enumerate(parsed):
        if not isinstance(item, Mapping):
            continue
        endpoint = normalize_endpoint(str(item.get("endpoint") or ""))
        result.append(
            InstanceSettings(
                id=str(item.get("id") or f"instance-{index + 1}"),
                label=str(item.get("label") or item.get("id") or f"Bay {index + 1}"),
                endpoint=endpoint,
                access_token=str(item.get("access_token") or "").strip(),
                default_profile=str(item.get("default_profile") or DEFAULT_PROFILE),
                default_ttl=_as_int(
                    item.get("default_ttl"),
                    DEFAULT_TTL,
                    minimum=0,
                    maximum=86400 * 7,
                ),
                source="plugin",
                token_source="plugin" if item.get("access_token") else "none",
            )
        )
    return result


def _sandbox_config(astrbot_config: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not astrbot_config:
        return {}
    provider = astrbot_config.get("provider_settings") or {}
    if not isinstance(provider, Mapping):
        return {}
    sandbox = provider.get("sandbox") or {}
    return sandbox if isinstance(sandbox, Mapping) else {}


def resolve_settings(
    plugin_config: Mapping[str, Any] | None,
    *,
    astrbot_config: Mapping[str, Any] | None = None,
    data_dirs: list[Path] | None = None,
) -> Settings:
    """Build :class:`Settings` from the plugin config and AstrBot's config."""
    config = plugin_config or {}
    sandbox = _sandbox_config(astrbot_config)
    search_dirs = list(data_dirs or [])
    bay_data_dir = os.environ.get("BAY_DATA_DIR")
    if bay_data_dir:
        search_dirs.append(Path(bay_data_dir))
    search_dirs.append(Path.cwd())

    default_profile = str(
        config.get("default_profile")
        or sandbox.get("shipyard_neo_profile")
        or DEFAULT_PROFILE
    )
    default_ttl = _as_int(
        config.get("default_ttl", sandbox.get("shipyard_neo_ttl", DEFAULT_TTL)),
        DEFAULT_TTL,
        minimum=0,
        maximum=86400 * 7,
    )

    instances = _parse_instances(config.get("instances"))
    if instances:
        instances = [
            replace(
                item,
                default_profile=item.default_profile or default_profile,
                default_ttl=item.default_ttl or default_ttl,
            )
            for item in instances
        ]
    else:
        plugin_endpoint = str(config.get("endpoint") or "").strip()
        plugin_token = str(config.get("access_token") or "").strip()
        astrbot_endpoint = str(sandbox.get("shipyard_neo_endpoint") or "").strip()
        astrbot_token = str(sandbox.get("shipyard_neo_access_token") or "").strip()

        if plugin_endpoint:
            endpoint, source = normalize_endpoint(plugin_endpoint), "plugin_legacy"
            token, token_source = plugin_token, ("plugin" if plugin_token else "none")
        elif astrbot_endpoint:
            endpoint, source = normalize_endpoint(astrbot_endpoint), "astrbot"
            token, token_source = astrbot_token, (
                "astrbot" if astrbot_token else "none"
            )
        else:
            endpoint, source = DEFAULT_ENDPOINT, "default"
            token, token_source = plugin_token, ("plugin" if plugin_token else "none")

        if not token:
            token = discover_token(search_dirs)
            if token:
                token_source = "credentials"

        instances = [
            InstanceSettings(
                id="default",
                label="Bay",
                endpoint=endpoint,
                access_token=token,
                default_profile=default_profile,
                default_ttl=default_ttl,
                source=source,
                token_source=token_source,
            )
        ]

    page_size = _as_int(config.get("page_size"), 20, minimum=5, maximum=200)

    return Settings(
        instances=tuple(instances),
        request_timeout=_as_float(
            config.get("request_timeout"), 20.0, minimum=3.0, maximum=120.0
        ),
        connect_timeout=_as_float(
            config.get("connect_timeout"), 5.0, minimum=1.0, maximum=30.0
        ),
        page_size=page_size,
        max_upload_mb=_as_int(config.get("max_upload_mb"), 32, minimum=1, maximum=256),
        max_text_kb=_as_int(config.get("max_text_kb"), 1024, minimum=16, maximum=8192),
        read_only=_as_bool(config.get("read_only"), False),
        default_locale=str(config.get("default_locale") or "zh-CN"),
        janitor_enabled=_as_bool(config.get("janitor_enabled"), False),
        janitor_interval=_as_int(
            config.get("janitor_interval"), 300, minimum=60, maximum=3600
        ),
        alert_umo=str(config.get("alert_umo") or "").strip(),
        alert_ttl_seconds=_as_int(
            config.get("alert_ttl_seconds"), 600, minimum=60, maximum=86400
        ),
        alert_idle_seconds=_as_int(
            config.get("alert_idle_seconds"), 1800, minimum=300, maximum=86400
        ),
        alert_cooldown_seconds=_as_int(
            config.get("alert_cooldown_seconds"), 21600, minimum=60, maximum=604800
        ),
        audit_max_mb=_as_int(config.get("audit_max_mb"), 5, minimum=1, maximum=100),
    )


def _present(values: Mapping[str, Any], key: str) -> bool:
    return key in values and values.get(key) not in (None, "")


def apply_overrides(
    base: Settings, overrides: Mapping[str, Any] | None
) -> Settings:
    """Apply panel-managed scalar overrides on top of a base settings object.

    Only known keys are consumed; unknown keys are ignored so an older or newer
    settings.json cannot break plugin startup.
    """
    values = dict(overrides or {})
    instances = list(base.instances) or [base.active]
    active_id = base.active.id
    changed_instance = False

    for index, instance in enumerate(instances):
        if instance.id != active_id:
            continue
        changes: dict[str, Any] = {}
        if "endpoint" in values:
            endpoint = str(values.get("endpoint") or "").strip()
            if endpoint:
                changes["endpoint"] = normalize_endpoint(endpoint)
                changes["source"] = "panel"
        if "default_profile" in values:
            profile = str(values.get("default_profile") or "").strip()
            if profile:
                changes["default_profile"] = profile
                changes["source"] = "panel"
        if _present(values, "default_ttl"):
            changes["default_ttl"] = _as_int(
                values.get("default_ttl"),
                instance.default_ttl,
                minimum=0,
                maximum=604800,
            )
            changes["source"] = "panel"
        if _as_bool(values.get("clear_access_token"), False):
            changes["access_token"] = ""
            changes["token_source"] = "panel"
            changes["source"] = "panel"
        else:
            token = str(values.get("access_token") or "").strip()
            if token:
                changes["access_token"] = token
                changes["token_source"] = "panel"
                changes["source"] = "panel"
        if changes:
            instances[index] = replace(instance, **changes)
            changed_instance = True

    scalar: dict[str, Any] = {}
    for key, current, minimum, maximum, kind in (
        ("request_timeout", base.request_timeout, 3.0, 120.0, "float"),
        ("connect_timeout", base.connect_timeout, 1.0, 30.0, "float"),
        ("page_size", base.page_size, 5, 200, "int"),
        ("max_text_kb", base.max_text_kb, 16, 8192, "int"),
        ("max_upload_mb", base.max_upload_mb, 1, 256, "int"),
        ("janitor_interval", base.janitor_interval, 60, 3600, "int"),
        ("alert_ttl_seconds", base.alert_ttl_seconds, 60, 86400, "int"),
        ("alert_idle_seconds", base.alert_idle_seconds, 300, 86400, "int"),
        ("alert_cooldown_seconds", base.alert_cooldown_seconds, 60, 604800, "int"),
        ("audit_max_mb", base.audit_max_mb, 1, 100, "int"),
    ):
        if not _present(values, key):
            continue
        if kind == "float":
            scalar[key] = _as_float(values.get(key), float(current), minimum=minimum, maximum=maximum)
        else:
            scalar[key] = _as_int(values.get(key), int(current), minimum=int(minimum), maximum=int(maximum))

    for key, current in (
        ("read_only", base.read_only),
        ("janitor_enabled", base.janitor_enabled),
    ):
        if key in values:
            scalar[key] = _as_bool(values.get(key), current)

    for key, current in (
        ("default_locale", base.default_locale),
        ("alert_umo", base.alert_umo),
    ):
        if key in values and values.get(key) is not None:
            text = str(values.get(key)).strip()
            if text or key == "alert_umo":
                scalar[key] = text

    if not changed_instance and not scalar:
        return base
    return replace(base, instances=tuple(instances), **scalar)

