"""Browser execution helpers."""

from __future__ import annotations

import base64
import uuid
from typing import Any, Mapping

from ..core.errors import NeoError
from ..core.gateway import BayGateway
from ..core.models import JobView
from .executions import MAX_TIMEOUT, _clip, _tag_description
from .jobs import JobManager

DEFAULT_TIMEOUT = 60
DEFAULT_BATCH_TIMEOUT = 120
MAX_SCREENSHOT_BYTES = 12 * 1024 * 1024


def _normalize(payload: Mapping[str, Any]) -> dict[str, Any]:
    output, clipped = _clip(str(payload.get("output") or ""))
    return {
        "success": bool(payload.get("success")),
        "output": output,
        "truncated": clipped,
        "error": str(payload.get("error") or ""),
        "exit_code": payload.get("exit_code"),
        "execution_id": payload.get("execution_id"),
        "execution_time_ms": payload.get("execution_time_ms"),
    }


def _normalize_batch(payload: Mapping[str, Any]) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    for item in payload.get("results") or []:
        if not isinstance(item, Mapping):
            continue
        steps.append(
            {
                "cmd": str(item.get("cmd") or ""),
                "stdout": str(item.get("stdout") or ""),
                "stderr": str(item.get("stderr") or ""),
                "exit_code": item.get("exit_code"),
                "duration_ms": item.get("duration_ms"),
                "step_index": item.get("step_index"),
            }
        )

    lines: list[str] = []
    for step in steps:
        lines.append(f"$ {step['cmd']}")
        if step["stdout"]:
            lines.append(step["stdout"].rstrip())
        if step["stderr"]:
            lines.append(f"[stderr] {step['stderr'].rstrip()}")
        lines.append("")
    output, clipped = _clip("\n".join(lines).strip())
    return {
        "success": bool(payload.get("success")),
        "output": output,
        "truncated": clipped,
        "error": "",
        "execution_id": payload.get("execution_id"),
        "execution_time_ms": payload.get("execution_time_ms"),
        "total_steps": payload.get("total_steps", len(steps)),
        "completed_steps": payload.get("completed_steps", len(steps)),
        "steps": steps,
    }


class BrowserService:
    """Validate browser commands and run them as jobs."""

    def __init__(self, gateway: BayGateway, jobs: JobManager, *, instance_id: str = "") -> None:
        self._gateway = gateway
        self._jobs = jobs
        self._instance_id = instance_id

    @staticmethod
    def _timeout(value: int | None, default: int) -> int:
        if value is None:
            return default
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            raise NeoError("validation_error", "timeout must be an integer") from None
        if parsed < 1 or parsed > MAX_TIMEOUT:
            raise NeoError("validation_error", f"timeout must be between 1 and {MAX_TIMEOUT}")
        return parsed

    async def _ensure_browser(self, sandbox_id: str) -> None:
        """Reject early when the selected profile has no browser component."""
        payload = await self._gateway.get_sandbox(sandbox_id)
        capabilities = payload.get("capabilities") if isinstance(payload, Mapping) else None
        if isinstance(capabilities, list) and "browser" not in capabilities:
            raise NeoError(
                "capability_not_supported",
                "Browser commands require a profile with the browser capability (for example browser-python)",
                params={
                    "capability": "browser",
                    "available": ", ".join(str(item) for item in capabilities) or "-",
                },
            )

    async def run(
        self,
        sandbox_id: str,
        *,
        cmd: str,
        timeout: int | None = None,
        description: str | None = None,
        tags: str | None = None,
    ) -> JobView:
        """Submit one browser command."""
        command = (cmd or "").strip()
        if not command:
            raise NeoError("validation_error", "Browser command is required")
        resolved_timeout = self._timeout(timeout, DEFAULT_TIMEOUT)
        tagged = _tag_description(description)
        await self._ensure_browser(sandbox_id)

        async def runner() -> dict[str, Any]:
            payload = await self._gateway.browser_exec(
                sandbox_id,
                command,
                timeout=resolved_timeout,
                description=tagged,
                tags=tags,
            )
            return _normalize(payload)

        return await self._jobs.submit(
            "browser", sandbox_id, runner, instance_id=self._instance_id
        )

    async def screenshot(
        self,
        sandbox_id: str,
        *,
        full_page: bool = False,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Capture a screenshot and return it as an inline data URL."""
        await self._ensure_browser(sandbox_id)
        resolved_timeout = self._timeout(timeout, 30)
        filename = f"screenshot-{uuid.uuid4().hex[:8]}.png"
        flag = "--full " if full_page else ""
        payload = await self._gateway.browser_exec(
            sandbox_id,
            f"screenshot {flag}/workspace/{filename}",
            timeout=resolved_timeout,
            description=_tag_description("screenshot"),
        )
        if not payload.get("success"):
            detail = str(payload.get("error") or payload.get("output") or "Browser screenshot failed")
            raise NeoError("ship_error", detail)
        try:
            content, downloaded_name = await self._gateway.download_file(
                sandbox_id, filename
            )
        finally:
            try:
                await self._gateway.delete_file(sandbox_id, filename)
            except Exception:
                pass
        if len(content) > MAX_SCREENSHOT_BYTES:
            raise NeoError(
                "too_large",
                f"Screenshot is {len(content)} bytes, above the {MAX_SCREENSHOT_BYTES} byte limit",
            )
        return {
            "sandbox_id": sandbox_id,
            "filename": downloaded_name or filename,
            "content_type": "image/png",
            "size": len(content),
            "data_url": f"data:image/png;base64,{base64.b64encode(content).decode('ascii')}",
        }

    async def run_batch(
        self,
        sandbox_id: str,
        *,
        commands: list[str],
        timeout: int | None = None,
        stop_on_error: bool = True,
        description: str | None = None,
        tags: str | None = None,
    ) -> JobView:
        """Submit a batch of browser commands as one job."""
        cleaned = [str(item).strip() for item in commands if str(item).strip()]
        if not cleaned:
            raise NeoError("validation_error", "At least one browser command is required")
        if len(cleaned) > 20:
            raise NeoError("validation_error", "At most 20 commands per batch")
        resolved_timeout = self._timeout(timeout, DEFAULT_BATCH_TIMEOUT)
        tagged = _tag_description(description)
        await self._ensure_browser(sandbox_id)

        async def runner() -> dict[str, Any]:
            payload = await self._gateway.browser_exec_batch(
                sandbox_id,
                cleaned,
                timeout=resolved_timeout,
                stop_on_error=stop_on_error,
                description=tagged,
                tags=tags,
            )
            return _normalize_batch(payload)

        return await self._jobs.submit(
            "browser_batch", sandbox_id, runner, instance_id=self._instance_id
        )
