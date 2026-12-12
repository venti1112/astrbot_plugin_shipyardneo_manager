"""Local sandbox ledger.

Bay sandboxes have no name or label field, so the manager keeps a best-effort
side table of aliases, tags, and notes. Bay stays authoritative: if a sandbox
disappears upstream, its ledger entry is dropped on the next observe.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REGISTRY_VERSION = 1
KEEP_MISSING_SECONDS = 7 * 24 * 3600


@dataclass(slots=True)
class LedgerEntry:
    """Operator-supplied metadata for one sandbox."""

    alias: str = ""
    tags: list[str] = field(default_factory=list)
    note: str = ""
    source: str = "unknown"
    created_by: str | None = None
    first_seen: float = 0.0
    updated_at: float = 0.0
    missing_since: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "alias": self.alias,
            "tags": list(self.tags),
            "note": self.note,
            "source": self.source,
            "created_by": self.created_by,
            "first_seen": self.first_seen,
            "updated_at": self.updated_at,
            "missing_since": self.missing_since,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "LedgerEntry":
        tags = raw.get("tags")
        return cls(
            alias=str(raw.get("alias") or ""),
            tags=[str(item) for item in tags] if isinstance(tags, list) else [],
            note=str(raw.get("note") or ""),
            source=str(raw.get("source") or "unknown"),
            created_by=raw.get("created_by"),
            first_seen=float(raw.get("first_seen") or 0.0),
            updated_at=float(raw.get("updated_at") or 0.0),
            missing_since=raw.get("missing_since"),
        )


class RegistryStore:
    """JSON-backed ledger with atomic writes and a process-local lock."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()
        self._entries: dict[str, LedgerEntry] | None = None

    @property
    def path(self) -> Path:
        """File backing this store."""
        return self._path

    async def _ensure_loaded(self) -> dict[str, LedgerEntry]:
        if self._entries is not None:
            return self._entries
        entries: dict[str, LedgerEntry] = {}
        if self._path.is_file():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                sandboxes = raw.get("sandboxes") if isinstance(raw, dict) else None
                if isinstance(sandboxes, dict):
                    for sandbox_id, item in sandboxes.items():
                        if isinstance(item, dict):
                            entries[str(sandbox_id)] = LedgerEntry.from_dict(item)
            except (OSError, ValueError):
                entries = {}
        self._entries = entries
        return entries

    async def _flush(self) -> None:
        entries = self._entries or {}
        payload = {
            "version": REGISTRY_VERSION,
            "updated_at": time.time(),
            "sandboxes": {key: value.to_dict() for key, value in entries.items()},
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    async def get(self, sandbox_id: str) -> LedgerEntry | None:
        """Return the ledger entry for a sandbox, if any."""
        entries = await self._ensure_loaded()
        return entries.get(sandbox_id)

    async def all(self) -> dict[str, LedgerEntry]:
        """Return a copy of the whole ledger."""
        entries = await self._ensure_loaded()
        return dict(entries)

    async def upsert(
        self,
        sandbox_id: str,
        *,
        alias: str | None = None,
        tags: list[str] | None = None,
        note: str | None = None,
        source: str | None = None,
        created_by: str | None = None,
    ) -> LedgerEntry:
        """Create or update a ledger entry."""
        async with self._lock:
            entries = await self._ensure_loaded()
            now = time.time()
            entry = entries.get(sandbox_id) or LedgerEntry(first_seen=now)
            if alias is not None:
                entry.alias = alias.strip()[:64]
            if tags is not None:
                entry.tags = [tag.strip()[:32] for tag in tags if tag.strip()][:12]
            if note is not None:
                entry.note = note.strip()[:500]
            if source is not None:
                entry.source = source
            if created_by is not None:
                entry.created_by = created_by
            entry.updated_at = now
            entry.missing_since = None
            entries[sandbox_id] = entry
            await self._flush()
            return entry

    async def remove(self, sandbox_id: str) -> None:
        """Drop an entry, used after a sandbox is deleted."""
        async with self._lock:
            entries = await self._ensure_loaded()
            if entries.pop(sandbox_id, None) is not None:
                await self._flush()

    async def observe(self, present_ids: set[str], *, known_sources: set[str] | None = None) -> None:
        """Record disappearances and prune entries missing for too long.

        Args:
            present_ids: Sandbox IDs returned by Bay in this observation.
            known_sources: When provided, only entries created by these sources are
                marked missing, so externally managed sandboxes are left alone.
        """
        async with self._lock:
            entries = await self._ensure_loaded()
            now = time.time()
            changed = False
            for sandbox_id, entry in list(entries.items()):
                if sandbox_id in present_ids:
                    if entry.missing_since is not None:
                        entry.missing_since = None
                        changed = True
                    continue
                if known_sources is not None and entry.source not in known_sources:
                    continue
                if entry.missing_since is None:
                    entry.missing_since = now
                    changed = True
                elif now - entry.missing_since > KEEP_MISSING_SECONDS:
                    entries.pop(sandbox_id, None)
                    changed = True
            if changed:
                await self._flush()

    async def search(self, query: str) -> set[str]:
        """Return sandbox IDs whose alias, tags, or note contain ``query``."""
        needle = query.strip().lower()
        if not needle:
            return set()
        entries = await self._ensure_loaded()
        hits: set[str] = set()
        for sandbox_id, entry in entries.items():
            haystack = " ".join([entry.alias, entry.note, *entry.tags, sandbox_id]).lower()
            if needle in haystack:
                hits.add(sandbox_id)
        return hits
