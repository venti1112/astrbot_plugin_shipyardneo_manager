"""Workspace file browser routes."""

from __future__ import annotations

import base64
import mimetypes
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from astrbot.api.web import json_response, request, stream_response

from ....core.errors import NeoError
from ....core.paths import safe_filename
from ..guards import GuardMixin, api_handler, validate_id
from ..presenters import dump

_HEADER_NAME_RE = re.compile(r'[\x00-\x1f\x7f"\\]')


def _content_disposition(filename: str) -> str:
    """Build an ASCII-safe header with an RFC 5987 UTF-8 filename."""
    name = safe_filename(filename)
    fallback = (
        _HEADER_NAME_RE.sub("_", name.encode("ascii", "ignore").decode("ascii")).strip()
        or "download.bin"
    )
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"


class FileRoutes(GuardMixin):
    """Browse, read, write, delete, upload, and download workspace files."""

    @api_handler
    async def list_files(self) -> Any:
        """List one workspace directory."""
        sandbox_id = validate_id(self.query_str("sandbox_id"), kind="sandbox")
        path, entries = await self.app.files.list(sandbox_id, self.query_str("path", "."))
        return json_response({"path": path, "entries": [dump(item) for item in entries]})

    @api_handler
    async def read_file(self) -> Any:
        """Read a text file with its optimistic-concurrency tag."""
        sandbox_id = validate_id(self.query_str("sandbox_id"), kind="sandbox")
        path = self.query_str("path")
        content = await self.app.files.read(sandbox_id, path or "")
        return json_response(dump(content))

    @api_handler
    async def write_file(self) -> Any:
        """Write a text file, optionally enforcing a previous etag."""
        username = self.require_write()
        body = await self.body()
        sandbox_id = validate_id(str(body.get("sandbox_id") or ""), kind="sandbox")
        content = body.get("content")
        if not isinstance(content, str):
            raise NeoError("validation_error", "content must be a string")
        saved = await self.app.files.write(
            sandbox_id,
            str(body.get("path") or ""),
            content,
            etag=str(body.get("etag") or "") or None,
            actor=username or "web",
        )
        return json_response(dump(saved))

    @api_handler
    async def delete_file(self) -> Any:
        """Delete a workspace file or directory."""
        username = self.require_write()
        sandbox_id = validate_id(self.query_str("sandbox_id"), kind="sandbox")
        path = self.query_str("path")
        deleted = await self.app.files.delete(sandbox_id, path or "", actor=username or "web")
        return json_response({"deleted": deleted})

    @api_handler
    async def delete_file_body(self) -> Any:
        """Delete a workspace file using a JSON body (bridge has no DELETE)."""
        username = self.require_write()
        body = await self.body()
        sandbox_id = validate_id(str(body.get("sandbox_id") or ""), kind="sandbox")
        deleted = await self.app.files.delete(
            sandbox_id, str(body.get("path") or ""), actor=username or "web"
        )
        return json_response({"deleted": deleted})

    @api_handler
    async def create_path(self) -> Any:
        """Create an empty file or a directory (requires the shell capability)."""
        username = self.require_write()
        body = await self.body()
        sandbox_id = validate_id(str(body.get("sandbox_id") or ""), kind="sandbox")
        content = body.get("content") or ""
        if not isinstance(content, str):
            raise NeoError("validation_error", "content must be a string")
        created = await self.app.files.create_path(
            sandbox_id,
            str(body.get("path") or ""),
            kind=str(body.get("kind") or "file"),
            content=content,
            actor=username or "web",
        )
        if isinstance(created, str):
            return json_response({"created": created, "kind": "directory"}, status_code=201)
        return json_response(dump(created), status_code=201)

    @api_handler
    async def rename_path(self) -> Any:
        """Move or rename a workspace entry (requires the shell capability)."""
        username = self.require_write()
        body = await self.body()
        sandbox_id = validate_id(str(body.get("sandbox_id") or ""), kind="sandbox")
        result = await self.app.files.rename_path(
            sandbox_id,
            str(body.get("from") or ""),
            str(body.get("to") or ""),
            actor=username or "web",
        )
        return json_response(result)

    @api_handler
    async def upload_intent(self) -> Any:
        """Reserve an upload destination and return a one-time token."""
        username = self.require_write()
        body = await self.body()
        sandbox_id = validate_id(str(body.get("sandbox_id") or ""), kind="sandbox")
        directory = str(body.get("directory") or ".").strip() or "."
        filename_hint = safe_filename(str(body.get("filename") or ""), fallback="upload.bin")
        token = self.app.uploads.issue(
            sandbox_id=sandbox_id,
            directory=directory,
            filename_hint=filename_hint,
            username=username,
        )
        return json_response({"token": token, "directory": directory})

    @api_handler
    async def upload_file(self, token: str) -> Any:
        """Store one uploaded file into the reserved directory using a disk spool."""
        username = self.require_write()
        intent = self.app.uploads.consume(token, username)
        files = await request.files()
        upload = files.get("file")
        if upload is None:
            raise NeoError("validation_error", "Missing multipart field: file")
        limit = self.app.files.max_upload_bytes
        if upload.content_length is not None and upload.content_length > limit:
            raise NeoError(
                "too_large",
                f"Upload is {upload.content_length} bytes, above the {limit} byte cap",
                params={"limit_mb": limit // (1024 * 1024)},
            )
        filename = safe_filename(getattr(upload, "filename", None), fallback=intent.filename_hint)
        handle, temp_name = tempfile.mkstemp(prefix="neo-upload-", suffix=".bin")
        os.close(handle)
        try:
            try:
                await upload.save(temp_name, max_bytes=limit)
            except ValueError as exc:
                if getattr(exc, "max_bytes", None) is not None:
                    raise NeoError(
                        "too_large",
                        f"Upload is above the {limit} byte cap",
                        params={"limit_mb": limit // (1024 * 1024)},
                    ) from exc
                raise
            result = await self.app.files.upload_from_path(
                intent.sandbox_id,
                directory=intent.directory,
                filename=filename,
                source_path=Path(temp_name),
                content_type=getattr(upload, "content_type", None),
                actor=username or "web",
            )
        finally:
            try:
                await upload.close()
            except Exception:
                pass
            try:
                os.unlink(temp_name)
            except OSError:
                pass
        return json_response({"uploaded": filename, "result": result}, status_code=201)

    @api_handler
    async def upload_chunk(self, token: str, index: str, total: str) -> Any:
        """Append one chunk of a large upload, finalizing on the last part."""
        username = self.require_write()
        try:
            chunk_index = int(index)
            chunk_total = int(total)
        except (TypeError, ValueError):
            raise NeoError(
                "upload_chunk_invalid", "Chunk path parameters must be integers"
            ) from None
        self.app.uploads.begin_chunked(token, username, chunk_total)
        limit = self.app.files.max_upload_bytes
        files = await request.files()
        upload = files.get("file")
        if upload is None:
            raise NeoError("validation_error", "Missing multipart field: file")
        handle, temp_name = tempfile.mkstemp(prefix="neo-chunk-", suffix=".bin")
        os.close(handle)
        try:
            try:
                await upload.save(temp_name, max_bytes=limit)
            except ValueError as exc:
                if getattr(exc, "max_bytes", None) is not None:
                    raise NeoError(
                        "too_large",
                        f"Chunk is above the {limit} byte cap",
                        params={"limit_mb": limit // (1024 * 1024)},
                    ) from exc
                raise
            received, parts = self.app.uploads.append_chunk(
                token, username, chunk_index, Path(temp_name), max_bytes=limit
            )
        finally:
            try:
                await upload.close()
            except Exception:
                pass
            try:
                os.unlink(temp_name)
            except OSError:
                pass
        if received < parts:
            return json_response({"received": received, "total": parts}, status_code=202)
        chunked = self.app.uploads.finish_chunked(token, username)
        try:
            filename = safe_filename(chunked.filename_hint, fallback="upload.bin")
            result = await self.app.files.upload_from_path(
                chunked.sandbox_id,
                directory=chunked.directory,
                filename=filename,
                source_path=chunked.path,
                actor=username or "web",
            )
        finally:
            shutil.rmtree(chunked.spool, ignore_errors=True)
        return json_response({"uploaded": filename, "result": result}, status_code=201)

    @api_handler
    async def download_file_data(self) -> Any:
        """Return a small file as base64 for the WebUI fallback download."""
        sandbox_id = validate_id(self.query_str("sandbox_id"), kind="sandbox")
        path = self.query_str("path")
        content, filename = await self.app.files.download(sandbox_id, path or "")
        limit = self.app.files.max_upload_bytes
        if len(content) > limit:
            raise NeoError(
                "too_large",
                f"File is {len(content)} bytes, above the {limit} byte fallback cap",
                params={"limit_mb": limit // (1024 * 1024)},
            )
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        return json_response(
            {
                "filename": filename,
                "content_type": content_type,
                "size": len(content),
                # Not "data": the dashboard bridge unwraps a top-level ``data`` key,
                # which would hand the frontend a bare base64 string.
                "content": base64.b64encode(content).decode("ascii"),
            }
        )

    @api_handler
    async def download_file(self) -> Any:
        """Stream a workspace file to the browser."""
        sandbox_id = validate_id(self.query_str("sandbox_id"), kind="sandbox")
        path = self.query_str("path")
        stream, filename, _length = await self.app.files.download_stream(
            sandbox_id, path or ""
        )
        inline = (self.query_str("inline") or "").lower() in {"1", "true", "yes"}
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        # Deliberately omit Content-Length: when a browser cancels mid-stream the
        # body ends early and h11 aborts the connection with "Too little data for
        # declared Content-Length", which surfaces to the client as ERR_FAILED.
        headers = {}
        if content_type == "application/octet-stream":
            headers["Content-Encoding"] = "identity"
        if not inline:
            headers["Content-Disposition"] = _content_disposition(filename)
        return stream_response(
            stream,
            content_type=content_type,
            headers=headers,
        )
