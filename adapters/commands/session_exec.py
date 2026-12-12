"""Session-scoped one-shot execution used by ``/sbsh`` and ``/sbpy``.

It targets the sandbox bound to the current session, so whatever runs here
shares the Agent's workspace and can disturb its running task.
"""

from __future__ import annotations

from typing import Any

from ...core.errors import NeoError
from ...core.i18n import t
from ..integrations.astrbot_probe import find_binding

MAX_OUTPUT_CHARS = 1800
DEFAULT_TIMEOUT = 30


def command_body(message: str, name: str) -> str:
    """Return everything after the command name, verbatim.

    Only the first whitespace run is consumed; every following character
    (including further spaces, quotes, pipes, and newlines) belongs to the
    command. No ``--timeout`` style flag is parsed, so commands may freely use
    their own flags.
    """
    text = message or ""
    parts = text.split(None, 1)
    if len(parts) < 2:
        return ""
    head = parts[0].lstrip("/")
    if head != name:
        return text
    return parts[1]


def _clip(text: str, locale: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    return text[:MAX_OUTPUT_CHARS] + "\n" + t(
        locale,
        "cmdext.truncated",
        default="… ({count} chars truncated; use the console for the full output)",
        count=len(text) - MAX_OUTPUT_CHARS,
    )


async def run_in_session(
    app: Any,
    locale: str,
    *,
    session_id: str | None,
    source: str,
    kind: str,
    actor: str,
) -> str:
    """Execute in the sandbox bound to ``session_id`` and format the result."""
    body = source or ""
    timeout = DEFAULT_TIMEOUT
    usage_key = "cmdext.usage_shell" if kind == "shell" else "cmdext.usage_python"
    if not body.strip():
        return t(locale, usage_key)

    if app.settings.read_only:
        return t(locale, "error.read_only") + "\n" + t(locale, "hint.read_only")

    binding = find_binding(session_id)
    if binding is None:
        return t(locale, "cmdext.no_binding")
    sandbox_id = binding.get("sandbox_id")
    if not sandbox_id:
        return t(locale, "cmdext.not_ready", booter=binding.get("booter") or "-")

    runtime = app.runtime_for_endpoint(binding.get("endpoint"))
    try:
        if kind == "shell":
            payload = await runtime.gateway.shell_exec(
                sandbox_id,
                body,
                timeout=timeout,
                description="chat:/sbsh",
                tags="chat,shell",
            )
        else:
            payload = await runtime.gateway.python_exec(
                sandbox_id,
                body,
                timeout=timeout,
                description="chat:/sbpy",
                tags="chat,python",
            )
    except NeoError as exc:
        try:
            await app.audit.record(
                f"chat.{kind}",
                sandbox_id,
                actor=actor,
                result="error",
                code=exc.code,
                instance=runtime.instance.id,
            )
        except Exception:  # pragma: no cover - auditing must never break execution
            pass
        message = t(locale, f"error.{exc.code}", default=exc.message or exc.code, **exc.params)
        hint = t(locale, exc.hint_key, default="")
        suffix = f"\n{hint}" if hint else ""
        return f"✗ {message}{suffix}"

    success = bool(payload.get("success"))
    output = str(payload.get("output") or "")
    error = str(payload.get("error") or "")
    detail = output if success else (error or output)
    if not detail:
        detail = t(locale, "cmdext.empty")

    header = t(
        locale,
        "cmdext.header",
        status=t(locale, "cmdext.ok" if success else "cmdext.failed"),
        kind=kind,
        code=payload.get("exit_code") if kind == "shell" else "-",
        ms=payload.get("execution_time_ms", "-"),
        sandbox=sandbox_id,
    )

    try:
        await app.audit.record(
            f"chat.{kind}",
            sandbox_id,
            actor=actor,
            result="ok" if success else "error",
            detail={"timeout": timeout, "chars": len(body)},
            instance=runtime.instance.id,
        )
    except Exception:  # pragma: no cover - auditing must never break execution
        pass

    return f"{header}\n{_clip(detail, locale)}"
