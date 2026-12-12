"""Web adapter plumbing: error translation, auth guards, parameter parsing."""

from __future__ import annotations

import functools
import re
from collections.abc import Awaitable, Callable
from typing import Any

from astrbot.api import logger as astrbot_logger
from astrbot.api.web import error_response, request

from ...core.context import current_instance, current_username
from ...core.errors import NeoError, read_only
from ...core.i18n import t

_SID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

Handler = Callable[..., Awaitable[Any]]


def validate_id(value: str | None, *, kind: str) -> str:
    """Validate an opaque Bay identifier used in a route path."""
    if not value or not _SID_RE.match(value):
        raise NeoError("validation_error", f"Invalid {kind} id", params={"kind": kind})
    return value


def current_locale() -> str:
    """Resolve the dashboard locale from the request headers."""
    try:
        raw = request.headers.get("Accept-Language", "")
    except RuntimeError:
        return "zh-CN"
    first = raw.split(",", 1)[0].split(";", 1)[0].strip()
    return first or "zh-CN"


def api_handler(func: Handler) -> Handler:
    """Translate :class:`NeoError` into the AstrBot error envelope."""

    @functools.wraps(func)
    async def wrapper(self, *args: Any, **kwargs: Any) -> Any:
        username = request.username
        instance_token = current_instance.set(
            getattr(self.app, "instance_for", lambda _u: None)(username)
        )
        username_token = current_username.set(username)
        try:
            return await func(self, *args, **kwargs)
        except NeoError as exc:
            return self.fail(exc)
        except Exception as exc:  # pragma: no cover - defensive
            astrbot_logger.error(
                "Shipyard Neo manager web API crashed in %s: %s",
                func.__name__,
                exc,
                exc_info=True,
            )
            return error_response(
                t(current_locale(), "error.internal_error", default="Internal error"),
                status_code=500,
            )
        finally:
            current_instance.reset(instance_token)
            current_username.reset(username_token)

    return wrapper


def render_error(exc: NeoError) -> dict[str, Any]:
    """Build a user-facing message combining the error text and its hint."""
    message = t(current_locale(), f"error.{exc.code}", default="") or exc.message or exc.code
    if exc.params:
        try:
            message = message.format(**exc.params)
        except (KeyError, IndexError, ValueError):
            pass
    hint = t(current_locale(), exc.hint_key, default="")
    return {
        "message": f"{message} — {hint}" if hint else message,
        "status": exc.status,
        "code": exc.code,
        "details": exc.details,
    }


class GuardMixin:
    """Shared helpers for route mixins."""

    def t(self, key: str, *, default: str | None = None, **params: Any) -> str:
        """Translate in the current dashboard locale."""
        return t(current_locale(), key, default=default, **params)

    def fail(self, exc: NeoError):
        """Return a bridge-friendly error response."""
        payload = render_error(exc)
        return error_response(
            payload["message"],
            status_code=payload["status"] if 400 <= payload["status"] <= 599 else 400,
            data={"code": payload["code"], "details": payload["details"]},
        )

    def require_write(self) -> str | None:
        """Ensure the current dashboard user may mutate state."""
        username = request.username
        if self.app.settings.read_only:
            raise read_only()
        return username

    def require_settings_write(self) -> str | None:
        """Allow settings changes even in read-only mode."""
        return request.username

    def query_int(self, name: str, default: int, *, minimum: int, maximum: int) -> int:
        """Read a bounded integer query parameter."""
        raw = request.query.get(name)
        if raw is None or raw == "":
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise NeoError("validation_error", f"{name} must be an integer") from None
        return max(minimum, min(maximum, value))

    def query_str(self, name: str, default: str | None = None) -> str | None:
        """Read a trimmed string query parameter."""
        raw = request.query.get(name)
        if raw is None:
            return default
        value = raw.strip()
        return value or default

    async def body(self) -> dict[str, Any]:
        """Read a JSON object body, rejecting non-object payloads."""
        payload = await request.json(default={})
        if not isinstance(payload, dict):
            raise NeoError("validation_error", "Request body must be a JSON object")
        return payload
