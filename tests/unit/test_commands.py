"""Typed chat command dispatch."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from ._bootstrap import install

install()

from plugin_under_test.adapters.commands.service import CommandService  # noqa: E402


class FakeSandboxes:
    def __init__(self) -> None:
        self.deleted: list[str] = []
        self.listed: list[dict[str, object]] = []
        self.created: list[dict[str, object]] = []

    async def list(self, status=None, limit=20):
        self.listed.append({"status": status, "limit": limit})
        return [], None

    async def delete(self, sandbox_id: str, actor: str = "") -> None:
        self.deleted.append(sandbox_id)

    async def create(self, **kwargs):
        self.created.append(kwargs)
        return SimpleNamespace(
            id="sbx_1",
            alias=kwargs.get("alias"),
            profile=kwargs.get("profile") or "python-default",
            status="starting",
            expires_at=None,
        )


class FakeOps:
    def __init__(self) -> None:
        self.runs: list[dict[str, object]] = []

    async def gc_run(self, tasks=None, include_idle: bool = False, actor: str = ""):
        self.runs.append({"tasks": tasks, "include_idle": include_idle})
        return {"total_cleaned": 1, "total_errors": 0, "duration_ms": 2}


class FakeApp:
    def __init__(self) -> None:
        self.settings = SimpleNamespace(page_size=20)
        self.instance = SimpleNamespace(
            default_ttl=3600,
            default_profile="python-default",
        )
        self.sandboxes = FakeSandboxes()
        self.ops = FakeOps()


class CommandDispatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.app = FakeApp()
        self.service = CommandService(self.app)

    async def test_rm_executes_directly(self) -> None:
        await self.service.dispatch("rm", "zh-CN", sandbox_id="sbx_1")
        self.assertEqual(self.app.sandboxes.deleted, ["sbx_1"])

    async def test_gc_run_executes_directly(self) -> None:
        await self.service.dispatch(
            "gc_run",
            "zh-CN",
            tasks="idle_session",
            include_idle=True,
        )
        self.assertEqual(
            self.app.ops.runs,
            [{"tasks": ["idle_session"], "include_idle": True}],
        )

    async def test_ls_and_new_use_typed_defaults(self) -> None:
        await self.service.dispatch("ls", "zh-CN", status="all", page=1)
        self.assertEqual(self.app.sandboxes.listed[0]["status"], None)

        await self.service.dispatch("new", "zh-CN")
        created = self.app.sandboxes.created[0]
        self.assertIsNone(created["profile"])
        self.assertEqual(created["ttl"], 3600)
        self.assertIsNone(created["alias"])


if __name__ == "__main__":
    unittest.main()
