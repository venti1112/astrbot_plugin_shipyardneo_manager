"""Audit log, janitor inspection, and batch operations."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ._bootstrap import install

install()

from plugin_under_test.core.config import Settings  # noqa: E402
from plugin_under_test.core.errors import NeoError  # noqa: E402
from plugin_under_test.core.models import ContainerView, SandboxView  # noqa: E402
from plugin_under_test.domain.audit import AuditLog  # noqa: E402
from plugin_under_test.domain.janitor import Janitor  # noqa: E402
from plugin_under_test.domain.registry import RegistryStore  # noqa: E402
from plugin_under_test.domain.sandboxes import SandboxService  # noqa: E402


def iso_in(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace(
        "+00:00", "Z"
    )


class AuditTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.path = Path(tempfile.mkdtemp()) / "audit.jsonl"
        self.log = AuditLog(self.path, max_bytes=64 * 1024, backups=2)

    async def test_records_and_tails_newest_first(self) -> None:
        await self.log.record("sandbox.create", "sbx_1", actor="alice")
        await self.log.record("sandbox.delete", "sbx_1", actor="bob", result="error", code="not_found")
        events = await self.log.tail(limit=10)
        self.assertEqual([event["action"] for event in events], ["sandbox.delete", "sandbox.create"])
        self.assertEqual(events[0]["code"], "not_found")

    async def test_filters(self) -> None:
        await self.log.record("sandbox.stop", "sbx_1", actor="alice")
        await self.log.record("cargo.create", "crg_1", actor="bob")
        self.assertEqual(len(await self.log.tail(action="cargo.create")), 1)
        self.assertEqual(len(await self.log.tail(actor="alice")), 1)
        self.assertEqual(len(await self.log.tail(text="crg_1")), 1)
        self.assertEqual(await self.log.actions(), ["cargo.create", "sandbox.stop"])

    async def test_detail_is_truncated(self) -> None:
        await self.log.record("gc.run", "gc", detail={"note": "x" * 2000})
        event = (await self.log.tail(limit=1))[0]
        self.assertLessEqual(len(event["detail"]["note"]), 500)

    async def test_rotates_when_full(self) -> None:
        for index in range(200):
            await self.log.record("sandbox.create", f"sbx_{index}", detail={"pad": "y" * 1200})
        self.assertTrue(self.path.with_suffix(".jsonl.1").is_file())

    async def test_missing_file_and_broken_lines(self) -> None:
        empty = AuditLog(Path(tempfile.mkdtemp()) / "none.jsonl")
        self.assertEqual(await empty.tail(), [])
        self.path.write_text('{"ok": 1}\nnot json\n', encoding="utf-8")
        self.assertEqual(len(await self.log.tail()), 1)


class FakeSandboxes:
    """Read-only fake used by the janitor (returns views)."""

    def __init__(self) -> None:
        self.views: list[SandboxView] = []
        self.details: dict[str, SandboxView] = {}

    async def list(self, **kwargs: Any):
        return list(self.views), None

    async def get(self, sandbox_id: str) -> SandboxView:
        return self.details.get(sandbox_id) or SandboxView(
            id=sandbox_id, status="ready", profile="p"
        )


class FakeGateway:
    """Payload-shaped fake used by SandboxService (mirrors Bay responses)."""

    def __init__(self) -> None:
        self.fail_on: set[str] = set()
        self.deleted: list[str] = []

    @staticmethod
    def payload(sandbox_id: str) -> dict[str, Any]:
        return {"id": sandbox_id, "status": "ready", "profile": "p"}

    async def list_sandboxes(self, **kwargs: Any) -> dict[str, Any]:
        return {"items": [], "next_cursor": None}

    async def get_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        if sandbox_id in self.fail_on:
            raise NeoError("not_found", "missing")
        return self.payload(sandbox_id)

    async def stop_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        if sandbox_id in self.fail_on:
            raise NeoError("not_found", "missing")
        return {"status": "stopped"}

    async def delete_sandbox(self, sandbox_id: str) -> None:
        if sandbox_id in self.fail_on:
            raise NeoError("not_found", "missing")
        self.deleted.append(sandbox_id)

    async def keepalive(self, sandbox_id: str) -> dict[str, Any]:
        if sandbox_id in self.fail_on:
            raise NeoError("not_found", "missing")
        return {"status": "ok"}

    async def extend_ttl(self, sandbox_id: str, extend_by: int) -> dict[str, Any]:
        if sandbox_id in self.fail_on:
            raise NeoError("sandbox_expired", "expired")
        return self.payload(sandbox_id)


class FakeOps:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def gc_status(self):
        if self.fail:
            raise NeoError("network_error", "unreachable")
        return {"enabled": True}


class BatchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.registry = RegistryStore(Path(tempfile.mkdtemp()) / "registry.json")
        self.gateway = FakeGateway()
        self.service = SandboxService(self.gateway, self.registry)  # type: ignore[arg-type]

    async def test_stop_all_ok(self) -> None:
        results = await self.service.batch("stop", ["sbx_1", "sbx_2"])
        self.assertTrue(all(item["ok"] for item in results))

    async def test_partial_failure_is_reported(self) -> None:
        self.gateway.fail_on = {"sbx_2"}
        results = await self.service.batch("delete", ["sbx_1", "sbx_2"])
        by_id = {item["id"]: item for item in results}
        self.assertTrue(by_id["sbx_1"]["ok"])
        self.assertFalse(by_id["sbx_2"]["ok"])
        self.assertEqual(by_id["sbx_2"]["code"], "not_found")

    async def test_rejects_unknown_action(self) -> None:
        with self.assertRaises(NeoError):
            await self.service.batch("nuke", ["sbx_1"])

    async def test_ttl_requires_positive_value(self) -> None:
        with self.assertRaises(NeoError):
            await self.service.batch("ttl", ["sbx_1"], extend_by=0)

    async def test_empty_selection_rejected(self) -> None:
        with self.assertRaises(NeoError):
            await self.service.batch("stop", [])


class JanitorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.sandboxes = FakeSandboxes()
        self.ops = FakeOps()
        self.sent: list[str] = []

        async def notify(text: str) -> bool:
            self.sent.append(text)
            return True

        self.settings = Settings(
            janitor_enabled=False,
            janitor_interval=300,
            alert_umo="webchat:FriendMessage:test",
            alert_ttl_seconds=600,
            alert_idle_seconds=1800,
            alert_cooldown_seconds=3600,
        )
        self.janitor = Janitor(
            sandboxes=self.sandboxes,  # type: ignore[arg-type]
            ops=self.ops,  # type: ignore[arg-type]
            settings=self.settings,
            state_path=self.dir / "janitor_state.json",
            notify=notify,
        )

    async def test_ttl_alert_and_cooldown(self) -> None:
        self.sandboxes.views = [
            SandboxView(id="sbx_1", status="ready", profile="p", expires_at=iso_in(300), alias="demo")
        ]
        first = await self.janitor.run_once()
        self.assertEqual(len(first["alerts"]), 1)
        self.assertEqual(first["alerts"][0]["kind"], "ttl")
        self.assertTrue(first["notified"])
        self.assertEqual(len(self.sent), 1)

        second = await self.janitor.run_once()
        self.assertEqual(len(second["alerts"]), 1)
        self.assertFalse(second["notified"], "cooldown should suppress the repeat push")

    async def test_no_alert_when_nothing_wrong(self) -> None:
        self.sandboxes.views = [
            SandboxView(id="sbx_1", status="ready", profile="p", expires_at=iso_in(7200))
        ]
        result = await self.janitor.run_once()
        self.assertEqual(result["alerts"], [])
        self.assertEqual(self.sent, [])

    async def test_health_requires_three_strikes(self) -> None:
        view = SandboxView(id="sbx_1", status="ready", profile="p", expires_at=iso_in(7200))
        self.sandboxes.views = [view]
        self.sandboxes.details["sbx_1"] = SandboxView(
            id="sbx_1",
            status="ready",
            profile="p",
            containers=[ContainerView(name="ship", runtime_type="ship", status="running", healthy=False)],
        )
        first = await self.janitor.run_once()
        self.assertFalse([a for a in first["alerts"] if a["kind"] == "health"])
        second = await self.janitor.run_once()
        self.assertFalse([a for a in second["alerts"] if a["kind"] == "health"])
        third = await self.janitor.run_once()
        self.assertTrue([a for a in third["alerts"] if a["kind"] == "health"])

    async def test_healthy_container_resets_strikes(self) -> None:
        self.sandboxes.views = [
            SandboxView(id="sbx_1", status="ready", profile="p", expires_at=iso_in(7200))
        ]
        self.sandboxes.details["sbx_1"] = SandboxView(
            id="sbx_1",
            status="ready",
            profile="p",
            containers=[ContainerView(name="ship", runtime_type="ship", status="running", healthy=True)],
        )
        await self.janitor.run_once()
        state = json.loads((self.dir / "janitor_state.json").read_text(encoding="utf-8"))
        self.assertEqual(state.get("health_strikes"), {})

    async def test_idle_orphan_alert(self) -> None:
        self.sandboxes.views = [
            SandboxView(
                id="sbx_1",
                status="idle",
                profile="p",
                idle_expires_at=iso_in(-3600),
            )
        ]
        result = await self.janitor.run_once()
        self.assertTrue([a for a in result["alerts"] if a["kind"] == "idle"])

    async def test_gc_failure_is_reported(self) -> None:
        self.ops.fail = True
        result = await self.janitor.run_once()
        self.assertTrue([a for a in result["alerts"] if a["kind"] == "gc"])

    async def test_status_reports_last_run(self) -> None:
        await self.janitor.run_once()
        status = await self.janitor.status()
        self.assertIsNotNone(status["last_run"])
        self.assertEqual(status["interval_seconds"], 300)

    async def test_no_push_without_umo(self) -> None:
        self.janitor._settings = Settings(alert_umo="")
        self.sandboxes.views = [
            SandboxView(id="sbx_1", status="ready", profile="p", expires_at=iso_in(60))
        ]
        result = await self.janitor.run_once()
        self.assertTrue(result["alerts"])
        self.assertFalse(result["notified"])
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
