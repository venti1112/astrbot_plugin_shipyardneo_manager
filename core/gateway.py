"""Typed Bay API v1 client and the only place that performs network I/O.

Retry policy:
- idempotent requests (GET/HEAD, or writes carrying ``Idempotency-Key``) retry on
  5xx and transport errors with exponential backoff;
- ``session_not_ready`` always retries once after Bay's ``retry_after_ms``;
- everything else fails immediately with a normalized :class:`NeoError`.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, AsyncIterator, Mapping

import httpx

from .config import InstanceSettings
from .errors import NeoError, from_http, network_error, not_configured

_JSON_CONTENT_TYPE = "application/json"


class BayGateway:
    """Typed Bay API v1 client for a single instance."""

    def __init__(self, instance: InstanceSettings, *, request_timeout: float, connect_timeout: float) -> None:
        self.instance = instance
        self.request_timeout = request_timeout
        self.connect_timeout = connect_timeout
        self._client: httpx.AsyncClient | None = None

    @property
    def endpoint(self) -> str:
        """Base URL of this Bay instance."""
        return self.instance.endpoint

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is not None and not self._client.is_closed:
            return self._client
        if not self.instance.access_token:
            raise not_configured()
        self._client = httpx.AsyncClient(
            base_url=self.instance.endpoint,
            headers={
                "Authorization": f"Bearer {self.instance.access_token}",
                "Accept": _JSON_CONTENT_TYPE,
                "User-Agent": "astrbot-plugin-shipyardneo-manager/1.0",
            },
            timeout=httpx.Timeout(self.request_timeout, connect=self.connect_timeout),
            follow_redirects=True,
        )
        return self._client

    async def aclose(self) -> None:
        """Close the underlying connection pool."""
        client, self._client = self._client, None
        if client is not None and not client.is_closed:
            await client.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        data: Mapping[str, Any] | None = None,
        files: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
        retry: bool | None = None,
    ) -> Any:
        """Perform one Bay request and return decoded JSON (or raw bytes)."""
        client = await self._ensure_client()
        method_upper = method.upper()
        request_headers = dict(headers or {})
        idempotent = method_upper in {"GET", "HEAD", "DELETE"}
        if request_headers.get("Idempotency-Key"):
            idempotent = True
        if retry is not None:
            idempotent = retry and idempotent
        max_attempts = 3 if idempotent else 1

        effective_timeout = (
            httpx.Timeout(timeout + 10.0, connect=self.connect_timeout)
            if timeout is not None
            else None
        )

        last_error: NeoError | None = None
        attempt = 0
        session_retried = False
        while True:
            started = time.perf_counter()
            try:
                response = await client.request(
                    method_upper,
                    path,
                    params={key: value for key, value in (params or {}).items() if value is not None},
                    json=json,
                    data=data,
                    files=files,
                    headers=request_headers,
                    timeout=effective_timeout,
                )
            except httpx.TimeoutException as exc:
                last_error = NeoError(
                    "timeout",
                    f"Request to {path} timed out after {self.request_timeout:.0f}s",
                    params={"path": path},
                )
                if attempt + 1 < max_attempts:
                    attempt += 1
                    await asyncio.sleep(0.3 * (2**attempt))
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = network_error(exc, endpoint=self.endpoint)
                if attempt + 1 < max_attempts:
                    attempt += 1
                    await asyncio.sleep(0.3 * (2**attempt))
                    continue
                raise last_error from exc

            elapsed_ms = int((time.perf_counter() - started) * 1000)
            if response.status_code < 400:
                return self._decode(response)

            payload = self._decode_error_payload(response)
            error = from_http(
                response.status_code,
                payload,
                request_id=response.headers.get("x-request-id"),
            )
            error.details.setdefault("path", path)
            error.details.setdefault("elapsed_ms", elapsed_ms)

            # Bay returns this before execution starts, so one retry is safe even
            # for non-idempotent writes.
            if error.code == "session_not_ready" and not session_retried:
                session_retried = True
                delay_ms = 2000
                details = payload.get("error", {}).get("details", {}) if isinstance(payload, Mapping) else {}
                if isinstance(details, Mapping):
                    try:
                        delay_ms = int(details.get("retry_after_ms") or delay_ms)
                    except (TypeError, ValueError):
                        delay_ms = 2000
                await asyncio.sleep(min(max(delay_ms, 200), 5000) / 1000)
                attempt += 1
                continue

            if error.status >= 500 and attempt + 1 < max_attempts:
                attempt += 1
                await asyncio.sleep(0.3 * (2**attempt))
                continue
            raise error


    @staticmethod
    def _decode(response: httpx.Response) -> Any:
        if not response.content:
            return {}
        content_type = response.headers.get("content-type", "")
        if _JSON_CONTENT_TYPE in content_type or content_type.endswith("+json"):
            try:
                return response.json()
            except ValueError as exc:  # pragma: no cover - defensive
                raise NeoError("internal_error", "Bay returned malformed JSON") from exc
        return response.content

    @staticmethod
    def _decode_error_payload(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError:
            return {"error": {"code": "", "message": response.text[:300]}}

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------

    async def health(self) -> dict[str, Any]:
        """Ping ``/health`` and report latency, without raising on failure."""
        client = await self._ensure_client()
        started = time.perf_counter()
        try:
            response = await client.get("/health", timeout=httpx.Timeout(5.0, connect=2.0))
            latency_ms = int((time.perf_counter() - started) * 1000)
            body = self._decode(response) if response.status_code < 400 else {}
            return {
                "ok": response.status_code < 400,
                "status_code": response.status_code,
                "latency_ms": latency_ms,
                "detail": body if isinstance(body, dict) else {},
            }
        except httpx.HTTPError as exc:
            return {
                "ok": False,
                "status_code": None,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "detail": {"error": f"{type(exc).__name__}: {exc}"},
            }

    # ------------------------------------------------------------------
    # Sandboxes
    # ------------------------------------------------------------------

    async def list_sandboxes(
        self,
        *,
        limit: int,
        cursor: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """List user sandboxes (managed warm-pool entries are excluded by Bay)."""
        return await self.request(
            "GET",
            "/v1/sandboxes",
            params={"limit": limit, "cursor": cursor, "status": status},
        )

    async def get_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        """Return full sandbox detail, including container health when ready."""
        return await self.request("GET", f"/v1/sandboxes/{sandbox_id}")

    async def create_sandbox(
        self,
        *,
        profile: str,
        ttl: int | None,
        cargo_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a sandbox using an idempotency key for safe retries."""
        body: dict[str, Any] = {"profile": profile}
        if ttl is not None:
            body["ttl"] = ttl
        if cargo_id:
            body["cargo_id"] = cargo_id
        return await self.request(
            "POST",
            "/v1/sandboxes",
            json=body,
            headers={"Idempotency-Key": f"sbm-{uuid.uuid4().hex}"},
            retry=True,
        )

    async def extend_ttl(self, sandbox_id: str, extend_by: int) -> dict[str, Any]:
        """Extend a sandbox's absolute TTL."""
        return await self.request(
            "POST",
            f"/v1/sandboxes/{sandbox_id}/extend_ttl",
            json={"extend_by": extend_by},
            headers={"Idempotency-Key": f"sbm-ttl-{uuid.uuid4().hex}"},
            retry=True,
        )

    async def keepalive(self, sandbox_id: str) -> dict[str, Any]:
        """Reset the idle timer without touching the absolute TTL."""
        return await self.request("POST", f"/v1/sandboxes/{sandbox_id}/keepalive")

    async def stop_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        """Stop containers but keep the cargo volume."""
        return await self.request("POST", f"/v1/sandboxes/{sandbox_id}/stop")

    async def delete_sandbox(self, sandbox_id: str) -> None:
        """Permanently delete a sandbox and its managed cargo."""
        await self.request("DELETE", f"/v1/sandboxes/{sandbox_id}")

    # ------------------------------------------------------------------
    # Capabilities
    # ------------------------------------------------------------------

    async def python_exec(
        self,
        sandbox_id: str,
        code: str,
        *,
        timeout: int,
        description: str | None = None,
        tags: str | None = None,
    ) -> dict[str, Any]:
        """Execute Python inside the sandbox."""
        return await self.request(
            "POST",
            f"/v1/sandboxes/{sandbox_id}/python/exec",
            json={
                "code": code,
                "timeout": timeout,
                "description": description,
                "tags": tags,
            },
            timeout=float(timeout),
        )

    async def shell_exec(
        self,
        sandbox_id: str,
        command: str,
        *,
        timeout: int,
        cwd: str | None = None,
        description: str | None = None,
        tags: str | None = None,
    ) -> dict[str, Any]:
        """Execute a shell command inside the sandbox."""
        return await self.request(
            "POST",
            f"/v1/sandboxes/{sandbox_id}/shell/exec",
            json={
                "command": command,
                "timeout": timeout,
                "cwd": cwd,
                "description": description,
                "tags": tags,
            },
            timeout=float(timeout),
        )

    async def browser_exec(
        self,
        sandbox_id: str,
        cmd: str,
        *,
        timeout: int = 30,
        description: str | None = None,
        tags: str | None = None,
    ) -> dict[str, Any]:
        """Run one browser automation command inside the sandbox."""
        return await self.request(
            "POST",
            f"/v1/sandboxes/{sandbox_id}/browser/exec",
            json={
                "cmd": cmd,
                "timeout": timeout,
                "description": description,
                "tags": tags,
            },
            timeout=float(timeout),
        )

    async def browser_exec_batch(
        self,
        sandbox_id: str,
        commands: list[str],
        *,
        timeout: int = 60,
        stop_on_error: bool = True,
        description: str | None = None,
        tags: str | None = None,
    ) -> dict[str, Any]:
        """Run a batch of browser commands as one history entry."""
        return await self.request(
            "POST",
            f"/v1/sandboxes/{sandbox_id}/browser/exec_batch",
            json={
                "commands": commands,
                "timeout": timeout,
                "stop_on_error": stop_on_error,
                "description": description,
                "tags": tags,
            },
            timeout=float(timeout),
        )

    async def list_files(self, sandbox_id: str, path: str) -> dict[str, Any]:
        """List a workspace directory."""
        return await self.request(
            "GET",
            f"/v1/sandboxes/{sandbox_id}/filesystem/directories",
            params={"path": path},
        )

    async def read_file(self, sandbox_id: str, path: str) -> str:
        """Read a workspace file as text."""
        payload = await self.request(
            "GET",
            f"/v1/sandboxes/{sandbox_id}/filesystem/files",
            params={"path": path},
        )
        if isinstance(payload, Mapping):
            return str(payload.get("content") or "")
        return ""

    async def write_file(self, sandbox_id: str, path: str, content: str) -> None:
        """Overwrite a workspace file."""
        await self.request(
            "PUT",
            f"/v1/sandboxes/{sandbox_id}/filesystem/files",
            json={"path": path, "content": content},
        )

    async def delete_file(self, sandbox_id: str, path: str) -> None:
        """Delete a workspace file or directory."""
        await self.request(
            "DELETE",
            f"/v1/sandboxes/{sandbox_id}/filesystem/files",
            params={"path": path},
        )

    async def upload_file(
        self,
        sandbox_id: str,
        path: str,
        *,
        filename: str,
        content: bytes,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """Upload binary content into the workspace."""
        return await self.request(
            "POST",
            f"/v1/sandboxes/{sandbox_id}/filesystem/upload",
            data={"path": path},
            files={"file": (filename, content, content_type or "application/octet-stream")},
            timeout=max(self.request_timeout, 30.0),
        )

    async def upload_file_obj(
        self,
        sandbox_id: str,
        path: str,
        *,
        filename: str,
        fileobj: Any,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """Upload a file-like object without reading it into memory first."""
        return await self.request(
            "POST",
            f"/v1/sandboxes/{sandbox_id}/filesystem/upload",
            data={"path": path},
            files={"file": (filename, fileobj, content_type or "application/octet-stream")},
            timeout=max(self.request_timeout, 300.0),
        )

    @staticmethod
    def _download_filename(disposition: str, fallback: str) -> str:
        marker = "filename="
        if marker in disposition:
            candidate = disposition.split(marker, 1)[1].strip().strip('"').strip("'")
            if candidate:
                return candidate
        return fallback

    async def download_stream(
        self, sandbox_id: str, path: str
    ) -> tuple[AsyncIterator[bytes], str, int | None]:
        """Stream a workspace file from Bay without buffering it in memory."""
        client = await self._ensure_client()
        timeout = httpx.Timeout(
            max(self.request_timeout, 30.0), connect=self.connect_timeout
        )
        request = client.build_request(
            "GET",
            f"/v1/sandboxes/{sandbox_id}/filesystem/download",
            params={"path": path},
            timeout=timeout,
        )
        try:
            response = await client.send(request, stream=True)
        except httpx.TimeoutException as exc:
            raise NeoError("timeout", f"Download timed out: {path}") from exc
        except httpx.HTTPError as exc:
            raise network_error(exc, endpoint=self.endpoint) from exc

        if response.status_code >= 400:
            try:
                raw = await response.aread()
            finally:
                await response.aclose()
            try:
                payload = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                payload = {
                    "error": {
                        "code": "",
                        "message": raw[:300].decode("utf-8", "replace"),
                    }
                }
            raise from_http(response.status_code, payload)

        filename = self._download_filename(
            response.headers.get("content-disposition", ""),
            path.rsplit("/", 1)[-1],
        )
        raw_length = response.headers.get("content-length")
        try:
            content_length = int(raw_length) if raw_length else None
        except ValueError:
            content_length = None

        async def chunks() -> AsyncIterator[bytes]:
            try:
                async for chunk in response.aiter_bytes():
                    if chunk:
                        yield chunk
            finally:
                await response.aclose()

        return chunks(), filename, content_length

    async def download_file(self, sandbox_id: str, path: str) -> tuple[bytes, str]:
        """Download a workspace file, returning content and suggested filename."""
        client = await self._ensure_client()
        try:
            response = await client.get(
                f"/v1/sandboxes/{sandbox_id}/filesystem/download",
                params={"path": path},
                timeout=httpx.Timeout(max(self.request_timeout, 30.0), connect=self.connect_timeout),
            )
        except httpx.TimeoutException as exc:
            raise NeoError("timeout", f"Download timed out: {path}") from exc
        except httpx.HTTPError as exc:
            raise network_error(exc, endpoint=self.endpoint) from exc

        if response.status_code >= 400:
            raise from_http(response.status_code, self._decode_error_payload(response))

        filename = self._download_filename(
            response.headers.get("content-disposition", ""),
            path.rsplit("/", 1)[-1],
        )
        return response.content, filename

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------

    async def execution_history(
        self,
        sandbox_id: str,
        *,
        exec_type: str | None = None,
        success_only: bool = False,
        limit: int = 50,
        offset: int = 0,
        tags: str | None = None,
    ) -> dict[str, Any]:
        """List recorded executions for a sandbox."""
        return await self.request(
            "GET",
            f"/v1/sandboxes/{sandbox_id}/history",
            params={
                "exec_type": exec_type,
                "success_only": str(success_only).lower() if success_only else None,
                "limit": limit,
                "offset": offset,
                "tags": tags,
            },
        )

    async def get_execution(self, sandbox_id: str, execution_id: str) -> dict[str, Any]:
        """Return a single execution record."""
        return await self.request(
            "GET", f"/v1/sandboxes/{sandbox_id}/history/{execution_id}"
        )

    async def annotate_execution(
        self,
        sandbox_id: str,
        execution_id: str,
        *,
        description: str | None = None,
        tags: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Annotate an execution record."""
        body = {
            key: value
            for key, value in {
                "description": description,
                "tags": tags,
                "notes": notes,
            }.items()
            if value is not None
        }
        return await self.request(
            "PATCH",
            f"/v1/sandboxes/{sandbox_id}/history/{execution_id}",
            json=body,
        )

    # ------------------------------------------------------------------
    # Cargos and profiles
    # ------------------------------------------------------------------

    async def list_cargos(
        self, *, limit: int, cursor: str | None = None, managed: bool | None = None
    ) -> dict[str, Any]:
        """List cargo volumes; Bay returns external cargo unless ``managed`` is set."""
        return await self.request(
            "GET",
            "/v1/cargos",
            params={"limit": limit, "cursor": cursor, "managed": managed},
        )

    async def create_cargo(self, *, size_limit_mb: int | None = None) -> dict[str, Any]:
        """Create an external cargo volume."""
        return await self.request(
            "POST",
            "/v1/cargos",
            json={"size_limit_mb": size_limit_mb} if size_limit_mb else {},
            headers={"Idempotency-Key": f"sbm-cargo-{uuid.uuid4().hex}"},
            retry=True,
        )

    async def delete_cargo(self, cargo_id: str) -> None:
        """Delete an external cargo volume."""
        await self.request("DELETE", f"/v1/cargos/{cargo_id}")

    async def list_profiles(self, *, detail: bool = True) -> dict[str, Any]:
        """List profile templates."""
        return await self.request(
            "GET", "/v1/profiles", params={"detail": str(detail).lower()}
        )

    # ------------------------------------------------------------------
    # Admin
    # ------------------------------------------------------------------

    async def gc_status(self) -> dict[str, Any]:
        """Return garbage-collector state."""
        return await self.request("GET", "/v1/admin/gc/status")

    async def gc_run(self, tasks: list[str] | None = None) -> dict[str, Any]:
        """Run one garbage-collection cycle.

        ``idle_session`` is destructive for live agent sessions; callers must opt
        in explicitly before including it.
        """
        return await self.request(
            "POST",
            "/v1/admin/gc/run",
            json={"tasks": tasks} if tasks else {},
            retry=False,
        )
