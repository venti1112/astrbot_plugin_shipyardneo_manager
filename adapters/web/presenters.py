"""Dataclass -> JSON conversion and UI-facing field enrichment."""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from typing import Any

from ...core.models import (
    GcStatusView,
    JobView,
    OverviewView,
    SandboxView,
    seconds_until,
)


def dump(value: Any) -> Any:
    """Recursively convert dataclasses and containers into JSON-safe values."""
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: dump(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, dict):
        return {str(key): dump(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [dump(item) for item in value]
    return value


def sandbox(view: SandboxView) -> dict[str, Any]:
    """Serialize a sandbox and add countdowns used by the console."""
    payload = dump(view)
    payload["expires_in"] = seconds_until(view.expires_at)
    payload["idle_in"] = seconds_until(view.idle_expires_at)
    return payload


def job(view: JobView) -> dict[str, Any]:
    """Serialize a job."""
    return dump(view)


def gc_status(view: GcStatusView | None) -> dict[str, Any] | None:
    """Serialize GC state."""
    return dump(view) if view is not None else None


def overview(view: OverviewView) -> dict[str, Any]:
    """Serialize the landing page payload."""
    payload = dump(view)
    payload["expiring_soon"] = [sandbox(item) for item in view.expiring_soon]
    return payload
