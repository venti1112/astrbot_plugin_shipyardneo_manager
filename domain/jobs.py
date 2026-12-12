"""In-process job runner for long Bay executions.

Bay executes synchronously (up to 300s for python/shell), which is longer than a
browser HTTP request should ever hold open. The console therefore submits a job,
gets an ID immediately, and polls until it finishes.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from ..core.errors import NeoError
from ..core.models import JobView

MAX_JOBS = 200
DEFAULT_TTL_SECONDS = 1800
DEFAULT_CONCURRENCY = 4


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class _Job:
    __slots__ = (
        "id",
        "kind",
        "sandbox_id",
        "instance_id",
        "status",
        "created_at",
        "created_monotonic",
        "finished_at",
        "duration_ms",
        "result",
        "error",
        "task",
    )

    def __init__(self, job_id: str, kind: str, sandbox_id: str, instance_id: str = "") -> None:
        self.id = job_id
        self.kind = kind
        self.sandbox_id = sandbox_id
        self.instance_id = instance_id
        self.status = "pending"
        self.created_at = _now_iso()
        self.created_monotonic = time.time()
        self.finished_at: str | None = None
        self.duration_ms: int | None = None
        self.result: dict[str, Any] | None = None
        self.error: dict[str, Any] | None = None
        self.task: asyncio.Task[None] | None = None

    def view(self) -> JobView:
        return JobView(
            id=self.id,
            kind=self.kind,
            sandbox_id=self.sandbox_id,
            instance_id=self.instance_id,
            status=self.status,
            created_at=self.created_at,
            finished_at=self.finished_at,
            duration_ms=self.duration_ms,
            result=self.result,
            error=self.error,
        )


class JobManager:
    """Bounded, self-expiring registry of background executions."""

    def __init__(
        self,
        *,
        concurrency: int = DEFAULT_CONCURRENCY,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        logger: Any = None,
    ) -> None:
        self._jobs: dict[str, _Job] = {}
        self._semaphore = asyncio.Semaphore(max(1, concurrency))
        self._ttl = max(60, ttl_seconds)
        self._logger = logger

    async def submit(
        self,
        kind: str,
        sandbox_id: str,
        runner: Callable[[], Awaitable[dict[str, Any]]],
        *,
        instance_id: str = "",
    ) -> JobView:
        """Start a background execution and return its initial view."""
        self._prune()
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        job = _Job(job_id, kind, sandbox_id, instance_id)
        self._jobs[job_id] = job
        job.task = asyncio.create_task(self._run(job, runner), name=f"neo-{job_id}")
        return job.view()

    async def _run(self, job: _Job, runner: Callable[[], Awaitable[dict[str, Any]]]) -> None:
        async with self._semaphore:
            job.status = "running"
            started = time.perf_counter()
            try:
                job.result = await runner()
                job.status = "succeeded"
            except NeoError as exc:
                job.error = exc.to_dict()
                job.status = "failed"
            except asyncio.CancelledError:
                job.status = "cancelled"
                raise
            except Exception as exc:  # pragma: no cover - defensive
                job.error = {
                    "code": "internal_error",
                    "message": f"{type(exc).__name__}: {exc}",
                }
                job.status = "failed"
                if self._logger is not None:
                    self._logger.error("Job %s crashed", job.id, exc_info=True)
            finally:
                job.duration_ms = int((time.perf_counter() - started) * 1000)
                job.finished_at = _now_iso()

    def get(self, job_id: str) -> JobView:
        """Return a job view or raise ``job_not_found``."""
        job = self._jobs.get(job_id)
        if job is None:
            raise NeoError("job_not_found", f"Unknown job: {job_id}")
        return job.view()

    def list(self, limit: int = 20) -> list[JobView]:
        """Return the newest jobs first."""
        jobs = sorted(self._jobs.values(), key=lambda item: item.created_monotonic, reverse=True)
        return [job.view() for job in jobs[:limit]]

    def running_count(self) -> int:
        """Number of jobs that have not finished yet."""
        return sum(1 for job in self._jobs.values() if job.status in {"pending", "running"})

    async def aclose(self) -> None:
        """Cancel every unfinished job; used on plugin unload."""
        tasks = [job.task for job in self._jobs.values() if job.task and not job.task.done()]
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self._jobs.clear()

    def _prune(self) -> None:
        now = time.time()
        stale = [
            key
            for key, job in self._jobs.items()
            if job.status in {"succeeded", "failed", "cancelled"}
            and job.finished_at is not None
            and now - job.created_monotonic > self._ttl
        ]
        for key in stale:
            self._jobs.pop(key, None)
        if len(self._jobs) > MAX_JOBS:
            finished = sorted(
                (job for job in self._jobs.values() if job.finished_at),
                key=lambda item: item.created_monotonic,
            )
            for job in finished[: len(self._jobs) - MAX_JOBS]:
                self._jobs.pop(job.id, None)
