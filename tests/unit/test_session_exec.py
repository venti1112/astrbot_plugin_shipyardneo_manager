"""Chat-scoped execution commands (/sbsh, /sbpy)."""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import patch

from ._bootstrap import install

install()

from plugin_under_test.adapters.commands import session_exec  # noqa: E402
from plugin_under_test.adapters.commands.session_exec import (  # noqa: E402
    command_body,
    run_in_session,
)


class CommandBodyTests(unittest.TestCase):
    def test_keeps_everything_after_the_name(self) -> None:
        self.assertEqual(command_body("sbsh ls -la /tmp", "sbsh"), "ls -la /tmp")

    def test_preserves_inner_spaces_and_quotes(self) -> None:
        self.assertEqual(
            command_body("sbsh echo 'a  b' | tr a-z A-Z", "sbsh"),
            "echo 'a  b' | tr a-z A-Z",
        )

    def test_preserves_newlines(self) -> None:
        source = "sbsh printf 'one\\ntwo\\n'"
        self.assertEqual(command_body(source, "sbsh"), "printf 'one\\ntwo\\n'")

    def test_keeps_command_specific_flags(self) -> None:
        self.assertEqual(
            command_body("sbpy tool.py --timeout 5", "sbpy"), "tool.py --timeout 5"
        )

    def test_empty_body(self) -> None:
        self.assertEqual(command_body("sbsh", "sbsh"), "")
        self.assertEqual(command_body("/sbsh", "sbsh"), "")

    def test_slash_prefixed_name(self) -> None:
        self.assertEqual(command_body("/sbsh uptime", "sbsh"), "uptime")

    def test_other_command_is_left_untouched(self) -> None:
        self.assertEqual(command_body("sbpy print(1)", "sbsh"), "sbpy print(1)")


class ChatActorTests(unittest.TestCase):
    @staticmethod
    def _actor(name, sender_id, group_id="", group_name=""):
        from plugin_under_test.main import ShipyardNeoManagerPlugin

        class Group:
            pass

        group = Group()
        group.group_name = group_name

        class Message:
            def __init__(self):
                self.group = group

        class Event:
            message_obj = Message()

            def get_sender_name(self):
                return name

            def get_sender_id(self):
                return sender_id

            def get_group_id(self):
                return group_id

        return ShipyardNeoManagerPlugin._chat_actor(Event())

    def test_name_and_id(self) -> None:
        self.assertEqual(self._actor("张三", "12345"), "张三 (12345)")

    def test_missing_name(self) -> None:
        self.assertEqual(self._actor("", "12345"), "unknown (12345)")

    def test_missing_id(self) -> None:
        self.assertEqual(self._actor("张三", ""), "张三")

    def test_group_with_name(self) -> None:
        self.assertEqual(
            self._actor("张三", "123", "456", "测试群"), "张三 (123) @ 测试群(456)"
        )

    def test_group_without_name(self) -> None:
        self.assertEqual(self._actor("张三", "123", "456"), "张三 (123) @ 456")


class FakeGateway:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def shell_exec(self, sandbox_id: str, command: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("shell", {"sandbox_id": sandbox_id, "command": command, **kwargs}))
        return dict(self.payload)

    async def python_exec(self, sandbox_id: str, code: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("python", {"sandbox_id": sandbox_id, "code": code, **kwargs}))
        return dict(self.payload)


class FakeAudit:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def record(self, action: str, target: str, **kwargs: Any) -> None:
        self.events.append({"action": action, "target": target, **kwargs})


class FakeSettings:
    def __init__(self, read_only: bool = False) -> None:
        self.read_only = read_only


class FakeApp:
    def __init__(self, payload: dict[str, Any], *, read_only: bool = False) -> None:
        self.gateway = FakeGateway(payload)
        self.audit = FakeAudit()
        self.settings = FakeSettings(read_only)

    def runtime_for_endpoint(self, endpoint: str | None) -> Any:
        instance = type("Instance", (), {"id": "lab"})()
        return type("Runtime", (), {"gateway": self.gateway, "instance": instance})()


BINDING = {
    "session_id": "umo",
    "sandbox_id": "sandbox-1",
    "endpoint": "http://bay:8114",
    "booter": "ShipyardNeoBooter",
    "ready": True,
}


class RunTests(unittest.IsolatedAsyncioTestCase):
    async def test_shell_success(self) -> None:
        app = FakeApp({"success": True, "output": "hi\n", "exit_code": 0, "execution_time_ms": 12})
        with patch.object(session_exec, "find_binding", return_value=BINDING):
            result = await run_in_session(
                app, "zh-CN", session_id="umo", source="echo hi", kind="shell", actor="chat:1"
            )
        self.assertIn("sandbox-1", result)
        self.assertIn("hi", result)
        self.assertEqual(app.gateway.calls[0][1]["command"], "echo hi")
        self.assertEqual(app.audit.events[-1]["action"], "chat.shell")
        self.assertEqual(app.audit.events[-1]["actor"], "chat:1")

    async def test_python_failure_shows_error(self) -> None:
        app = FakeApp({"success": False, "output": "", "error": "Traceback: boom"})
        with patch.object(session_exec, "find_binding", return_value=BINDING):
            result = await run_in_session(
                app, "zh-CN", session_id="umo", source="raise", kind="python", actor="chat:1"
            )
        self.assertIn("失败", result)
        self.assertIn("Traceback: boom", result)
        self.assertEqual(app.audit.events[-1]["result"], "error")

    async def test_no_binding_message(self) -> None:
        app = FakeApp({})
        with patch.object(session_exec, "find_binding", return_value=None):
            result = await run_in_session(
                app, "zh-CN", session_id="umo", source="ls", kind="shell", actor="chat:1"
            )
        self.assertIn("还没有可用", result)
        self.assertEqual(app.gateway.calls, [])

    async def test_binding_without_sandbox_id(self) -> None:
        app = FakeApp({})
        with patch.object(session_exec, "find_binding", return_value={**BINDING, "sandbox_id": None}):
            result = await run_in_session(
                app, "zh-CN", session_id="umo", source="ls", kind="shell", actor="chat:1"
            )
        self.assertIn("还没就绪", result)
        self.assertIn("ShipyardNeoBooter", result)

    async def test_empty_source_shows_usage(self) -> None:
        app = FakeApp({})
        result = await run_in_session(
            app, "zh-CN", session_id="umo", source="   ", kind="shell", actor="chat:1"
        )
        self.assertIn("/sbsh", result)
        self.assertEqual(app.gateway.calls, [])

    async def test_read_only_blocks(self) -> None:
        app = FakeApp({}, read_only=True)
        with patch.object(session_exec, "find_binding", return_value=BINDING):
            result = await run_in_session(
                app, "zh-CN", session_id="umo", source="ls", kind="shell", actor="chat:1"
            )
        self.assertIn("只读", result)
        self.assertEqual(app.gateway.calls, [])

    async def test_execution_error_is_audited(self) -> None:
        from plugin_under_test.core.errors import NeoError

        app = FakeApp({})

        async def boom(*args, **kwargs):
            raise NeoError("capability_not_supported", "no shell", params={"capability": "shell", "available": "python"})

        app.gateway.shell_exec = boom  # type: ignore[assignment]
        with patch.object(session_exec, "find_binding", return_value=BINDING):
            result = await run_in_session(
                app, "zh-CN", session_id="umo", source="ls", kind="shell", actor="chat:1"
            )
        self.assertIn("不支持", result)
        self.assertEqual(app.audit.events[-1]["result"], "error")
        self.assertEqual(app.audit.events[-1]["code"], "capability_not_supported")

    async def test_output_is_truncated(self) -> None:
        app = FakeApp({"success": True, "output": "x" * 5000, "exit_code": 0})
        with patch.object(session_exec, "find_binding", return_value=BINDING):
            result = await run_in_session(
                app, "zh-CN", session_id="umo", source="yes", kind="shell", actor="chat:1"
            )
        self.assertIn("字符未显示", result)
        self.assertLess(len(result), 2600)


if __name__ == "__main__":
    unittest.main()
