"""Browser automation routes."""

from __future__ import annotations

from typing import Any

from astrbot.api.web import json_response

from ....core.errors import NeoError
from ..guards import GuardMixin, api_handler, validate_id
from ..presenters import job as job_payload


class BrowserRoutes(GuardMixin):
    """Run browser commands in a sandbox that exposes the browser capability."""

    @api_handler
    async def run_browser(self) -> Any:
        """Submit one browser command as a background job."""
        self.require_write()
        body = await self.body()
        sandbox_id = validate_id(str(body.get("sandbox_id") or ""), kind="sandbox")
        view = await self.app.browser.run(
            sandbox_id,
            cmd=str(body.get("cmd") or ""),
            timeout=body.get("timeout"),
            description=str(body.get("description") or "") or None,
            tags=str(body.get("tags") or "") or None,
        )
        return json_response(job_payload(view), status_code=202)

    @api_handler
    async def take_screenshot(self) -> Any:
        """Capture a browser screenshot and return it inline."""
        username = self.require_write()
        body = await self.body()
        sandbox_id = validate_id(str(body.get("sandbox_id") or ""), kind="sandbox")
        result = await self.app.browser.screenshot(
            sandbox_id,
            full_page=bool(body.get("full_page", False)),
            timeout=body.get("timeout"),
        )
        await self.app.audit.record(
            "browser.screenshot",
            sandbox_id,
            actor=username or "web",
            detail={"size": result.get("size")},
        )
        return json_response(result)

    @api_handler
    async def run_browser_batch(self) -> Any:
        """Submit a batch of browser commands as one job."""
        self.require_write()
        body = await self.body()
        sandbox_id = validate_id(str(body.get("sandbox_id") or ""), kind="sandbox")
        commands = body.get("commands")
        if not isinstance(commands, list):
            raise NeoError("validation_error", "commands must be a list of strings")
        view = await self.app.browser.run_batch(
            sandbox_id,
            commands=[str(item) for item in commands],
            timeout=body.get("timeout"),
            stop_on_error=bool(body.get("stop_on_error", True)),
            description=str(body.get("description") or "") or None,
            tags=str(body.get("tags") or "") or None,
        )
        return json_response(job_payload(view), status_code=202)
