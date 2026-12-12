"""Python and shell execution submitted as background jobs."""

from __future__ import annotations

from typing import Any, Mapping

from ..core.errors import NeoError
from ..core.gateway import BayGateway
from ..core.models import JobView
from .jobs import JobManager

MAX_OUTPUT_CHARS = 32_000
DEFAULT_TIMEOUT = 30
MAX_TIMEOUT = 300
CONSOLE_ORIGIN = "manager:console"


def _tag_description(description: str | None) -> str:
    """Prefix console submissions so history can tell them from Agent calls."""
    text = (description or "").strip()
    return f"{CONSOLE_ORIGIN} {text}".strip()


def _clip(text: str) -> tuple[str, bool]:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text, False
    return text[:MAX_OUTPUT_CHARS], True


def _normalize_python(payload: Mapping[str, Any]) -> dict[str, Any]:
    output, clipped = _clip(str(payload.get("output") or ""))
    data = payload.get("data") if isinstance(payload.get("data"), Mapping) else {}
    rich = data.get("output") if isinstance(data.get("output"), Mapping) else {}
    images = rich.get("images") if isinstance(rich.get("images"), list) else []
    return {
        "success": bool(payload.get("success")),
        "output": output,
        "truncated": clipped,
        "error": str(payload.get("error") or ""),
        "execution_id": payload.get("execution_id"),
        "execution_time_ms": payload.get("execution_time_ms"),
        "images": len(images),
        "code": payload.get("code"),
    }


def _normalize_shell(payload: Mapping[str, Any]) -> dict[str, Any]:
    output, clipped = _clip(str(payload.get("output") or ""))
    return {
        "success": bool(payload.get("success")),
        "output": output,
        "truncated": clipped,
        "error": str(payload.get("error") or ""),
        "exit_code": payload.get("exit_code"),
        "execution_id": payload.get("execution_id"),
        "execution_time_ms": payload.get("execution_time_ms"),
        "command": payload.get("command"),
    }


class ExecutionService:
    """Validate execution requests, then hand them to the job runner."""

    def __init__(self, gateway: BayGateway, jobs: JobManager, *, instance_id: str = "") -> None:
        self._gateway = gateway
        self._jobs = jobs
        self._instance_id = instance_id

    @staticmethod
    def _timeout(value: int | None) -> int:
        if value is None:
            return DEFAULT_TIMEOUT
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            raise NeoError("validation_error", "timeout must be an integer") from None
        if parsed < 1 or parsed > MAX_TIMEOUT:
            raise NeoError(
                "validation_error",
                f"timeout must be between 1 and {MAX_TIMEOUT}",
            )
        return parsed

    async def run_python(
        self,
        sandbox_id: str,
        *,
        code: str,
        timeout: int | None = None,
        description: str | None = None,
        tags: str | None = None,
    ) -> JobView:
        """Submit Python code for execution."""
        source = (code or "").strip()
        if not source:
            raise NeoError("validation_error", "Python code is required")
        resolved_timeout = self._timeout(timeout)

        async def runner() -> dict[str, Any]:
            payload = await self._gateway.python_exec(
                sandbox_id,
                source,
                timeout=resolved_timeout,
                description=_tag_description(description),
                tags=tags,
            )
            return _normalize_python(payload)

        return await self._jobs.submit(
            "python", sandbox_id, runner, instance_id=self._instance_id
        )

    async def run_shell(
        self,
        sandbox_id: str,
        *,
        command: str,
        timeout: int | None = None,
        cwd: str | None = None,
        description: str | None = None,
        tags: str | None = None,
    ) -> JobView:
        """Submit a shell command for execution."""
        source = (command or "").strip()
        if not source:
            raise NeoError("validation_error", "Shell command is required")
        resolved_timeout = self._timeout(timeout)

        async def runner() -> dict[str, Any]:
            payload = await self._gateway.shell_exec(
                sandbox_id,
                source,
                timeout=resolved_timeout,
                cwd=cwd,
                description=_tag_description(description),
                tags=tags,
            )
            return _normalize_shell(payload)

        return await self._jobs.submit(
            "shell", sandbox_id, runner, instance_id=self._instance_id
        )
