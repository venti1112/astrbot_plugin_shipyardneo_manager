"""Append-only JSONL audit log, rotated by size."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.context import current_instance

MAX_DETAIL_CHARS = 500


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _shrink(value: Any) -> Any:
    if isinstance(value, str):
        return value[:MAX_DETAIL_CHARS]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(key): _shrink(item) for key, item in list(value.items())[:10]}
    if isinstance(value, (list, tuple)):
        return [_shrink(item) for item in list(value)[:10]]
    return str(value)[:MAX_DETAIL_CHARS]


class AuditLog:
    """Size-bounded JSONL writer plus a tail reader for the console."""

    def __init__(self, path: Path, *, max_bytes: int = 5 * 1024 * 1024, backups: int = 3) -> None:
        self._path = path
        self._max_bytes = max(64 * 1024, max_bytes)
        self._backups = max(1, backups)
        self._lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        """File backing this log."""
        return self._path

    async def record(
        self,
        action: str,
        target: str,
        *,
        actor: str = "system",
        result: str = "ok",
        detail: dict[str, Any] | None = None,
        code: str | None = None,
        instance: str | None = None,
    ) -> None:
        """Append one event; failures never propagate to the caller."""
        event = {
            "ts": _now_iso(),
            "actor": actor or "system",
            "action": action,
            "target": target,
            "result": result,
            "instance": instance or current_instance.get() or "",
        }
        if code:
            event["code"] = code
        if detail:
            event["detail"] = _shrink(detail)
        line = json.dumps(event, ensure_ascii=False)
        async with self._lock:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._rotate_if_needed(len(line.encode("utf-8")) + 1)
                with self._path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            except OSError:
                return None

    def _rotate_if_needed(self, incoming: int) -> None:
        try:
            size = self._path.stat().st_size
        except OSError:
            return
        if size + incoming <= self._max_bytes:
            return
        for index in range(self._backups - 1, 0, -1):
            source = self._path.with_suffix(f".jsonl.{index}")
            if source.exists():
                os.replace(source, self._path.with_suffix(f".jsonl.{index + 1}"))
        os.replace(self._path, self._path.with_suffix(".jsonl.1"))

    async def tail(
        self,
        *,
        limit: int = 50,
        action: str | None = None,
        actor: str | None = None,
        text: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return the newest events first, optionally filtered."""
        events = await asyncio.to_thread(self._read_events)
        needle = (text or "").strip().lower()
        selected: list[dict[str, Any]] = []
        for event in reversed(events):
            if action and event.get("action") != action:
                continue
            if actor and event.get("actor") != actor:
                continue
            if needle and needle not in json.dumps(event, ensure_ascii=False).lower():
                continue
            selected.append(event)
            if len(selected) >= limit:
                break
        return selected

    def _read_events(self) -> list[dict[str, Any]]:
        if not self._path.is_file():
            return []
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        events: list[dict[str, Any]] = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                events.append(parsed)
        return events

    async def actions(self) -> list[str]:
        """Return the distinct actions present in the log."""
        events = await asyncio.to_thread(self._read_events)
        return sorted({str(event.get("action")) for event in events if event.get("action")})
