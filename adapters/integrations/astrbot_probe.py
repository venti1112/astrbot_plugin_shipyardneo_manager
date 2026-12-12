"""Optional probe into AstrBot's live sandbox bindings.

AstrBot keeps a process-local ``session_booter`` map from session UMO to booter.
The sandbox id is not on a uniform attribute: ``ShipyardNeoBooter`` exposes it as
``booter.sandbox.id`` while other booters may use ``sandbox_id`` or a container
id. This module resolves all of them defensively and never raises when the host
internals change.
"""

from __future__ import annotations

import importlib
from typing import Any, Callable, Mapping

_CANDIDATE_MODULES = (
    "astrbot.core.astr_agent_runtime.computer.computer_client",
    "astrbot.core.computer.computer_client",
)

_module_cache: Any = None
_module_error = ""

_ID_ATTRS = ("sandbox_id", "_sandbox_id", "container_id")
_SANDBOX_ATTRS = ("sandbox", "_sandbox", "container")


def _sandbox_id(booter: Any) -> str | None:
    for attr in _ID_ATTRS:
        value = getattr(booter, attr, None)
        if isinstance(value, str) and value:
            return value
    for attr in _SANDBOX_ATTRS:
        holder = getattr(booter, attr, None)
        value = getattr(holder, "id", None)
        if isinstance(value, str) and value:
            return value
    return None


def _profile(booter: Any) -> str | None:
    for attr in ("_profile", "profile"):
        value = getattr(booter, attr, None)
        if isinstance(value, str) and value:
            return value
    return None


def _load_host_module() -> Any:
    """Import the host module once, remembering the failure reason."""
    global _module_cache, _module_error
    if _module_cache is not None:
        return _module_cache
    for path in _CANDIDATE_MODULES:
        try:
            _module_cache = importlib.import_module(path)
            _module_error = ""
            return _module_cache
        except Exception as exc:  # noqa: BLE001 - host internals may move
            _module_error = f"{path}: {type(exc).__name__}: {exc}"
    return None


def _binding(
    session_id: str,
    booter: Any,
    config_resolver: Callable[[str], Mapping[str, Any] | None] | None = None,
) -> dict[str, Any]:
    item = {
        "session_id": session_id,
        "sandbox_id": _sandbox_id(booter),
        "profile": _profile(booter),
        "endpoint": getattr(booter, "_endpoint_url", None),
        "booter": type(booter).__name__,
        "ready": bool(getattr(booter, "_sandbox", None) is not None),
        "config_id": "",
        "config_name": "",
    }
    if callable(config_resolver):
        try:
            info = config_resolver(session_id)
        except Exception:
            info = None
        if isinstance(info, Mapping):
            item["config_id"] = str(info.get("id") or "")
            item["config_name"] = str(info.get("name") or "")
    return item


def find_binding(session_id: str | None) -> dict[str, Any] | None:
    """Resolve the sandbox bound to one AstrBot session, if any."""
    if not session_id:
        return None
    module = _load_host_module()
    if module is None:
        return None
    booters = getattr(module, "session_booter", None)
    if not isinstance(booters, dict):
        return None
    booter = booters.get(session_id)
    if booter is None:
        return None
    return _binding(session_id, booter)


def collect(
    config_resolver: Callable[[str], Mapping[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Return current session→sandbox bindings, or an availability report."""
    module = _load_host_module()
    if module is None:
        return {
            "available": False,
            "sessions": 0,
            "bindings": [],
            "error": _module_error,
        }

    booters = getattr(module, "session_booter", None)
    if not isinstance(booters, dict):
        return {
            "available": False,
            "sessions": 0,
            "bindings": [],
            "error": "session_booter map not found in host module",
        }

    bindings = [
        _binding(session_id, booter, config_resolver)
        for session_id, booter in list(booters.items())
    ]
    return {
        "available": True,
        "sessions": len(bindings),
        "bindings": bindings,
        "error": "",
    }
