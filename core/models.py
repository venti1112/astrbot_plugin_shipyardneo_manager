"""Plain dataclasses shared by services and adapters.

They decouple the JSON contract from Bay/SDK models.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def seconds_until(value: str | None) -> int | None:
    """Return seconds from now until an ISO-8601 timestamp, or ``None``."""
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int((moment - datetime.now(timezone.utc)).total_seconds())


@dataclass(slots=True)
class ContainerView:
    """Runtime container inside a sandbox session."""

    name: str
    runtime_type: str
    status: str
    capabilities: list[str] = field(default_factory=list)
    version: str | None = None
    healthy: bool | None = None


@dataclass(slots=True)
class SandboxView:
    """A sandbox plus optional local ledger enrichment."""

    id: str
    status: str
    profile: str
    cargo_id: str | None = None
    capabilities: list[str] = field(default_factory=list)
    created_at: str | None = None
    expires_at: str | None = None
    idle_expires_at: str | None = None
    containers: list[ContainerView] | None = None
    alias: str = ""
    tags: list[str] = field(default_factory=list)
    note: str = ""
    source: str = "unknown"


@dataclass(slots=True)
class FileEntry:
    """One directory entry inside ``/workspace``."""

    name: str
    path: str
    type: str
    size: int = 0


@dataclass(slots=True)
class FileContent:
    """Text content plus an optimistic-concurrency tag."""

    path: str
    content: str
    size: int
    etag: str
    truncated: bool = False


@dataclass(slots=True)
class JobView:
    """Background execution submitted to a sandbox."""

    id: str
    kind: str
    sandbox_id: str
    instance_id: str = ""
    status: str = "pending"
    created_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None


@dataclass(slots=True)
class CargoView:
    """Persistent workspace volume."""

    id: str
    managed: bool = False
    managed_by_sandbox_id: str | None = None
    backend: str = ""
    size_limit_mb: int | None = None
    created_at: str | None = None
    last_accessed_at: str | None = None


@dataclass(slots=True)
class ProfileView:
    """Sandbox runtime template."""

    id: str
    image: str = ""
    capabilities: list[str] = field(default_factory=list)
    resources: dict[str, Any] = field(default_factory=dict)
    idle_timeout: int | None = None
    description: str | None = None
    containers: list[dict[str, Any]] | None = None


@dataclass(slots=True)
class GcStatusView:
    """Garbage collector state reported by Bay."""

    enabled: bool = False
    is_running: bool = False
    instance_id: str | None = None
    interval_seconds: int | None = None
    tasks: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class HistoryEntryView:
    """A recorded python/shell execution."""

    id: str
    exec_type: str = ""
    success: bool = False
    duration_ms: int | None = None
    description: str | None = None
    tags: str | None = None
    notes: str | None = None
    created_at: str | None = None
    session_id: str | None = None
    source: str = ""
    output: str = ""
    error: str = ""
    code: str = ""


@dataclass(slots=True)
class OverviewView:
    """Aggregated dashboard landing data."""

    generated_at: str
    instance: dict[str, Any]
    health: dict[str, Any]
    counts: dict[str, int] = field(default_factory=dict)
    total: int = 0
    expiring_soon: list[SandboxView] = field(default_factory=list)
    gc: GcStatusView | None = None
    recent_jobs: list[JobView] = field(default_factory=list)
