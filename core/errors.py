"""Unified error semantics for Bay API calls."""

from __future__ import annotations

from typing import Any, Mapping

# code -> (default HTTP status, i18n hint key)
_ERROR_SPECS: dict[str, tuple[int, str]] = {
    "not_found": (404, "hint.not_found"),
    "unauthorized": (401, "hint.unauthorized"),
    "forbidden": (403, "hint.forbidden"),
    "validation_error": (400, "hint.validation_error"),
    "invalid_path": (400, "hint.invalid_path"),
    "capability_not_supported": (400, "hint.capability_not_supported"),
    "conflict": (409, "hint.conflict"),
    "sandbox_expired": (409, "hint.sandbox_expired"),
    "sandbox_ttl_infinite": (409, "hint.sandbox_ttl_infinite"),
    "file_not_found": (404, "hint.file_not_found"),
    "quota_exceeded": (429, "hint.quota_exceeded"),
    "session_not_ready": (503, "hint.session_not_ready"),
    "ship_error": (502, "hint.ship_error"),
    "timeout": (504, "hint.timeout"),
    "internal_error": (500, "hint.internal_error"),
    "network_error": (502, "hint.network_error"),
    "too_large": (413, "hint.too_large"),
    "read_only": (403, "hint.read_only"),
    "not_configured": (503, "hint.not_configured"),
    "upload_intent_invalid": (403, "hint.upload_intent_invalid"),
    "upload_chunk_invalid": (400, "hint.upload_chunk_invalid"),
    "idle_session_requires_confirmation": (400, "hint.idle_session_requires_confirmation"),
    "job_not_found": (404, "hint.job_not_found"),
    "not_text": (415, "hint.not_text"),
    "stale_file": (409, "hint.stale_file"),
}

# Status-only fallbacks when Bay returns a body without ``error.code``.
_STATUS_CODES: dict[int, str] = {
    400: "validation_error",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    413: "too_large",
    423: "conflict",
    429: "quota_exceeded",
    500: "internal_error",
    502: "ship_error",
    503: "session_not_ready",
    504: "timeout",
}


class NeoError(Exception):
    """Base error for every manager operation."""

    def __init__(
        self,
        code: str,
        message: str | None = None,
        *,
        hint_key: str | None = None,
        status: int | None = None,
        request_id: str | None = None,
        details: Mapping[str, Any] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> None:
        spec_status, spec_hint = _ERROR_SPECS.get(code, (500, "hint.internal_error"))
        self.code = code
        self.message = message or ""
        self.hint_key = hint_key or spec_hint
        self.status = status if status is not None else spec_status
        self.request_id = request_id
        self.details = dict(details or {})
        self.params = dict(params or {})
        super().__init__(self.message or code)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe error payload."""
        return {
            "code": self.code,
            "message": self.message,
            "hint_key": self.hint_key,
            "status": self.status,
            "request_id": self.request_id,
            "details": self.details,
            "params": self.params,
        }

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"NeoError(code={self.code!r}, status={self.status}, message={self.message!r})"


def from_http(status: int, payload: Any, *, request_id: str | None = None) -> NeoError:
    """Convert a Bay error response into :class:`NeoError`."""
    code: str | None = None
    message = ""
    details: dict[str, Any] = {}
    body = payload if isinstance(payload, Mapping) else {}

    error = body.get("error")
    if isinstance(error, Mapping):
        code = str(error.get("code") or "") or None
        message = str(error.get("message") or "")
        request_id = str(error.get("request_id") or "") or request_id
        raw_details = error.get("details")
        if isinstance(raw_details, Mapping):
            details = dict(raw_details)
    elif isinstance(body.get("detail"), str):
        code = "validation_error"
        message = str(body["detail"])
    elif isinstance(body.get("detail"), list):
        code = "validation_error"
        message = "Invalid request payload"

    if not code:
        code = _STATUS_CODES.get(status, "internal_error")
    if not message:
        message = f"Bay API returned HTTP {status}"

    params: dict[str, Any] = {}
    capability = details.get("capability")
    available = details.get("available")
    if capability:
        params["capability"] = capability
    if isinstance(available, list):
        params["available"] = ", ".join(str(item) for item in available)
    if "active_sandbox_ids" in details:
        params["active_sandbox_ids"] = ", ".join(
            str(item) for item in details.get("active_sandbox_ids") or []
        )

    return NeoError(
        code,
        message,
        status=status,
        request_id=request_id,
        details=details,
        params=params,
    )


def network_error(exc: Exception, *, endpoint: str) -> NeoError:
    """Wrap a transport failure with an actionable hint."""
    return NeoError(
        "network_error",
        f"{type(exc).__name__}: {exc}",
        params={"endpoint": endpoint},
    )


def not_configured() -> NeoError:
    """Return the error used when no Bay token is available."""
    return NeoError("not_configured", "Shipyard Neo access token is missing")


def read_only() -> NeoError:
    """Return the error used when the plugin runs in read-only mode."""
    return NeoError("read_only", "This manager instance is read-only")
