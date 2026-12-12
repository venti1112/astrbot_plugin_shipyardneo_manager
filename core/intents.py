"""Short-lived upload intents.

The dashboard bridge can only call ``upload(endpoint, file)`` without extra form
fields, so the target directory is agreed first and referenced by a token in the
route path. Chunked uploads reuse that token and spool the parts on disk, which
keeps every request under the dashboard's per-request body limit.
"""

from __future__ import annotations

import secrets
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .errors import NeoError

UPLOAD_TTL_SECONDS = 300
CHUNK_TTL_SECONDS = 3600
MAX_CHUNKS = 4096


@dataclass(slots=True)
class _Intent:
    sandbox_id: str
    directory: str
    filename_hint: str
    username: str | None
    expires_at: float


@dataclass(slots=True)
class _ChunkSession:
    sandbox_id: str
    directory: str
    filename_hint: str
    username: str | None
    total: int
    spool: Path
    received: int
    size: int
    expires_at: float


@dataclass(slots=True)
class ChunkedUpload:
    """A finished chunked upload, ready to be pushed into a workspace."""

    sandbox_id: str
    directory: str
    filename_hint: str
    path: Path
    spool: Path


def _intent_invalid(message: str = "Upload token is invalid or expired") -> NeoError:
    return NeoError(
        "upload_intent_invalid",
        message,
        hint_key="hint.upload_intent_invalid",
    )


def _chunk_invalid(message: str) -> NeoError:
    return NeoError(
        "upload_chunk_invalid",
        message,
        hint_key="hint.upload_chunk_invalid",
    )


class UploadIntentStore:
    """In-memory store of pending upload destinations."""

    def __init__(
        self,
        ttl: int = UPLOAD_TTL_SECONDS,
        chunk_ttl: int = CHUNK_TTL_SECONDS,
    ) -> None:
        self._ttl = max(30, ttl)
        self._chunk_ttl = max(60, chunk_ttl)
        self._intents: dict[str, _Intent] = {}
        self._chunks: dict[str, _ChunkSession] = {}

    def issue(
        self,
        *,
        sandbox_id: str,
        directory: str,
        filename_hint: str,
        username: str | None,
    ) -> str:
        """Create an upload token."""
        self._purge()
        token = secrets.token_urlsafe(12)
        self._intents[token] = _Intent(
            sandbox_id=sandbox_id,
            directory=directory,
            filename_hint=filename_hint,
            username=username,
            expires_at=time.monotonic() + self._ttl,
        )
        return token

    def consume(self, token: str, username: str | None) -> _Intent:
        """Resolve and invalidate a token."""
        self._purge()
        intent = self._intents.pop(token, None)
        if intent is None:
            raise _intent_invalid()
        if intent.username != username:
            raise _intent_invalid("Upload token belongs to another user")
        return intent

    # ------------------------------------------------------------------
    # Chunked uploads
    # ------------------------------------------------------------------

    def begin_chunked(self, token: str, username: str | None, total: int) -> None:
        """Bind an upload token to a chunked session (idempotent per chunk)."""
        self._purge()
        if token in self._chunks:
            session = self._chunks[token]
            if session.username != username:
                raise _intent_invalid("Upload token belongs to another user")
            if session.total != total:
                raise _chunk_invalid("Chunk count changed during upload")
            return
        if total < 2 or total > MAX_CHUNKS:
            raise _chunk_invalid("Chunk count is out of range")
        intent = self._intents.get(token)
        if intent is None:
            raise _intent_invalid()
        if intent.username != username:
            raise _intent_invalid("Upload token belongs to another user")
        self._intents.pop(token, None)
        spool = Path(tempfile.mkdtemp(prefix="neo-upload-"))
        self._chunks[token] = _ChunkSession(
            sandbox_id=intent.sandbox_id,
            directory=intent.directory,
            filename_hint=intent.filename_hint,
            username=intent.username,
            total=total,
            spool=spool,
            received=0,
            size=0,
            expires_at=time.monotonic() + self._chunk_ttl,
        )

    def append_chunk(
        self,
        token: str,
        username: str | None,
        index: int,
        source: Path,
        *,
        max_bytes: int,
    ) -> tuple[int, int]:
        """Move one chunk into the spool and report ``(received, total)``.

        Re-sending an index replaces the stored part, so a retried request after
        a flaky connection stays idempotent.
        """
        self._purge()
        session = self._chunks.get(token)
        if session is None:
            raise _intent_invalid()
        if session.username != username:
            raise _intent_invalid("Upload token belongs to another user")
        if not 0 <= index < session.total:
            raise _chunk_invalid("Chunk index is out of range")
        target = session.spool / f"{index:08d}.part"
        existed = target.exists()
        previous = target.stat().st_size if existed else 0
        projected = session.size - previous + source.stat().st_size
        if projected > max_bytes:
            self._discard(token)
            raise NeoError(
                "too_large",
                f"Upload is above the {max_bytes} byte cap",
                params={"limit_mb": max_bytes // (1024 * 1024)},
            )
        source.replace(target)
        session.size = projected
        if not existed:
            session.received += 1
        session.expires_at = time.monotonic() + self._chunk_ttl
        return session.received, session.total

    def finish_chunked(self, token: str, username: str | None) -> ChunkedUpload:
        """Merge all parts and release the token."""
        session = self._chunks.get(token)
        if session is None:
            raise _intent_invalid()
        if session.username != username:
            raise _intent_invalid("Upload token belongs to another user")
        if session.received != session.total:
            raise _chunk_invalid("Not every chunk has been uploaded")
        parts = [session.spool / f"{index:08d}.part" for index in range(session.total)]
        missing = [part.name for part in parts if not part.exists()]
        if missing:
            raise _chunk_invalid(f"Missing chunks: {', '.join(missing[:5])}")
        merged = session.spool / "merged"
        with merged.open("wb") as out:
            for part in parts:
                with part.open("rb") as source:
                    shutil.copyfileobj(source, out)
                part.unlink()
        self._chunks.pop(token, None)
        return ChunkedUpload(
            sandbox_id=session.sandbox_id,
            directory=session.directory,
            filename_hint=session.filename_hint,
            path=merged,
            spool=session.spool,
        )

    def _discard(self, token: str) -> None:
        session = self._chunks.pop(token, None)
        if session is not None:
            shutil.rmtree(session.spool, ignore_errors=True)

    def _purge(self) -> None:
        now = time.monotonic()
        for key in [key for key, item in self._intents.items() if item.expires_at <= now]:
            self._intents.pop(key, None)
        for key in [key for key, item in self._chunks.items() if item.expires_at <= now]:
            self._discard(key)
