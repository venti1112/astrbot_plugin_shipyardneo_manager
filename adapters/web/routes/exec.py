"""Execution, job polling, and history routes."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import json_response

from ....core.errors import NeoError
from ..guards import GuardMixin, api_handler, validate_id
from ..presenters import dump, job as job_payload


class ExecRoutes(GuardMixin):
    """Submit python/shell jobs, poll them, and annotate history."""

    @api_handler
    async def run_python(self) -> Any:
        """Submit Python code as a background job."""
        self.require_write()
        body = await self.body()
        sandbox_id = validate_id(str(body.get("sandbox_id") or ""), kind="sandbox")
        view = await self.app.executions.run_python(
            sandbox_id,
            code=str(body.get("code") or ""),
            timeout=body.get("timeout"),
            description=str(body.get("description") or "") or None,
            tags=str(body.get("tags") or "") or None,
        )
        return json_response(job_payload(view), status_code=202)

    @api_handler
    async def run_shell(self) -> Any:
        """Submit a shell command as a background job."""
        self.require_write()
        body = await self.body()
        sandbox_id = validate_id(str(body.get("sandbox_id") or ""), kind="sandbox")
        view = await self.app.executions.run_shell(
            sandbox_id,
            command=str(body.get("command") or ""),
            timeout=body.get("timeout"),
            cwd=str(body.get("cwd") or "") or None,
            description=str(body.get("description") or "") or None,
            tags=str(body.get("tags") or "") or None,
        )
        return json_response(job_payload(view), status_code=202)

    @api_handler
    async def get_job(self, job_id: str) -> Any:
        """Poll one job."""
        view = self.app.jobs.get(validate_id(job_id, kind="job"))
        return json_response(job_payload(view))

    @api_handler
    async def list_jobs(self) -> Any:
        """List recent jobs, newest first."""
        limit = self.query_int("limit", 10, minimum=1, maximum=50)
        return json_response({"items": [job_payload(item) for item in self.app.jobs.list(limit)]})

    @api_handler
    async def list_history(self) -> Any:
        """List execution history for a sandbox."""
        sandbox_id = validate_id(self.query_str("sandbox_id"), kind="sandbox")
        exec_type = self.query_str("exec_type")
        if exec_type and exec_type not in {"python", "shell"}:
            raise NeoError("validation_error", "exec_type must be python or shell")
        source = self.query_str("source")
        if source and source not in {"agent", "manager", "chat"}:
            raise NeoError("validation_error", "source must be agent, manager, or chat")
        success_only = (self.query_str("success_only") or "").lower() in {"1", "true", "yes"}
        entries, total = await self.app.history.list(
            sandbox_id,
            exec_type=exec_type,
            success_only=success_only,
            limit=self.query_int("limit", 50, minimum=1, maximum=500),
            offset=self.query_int("offset", 0, minimum=0, maximum=100000),
            tags=self.query_str("tags"),
            source=source,
            session_id=self.query_str("session_id"),
        )
        return json_response(
            {"entries": [self._entry(item) for item in entries], "total": total}
        )

    @api_handler
    async def get_history_entry(self, sid: str, eid: str) -> Any:
        """Return one execution record."""
        entry = await self.app.history.get(
            validate_id(sid, kind="sandbox"), validate_id(eid, kind="execution")
        )
        return json_response(self._entry(entry))

    @api_handler
    async def annotate_history(self, sid: str, eid: str) -> Any:
        """Attach description, tags, or notes to an execution record."""
        self.require_write()
        body = await self.body()
        entry = await self.app.history.annotate(
            validate_id(sid, kind="sandbox"),
            validate_id(eid, kind="execution"),
            description=body.get("description"),
            tags=body.get("tags"),
            notes=body.get("notes"),
        )
        return json_response(self._entry(entry))

    @staticmethod
    def _entry(entry) -> dict[str, Any]:
        return dump(entry)
