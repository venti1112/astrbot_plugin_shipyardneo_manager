"""Request-scoped user and instance selection shared by adapters and the container."""

from __future__ import annotations

from contextvars import ContextVar

current_username: ContextVar[str | None] = ContextVar("neo_username", default=None)
current_instance: ContextVar[str | None] = ContextVar("neo_instance", default=None)
