"""Server-sent events for the console.

Two cheap sources, no extra polling of Bay:
- the in-process job registry (status transitions only);
- the append-only audit log (new lines only).

The stream primes itself first, so reconnects do not replay history.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from ...core.models import JobView
from ...domain.audit import AuditLog
from ...domain.jobs import JobManager

DEFAULT_INTERVAL = 1.0
AUDIT_SCAN = 50


def _audit_key(event: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(event.get("ts") or ""),
        str(event.get("action") or ""),
        str(event.get("target") or ""),
    )


def _job_payload(view: JobView) -> dict[str, Any]:
    return {
        "id": view.id,
        "kind": view.kind,
        "sandbox_id": view.sandbox_id,
        "status": view.status,
        "created_at": view.created_at,
        "finished_at": view.finished_at,
        "duration_ms": view.duration_ms,
        "result": view.result,
        "error": view.error,
    }


async def event_stream(
    jobs: JobManager,
    audit: AuditLog,
    *,
    sandbox_id: str | None = None,
    instance_id: str | None = None,
    interval: float = DEFAULT_INTERVAL,
) -> AsyncIterator[str]:
    """Yield ``data:`` frames with batched job/audit changes."""
    seen_jobs: dict[str, str] = {}
    seen_audit: set[tuple[str, str, str]] = set()

    for view in jobs.list(50):
        seen_jobs[view.id] = view.status
    for event in await audit.tail(limit=AUDIT_SCAN):
        seen_audit.add(_audit_key(event))

    while True:
        batch: list[dict[str, Any]] = []

        for view in jobs.list(50):
            if sandbox_id and view.sandbox_id != sandbox_id:
                continue
            if instance_id and view.instance_id and view.instance_id != instance_id:
                continue
            if seen_jobs.get(view.id) == view.status:
                continue
            seen_jobs[view.id] = view.status
            batch.append({"type": "job", "job": _job_payload(view)})

        for event in await audit.tail(limit=AUDIT_SCAN):
            if instance_id and event.get("instance") and event["instance"] != instance_id:
                continue
            key = _audit_key(event)
            if key in seen_audit:
                continue
            seen_audit.add(key)
            batch.append({"type": "audit", "event": event})

        if seen_audit and len(seen_audit) > AUDIT_SCAN * 4:
            seen_audit = {
                _audit_key(event) for event in await audit.tail(limit=AUDIT_SCAN)
            }

        if batch:
            yield f"data: {json.dumps({'events': batch}, ensure_ascii=False)}\n\n"
        else:
            yield ": keepalive\n\n"
        await asyncio.sleep(interval)
