"""Workspace file operations with size caps and optimistic concurrency."""

from __future__ import annotations

import hashlib
import posixpath
import shlex
from pathlib import Path
from typing import Any, AsyncIterator, Mapping

from ..core.errors import NeoError
from ..core.gateway import BayGateway
from ..core.models import FileContent, FileEntry
from ..core.paths import join_workspace_path, normalize_workspace_path
from .audit import AuditLog


def etag_for(content: str) -> str:
    """Return a short stable tag for optimistic concurrency checks."""
    return hashlib.sha256(content.encode("utf-8", "surrogatepass")).hexdigest()[:12]


class FileService:
    """List, read, write, upload, and download workspace files."""

    def __init__(
        self,
        gateway: BayGateway,
        *,
        max_text_kb: int = 1024,
        max_upload_mb: int = 32,
        audit: AuditLog | None = None,
    ) -> None:
        self._gateway = gateway
        self._audit = audit
        self._max_text_bytes = max(16, max_text_kb) * 1024
        self._max_upload_bytes = max(1, max_upload_mb) * 1024 * 1024

    @property
    def max_upload_bytes(self) -> int:
        """Hard upload limit used by the streaming route."""
        return self._max_upload_bytes

    async def list(self, sandbox_id: str, path: str | None = ".") -> tuple[str, list[FileEntry]]:
        """List one workspace directory."""
        normalized = normalize_workspace_path(path, allow_root=True)
        payload = await self._gateway.list_files(sandbox_id, normalized)
        raw_entries = payload.get("entries") if isinstance(payload, Mapping) else None
        entries: list[FileEntry] = []
        for item in raw_entries or []:
            if not isinstance(item, Mapping):
                continue
            name = str(item.get("name") or "")
            if not name:
                continue
            # Bay returns ``is_file`` / ``is_dir`` booleans; there is no ``type``
            # field. Older payloads may carry ``type``, so accept both.
            raw_type = str(item.get("type") or "")
            is_dir = bool(item.get("is_dir")) or raw_type == "directory"
            entries.append(
                FileEntry(
                    name=name,
                    path=join_workspace_path(normalized, name),
                    type="directory" if is_dir else "file",
                    size=0 if is_dir else int(item.get("size") or 0),
                )
            )
        entries.sort(key=lambda entry: (entry.type != "directory", entry.name.lower()))
        return normalized, entries

    async def read(self, sandbox_id: str, path: str) -> FileContent:
        """Read a text file, refusing files above the configured cap."""
        normalized = normalize_workspace_path(path)
        try:
            content = await self._gateway.read_file(sandbox_id, normalized)
        except NeoError as exc:
            # Ship decodes as UTF-8 and fails on binary payloads; Bay wraps that
            # as ship_error. Surface it as "not a text file" instead.
            if exc.code == "ship_error":
                raise NeoError(
                    "not_text",
                    f"{normalized} could not be read as UTF-8 text",
                    params={"path": normalized},
                ) from exc
            raise
        size = len(content.encode("utf-8", "surrogatepass"))
        if size > self._max_text_bytes:
            raise NeoError(
                "too_large",
                f"{normalized} is {size} bytes, above the {self._max_text_bytes} byte editor cap",
                params={"path": normalized, "limit_kb": self._max_text_bytes // 1024},
            )
        return FileContent(
            path=normalized,
            content=content,
            size=size,
            etag=etag_for(content),
            truncated=False,
        )

    async def _record(self, action: str, target: str, actor: str, *, result: str = "ok", code: str | None = None) -> None:
        if self._audit is not None:
            await self._audit.record(action, target, actor=actor, result=result, code=code)

    async def write(
        self,
        sandbox_id: str,
        path: str,
        content: str,
        *,
        etag: str | None = None,
        actor: str = "system",
    ) -> FileContent:
        """Write a text file, optionally enforcing a previous ``etag``."""
        normalized = normalize_workspace_path(path)
        if etag:
            current = await self._read_optional(sandbox_id, normalized)
            current_tag = etag_for(current) if current is not None else ""
            if current_tag != etag:
                await self._record("file.write", normalized, actor, result="error", code="stale_file")
                raise NeoError(
                    "stale_file",
                    f"{normalized} changed since it was opened",
                    params={"path": normalized},
                )
        await self._gateway.write_file(sandbox_id, normalized, content)
        await self._record("file.write", normalized, actor)
        return FileContent(
            path=normalized,
            content=content,
            size=len(content.encode("utf-8", "surrogatepass")),
            etag=etag_for(content),
        )

    async def _read_optional(self, sandbox_id: str, path: str) -> str | None:
        try:
            return await self._gateway.read_file(sandbox_id, path)
        except NeoError as exc:
            if exc.code in {"file_not_found", "not_found"}:
                return None
            raise

    async def delete(self, sandbox_id: str, path: str, *, actor: str = "system") -> str:
        """Delete a file or directory, returning the normalized path."""
        normalized = normalize_workspace_path(path)
        if normalized == ".":
            raise NeoError("invalid_path", "Refusing to delete the workspace root")
        await self._gateway.delete_file(sandbox_id, normalized)
        await self._record("file.delete", normalized, actor)
        return normalized

    async def upload(
        self,
        sandbox_id: str,
        *,
        directory: str,
        filename: str,
        content: bytes,
        content_type: str | None = None,
        actor: str = "system",
    ) -> dict[str, Any]:
        """Upload a file into a workspace directory."""
        if len(content) > self._max_upload_bytes:
            raise NeoError(
                "too_large",
                f"Upload is {len(content)} bytes, above the {self._max_upload_bytes} byte cap",
                params={"limit_mb": self._max_upload_bytes // (1024 * 1024)},
            )
        target = join_workspace_path(directory, filename)
        result = await self._gateway.upload_file(
            sandbox_id,
            target,
            filename=filename,
            content=content,
            content_type=content_type,
        )
        await self._record("file.upload", target, actor, code=None)
        return result

    async def upload_from_path(
        self,
        sandbox_id: str,
        *,
        directory: str,
        filename: str,
        source_path: Path,
        content_type: str | None = None,
        actor: str = "system",
    ) -> dict[str, Any]:
        """Upload a file from disk using a bounded-memory stream."""
        try:
            size = source_path.stat().st_size
        except OSError as exc:
            raise NeoError(
                "not_found",
                f"Upload source is missing: {source_path}",
            ) from exc
        if size > self._max_upload_bytes:
            raise NeoError(
                "too_large",
                f"Upload is {size} bytes, above the {self._max_upload_bytes} byte cap",
                params={"limit_mb": self._max_upload_bytes // (1024 * 1024)},
            )
        target = join_workspace_path(directory, filename)
        with source_path.open("rb") as handle:
            result = await self._gateway.upload_file_obj(
                sandbox_id,
                target,
                filename=filename,
                fileobj=handle,
                content_type=content_type,
            )
        await self._record("file.upload", target, actor)
        return result

    async def _shell(self, sandbox_id: str, command: str, *, timeout: int = 20) -> dict[str, Any]:
        return await self._gateway.shell_exec(
            sandbox_id, command, timeout=timeout, description="manager:path-op"
        )

    @staticmethod
    def _ensure_ok(payload: Mapping[str, Any]) -> None:
        if payload.get("success"):
            return
        raise NeoError(
            "validation_error",
            str(payload.get("error") or payload.get("output") or "shell command failed"),
        )

    async def _require_shell(self, sandbox_id: str) -> None:
        detail = await self._gateway.get_sandbox(sandbox_id)
        capabilities = detail.get("capabilities") if isinstance(detail, Mapping) else None
        if isinstance(capabilities, list) and "shell" not in capabilities:
            raise NeoError(
                "capability_not_supported",
                "Creating or renaming paths requires the shell capability",
                params={"capability": "shell", "available": ", ".join(capabilities)},
            )

    async def create_path(
        self,
        sandbox_id: str,
        path: str,
        *,
        kind: str = "file",
        content: str = "",
        actor: str = "system",
    ) -> FileContent | str:
        """Create an empty file or a directory inside the workspace."""
        normalized = normalize_workspace_path(path)
        if normalized == ".":
            raise NeoError("invalid_path", "Refusing to create the workspace root")
        if kind not in {"file", "directory"}:
            raise NeoError("validation_error", "kind must be file or directory")
        await self._require_shell(sandbox_id)
        parent = posixpath.dirname(normalized) or "."

        if kind == "directory":
            result = await self._shell(sandbox_id, f"mkdir -p {shlex.quote(normalized)}")
            self._ensure_ok(result)
            await self._record("file.mkdir", normalized, actor)
            return normalized

        result = await self._shell(
            sandbox_id,
            "test ! -e {target} || exit 4; mkdir -p {parent}".format(
                target=shlex.quote(normalized),
                parent=shlex.quote(parent),
            ),
        )
        exit_code = result.get("exit_code")
        if exit_code == 4:
            raise NeoError("conflict", f"{normalized} already exists", params={"path": normalized})
        self._ensure_ok(result)
        await self._gateway.write_file(sandbox_id, normalized, content)
        await self._record("file.create", normalized, actor)
        return FileContent(
            path=normalized,
            content=content,
            size=len(content.encode("utf-8", "surrogatepass")),
            etag=etag_for(content),
        )

    async def rename_path(
        self,
        sandbox_id: str,
        source: str,
        target: str,
        *,
        actor: str = "system",
    ) -> dict[str, str]:
        """Move or rename a workspace entry."""
        src = normalize_workspace_path(source)
        dst = normalize_workspace_path(target)
        if src == "." or dst == ".":
            raise NeoError("invalid_path", "Refusing to rename the workspace root")
        if src == dst:
            raise NeoError("validation_error", "source and target are identical")
        await self._require_shell(sandbox_id)
        parent = posixpath.dirname(dst) or "."
        command = (
            "test -e {src} || exit 3; test ! -e {dst} || exit 4; "
            "mkdir -p {parent}; mv -- {src} {dst}"
        ).format(
            src=shlex.quote(src),
            dst=shlex.quote(dst),
            parent=shlex.quote(parent),
        )
        result = await self._shell(sandbox_id, command)
        exit_code = result.get("exit_code")
        if exit_code == 3:
            raise NeoError("file_not_found", f"{src} does not exist", params={"path": src})
        if exit_code == 4:
            raise NeoError("conflict", f"{dst} already exists", params={"path": dst})
        self._ensure_ok(result)
        await self._record("file.rename", f"{src} -> {dst}", actor)
        return {"from": src, "to": dst}

    async def download(self, sandbox_id: str, path: str) -> tuple[bytes, str]:
        """Download a workspace file."""
        normalized = normalize_workspace_path(path)
        content, filename = await self._gateway.download_file(sandbox_id, normalized)
        return content, filename or posixpath.basename(normalized)

    async def download_stream(
        self, sandbox_id: str, path: str
    ) -> tuple[AsyncIterator[bytes], str, int | None]:
        """Stream a workspace file to the caller."""
        normalized = normalize_workspace_path(path)
        stream, filename, length = await self._gateway.download_stream(
            sandbox_id, normalized
        )
        return stream, filename or posixpath.basename(normalized), length
