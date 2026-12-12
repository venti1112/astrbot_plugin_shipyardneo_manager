"""Panel-managed settings and instance overrides persisted to ``settings.json``."""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping

from .config import (
    DEFAULT_PROFILE,
    DEFAULT_TTL,
    InstanceSettings,
    Settings,
    apply_overrides,
    normalize_endpoint,
)

VERSION = 1
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _now() -> float:
    return time.time()


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def _clean_id(value: Any) -> str:
    candidate = _text(value)
    return candidate if _ID_RE.match(candidate) else ""


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", value).strip("-")
    return cleaned[:64] or uuid.uuid4().hex[:8]


def _ttl(value: Any, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(0, min(604800, parsed))


def _instance_key(instance: InstanceSettings) -> tuple[str, str]:
    return normalize_endpoint(instance.endpoint), instance.access_token


def _merge_configs(*groups: Any) -> tuple[dict[str, Any], ...]:
    merged: dict[str, dict[str, Any]] = {}
    for group in groups:
        if not isinstance(group, (list, tuple)):
            continue
        for item in group:
            if not isinstance(item, Mapping):
                continue
            config_id = _text(item.get("id"))
            if not config_id:
                continue
            merged[config_id] = {
                "id": config_id,
                "name": _text(item.get("name"), config_id),
            }
    return tuple(merged.values())


def merge_instances(
    base: Settings,
    managed: list[Mapping[str, Any]],
    discovered: list[Mapping[str, Any]],
) -> tuple[InstanceSettings, ...]:
    """Build the effective instance list, deduplicated by endpoint + token.

    Managed entries win over discovered ones; discovered entries win over the
    base fallback. Configuration tags from duplicates are merged so the UI can
    still show which AstrBot profiles share one Bay instance.
    """
    discovered_by_id = {
        _text(item.get("id")): item for item in discovered if _text(item.get("id"))
    }
    ordered: list[InstanceSettings] = []

    for item in managed:
        if not isinstance(item, Mapping):
            continue
        base_id = _text(item.get("base_id"))
        default_profile = _text(item.get("default_profile"), DEFAULT_PROFILE)
        default_ttl = _ttl(item.get("default_ttl"), DEFAULT_TTL)
        if base_id:
            source = discovered_by_id.get(base_id)
            if source is None:
                continue
            ordered.append(
                InstanceSettings(
                    id=base_id,
                    label=_text(item.get("label"), _text(source.get("label"), base_id)),
                    endpoint=normalize_endpoint(_text(source.get("endpoint"))),
                    access_token=_text(source.get("access_token")),
                    default_profile=_text(item.get("default_profile"), _text(source.get("default_profile"), default_profile)),
                    default_ttl=_ttl(item.get("default_ttl"), _ttl(source.get("default_ttl"), default_ttl)),
                    source="panel",
                    token_source="astrbot",
                    configs=_merge_configs(source.get("configs")),
                )
            )
            continue
        endpoint = normalize_endpoint(_text(item.get("endpoint")))
        ordered.append(
            InstanceSettings(
                id=_clean_id(item.get("id")) or f"inst-{uuid.uuid4().hex[:8]}",
                label=_text(item.get("label"), endpoint),
                endpoint=endpoint,
                access_token=_text(item.get("access_token")),
                default_profile=default_profile,
                default_ttl=default_ttl,
                source="panel",
                token_source="panel",
            )
        )

    for item in discovered:
        if not isinstance(item, Mapping):
            continue
        endpoint = normalize_endpoint(_text(item.get("endpoint")))
        ordered.append(
            InstanceSettings(
                id=_clean_id(item.get("id")) or f"astrbot-{uuid.uuid4().hex[:8]}",
                label=_text(item.get("label"), endpoint),
                endpoint=endpoint,
                access_token=_text(item.get("access_token")),
                default_profile=_text(item.get("default_profile"), DEFAULT_PROFILE),
                default_ttl=_ttl(item.get("default_ttl"), DEFAULT_TTL),
                source="astrbot",
                token_source="astrbot",
                configs=_merge_configs(item.get("configs")),
            )
        )

    for instance in base.instances or (base.active,):
        if (
            ordered
            and not instance.access_token
            and instance.source in {"default", "astrbot"}
        ):
            continue
        ordered.append(instance)

    result: list[InstanceSettings] = []
    index_by_key: dict[tuple[str, str], int] = {}
    used_ids: dict[str, tuple[str, str]] = {}
    for instance in ordered:
        key = _instance_key(instance)
        if key in index_by_key:
            index = index_by_key[key]
            existing = result[index]
            result[index] = replace(
                existing,
                configs=_merge_configs(existing.configs, instance.configs),
            )
            continue
        if instance.id in used_ids and used_ids[instance.id] != key:
            instance = replace(instance, id=f"{instance.id[:50]}-{uuid.uuid4().hex[:6]}")
        used_ids[instance.id] = key
        index_by_key[key] = len(result)
        result.append(instance)
    return tuple(result)


class SettingsStore:
    """Read, persist, and apply the panel overlay."""

    def __init__(self, path: Path, base: Settings) -> None:
        self.path = path
        self._base = base
        self._data = self._read()

    @property
    def base(self) -> Settings:
        return self._base

    @property
    def values(self) -> dict[str, Any]:
        values = self._data.get("values")
        return dict(values) if isinstance(values, Mapping) else {}

    @property
    def managed_instances(self) -> list[dict[str, Any]]:
        items = self._data.get("instances")
        return [dict(item) for item in items if isinstance(item, Mapping)] if isinstance(items, list) else []

    @property
    def active_instance(self) -> str:
        return _clean_id(self._data.get("active_instance"))

    def effective(self, discovered: list[Mapping[str, Any]] | None = None) -> Settings:
        """Return settings with overrides, managed and discovered instances."""
        instances = merge_instances(self._base, self.managed_instances, discovered or [])
        base = replace(
            self._base,
            instances=instances or self._base.instances,
            default_instance=self.active_instance or self._base.default_instance,
        )
        return apply_overrides(base, self.values)

    def save_values(self, values: Mapping[str, Any]) -> Settings:
        """Replace the scalar overlay (known keys only) and return new settings."""
        clean = {
            str(key): value
            for key, value in values.items()
            if key != "instances" and value is not None
        }
        data = dict(self._data)
        data["values"] = clean
        data["version"] = VERSION
        data["updated_at"] = _now()
        self._data = data
        self._write()
        return self._base

    def upsert_instance(self, payload: Mapping[str, Any]) -> tuple[Settings, dict[str, Any]]:
        """Add or update a managed instance or override."""
        items = self.managed_instances
        instance_id = _clean_id(payload.get("id"))
        base_id = _text(payload.get("base_id"))
        if base_id:
            instance_id = instance_id or f"ovr-{_slug(base_id)[:40]}"
            for item in items:
                if _text(item.get("base_id")) == base_id:
                    instance_id = _clean_id(item.get("id")) or instance_id
                    break
        if not instance_id:
            instance_id = f"inst-{uuid.uuid4().hex[:8]}"

        entry: dict[str, Any] = {"id": instance_id}
        if base_id:
            entry["base_id"] = base_id
            entry["label"] = _text(payload.get("label"))
            entry["default_profile"] = _text(payload.get("default_profile"))
            entry["default_ttl"] = (
                None
                if payload.get("default_ttl") in (None, "")
                else _ttl(payload.get("default_ttl"), DEFAULT_TTL)
            )
        else:
            endpoint = normalize_endpoint(_text(payload.get("endpoint")))
            entry["label"] = _text(payload.get("label"), endpoint)
            entry["endpoint"] = endpoint
            entry["default_profile"] = _text(payload.get("default_profile"), DEFAULT_PROFILE)
            entry["default_ttl"] = _ttl(payload.get("default_ttl"), DEFAULT_TTL)
            token = _text(payload.get("access_token"))
            if token:
                entry["access_token"] = token
            elif "access_token" in payload and payload.get("access_token") == "":
                entry["access_token"] = ""

        replaced = False
        for index, item in enumerate(items):
            if _clean_id(item.get("id")) == instance_id:
                existing = dict(item)
                if not base_id:
                    # A blank token on edit keeps the stored one.
                    if "access_token" not in entry and existing.get("access_token"):
                        entry["access_token"] = existing["access_token"]
                existing.update(entry)
                items[index] = existing
                replaced = True
                break
        if not replaced:
            items.append(entry)

        data = dict(self._data)
        data["instances"] = items
        data["version"] = VERSION
        data["updated_at"] = _now()
        self._data = data
        self._write()
        return self._base, entry

    def delete_instance(self, instance_id: str) -> bool:
        target = _clean_id(instance_id)
        items = [item for item in self.managed_instances if _clean_id(item.get("id")) != target]
        changed = len(items) != len(self.managed_instances)
        if not changed:
            return False
        data = dict(self._data)
        data["instances"] = items
        if _clean_id(data.get("active_instance")) == target:
            data.pop("active_instance", None)
        data["version"] = VERSION
        data["updated_at"] = _now()
        self._data = data
        self._write()
        return True

    def set_active(self, instance_id: str) -> None:
        target = _clean_id(instance_id)
        data = dict(self._data)
        if target:
            data["active_instance"] = target
        else:
            data.pop("active_instance", None)
        data["version"] = VERSION
        data["updated_at"] = _now()
        self._data = data
        self._write()

    def clear(self) -> Settings:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass
        self._data = {}
        return self._base

    def override_keys(self) -> list[str]:
        keys = sorted(self.values)
        if self.managed_instances:
            keys.append("instances")
        if self.active_instance:
            keys.append("active_instance")
        return keys

    def _read(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {}
        try:
            parsed = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)
