"""Browser automation service and the SSE stream."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from typing import Any

from ._bootstrap import install

install()

from plugin_under_test.core.errors import NeoError  # noqa: E402
from plugin_under_test.domain.audit import AuditLog  # noqa: E402
from plugin_under_test.domain.browser import BrowserService  # noqa: E402
from plugin_under_test.domain.jobs import JobManager  # noqa: E402
from plugin_under_test.adapters.web.sse import event_stream  # noqa: E402


class FakeGateway:
    def __init__(self) -> None:
        self.payload: dict[str, Any] = {
            "success": True,
            "output": "ok\n",
            "error": None,
            "exit_code": 0,
            "execution_id": "exec-1",
            "execution_time_ms": 25,
        }
        self.batch_payload: dict[str, Any] = {
            "success": True,
            "results": [
                {"cmd": "goto x", "stdout": "opened", "stderr": "", "exit_code": 0, "step_index": 0},
                {"cmd": "screenshot", "stdout": "saved", "stderr": "", "exit_code": 0, "step_index": 1},
            ],
            "total_steps": 2,
            "completed_steps": 2,
            "execution_id": "exec-2",
            "execution_time_ms": 40,
        }
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.detail: dict[str, Any] = {
            "id": "sbx_1",
            "status": "ready",
            "profile": "browser-python",
            "capabilities": ["browser", "filesystem", "python", "shell"],
        }

    async def get_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        self.calls.append(("detail", {"sandbox_id": sandbox_id}))
        return dict(self.detail)

    async def browser_exec(self, sandbox_id: str, cmd: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("exec", {"sandbox_id": sandbox_id, "cmd": cmd, **kwargs}))
        return dict(self.payload)

    async def browser_exec_batch(
        self, sandbox_id: str, commands: list[str], **kwargs: Any
    ) -> dict[str, Any]:
        self.calls.append(("batch", {"sandbox_id": sandbox_id, "commands": commands, **kwargs}))
        return dict(self.batch_payload)

    async def download_file(self, sandbox_id: str, path: str) -> tuple[bytes, str]:
        self.calls.append(("download", {"sandbox_id": sandbox_id, "path": path}))
        return b"png-bytes", "screenshot.png"

    async def delete_file(self, sandbox_id: str, path: str) -> None:
        self.calls.append(("delete", {"sandbox_id": sandbox_id, "path": path}))


class BrowserServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.gateway = FakeGateway()
        self.jobs = JobManager(concurrency=2)
        self.service = BrowserService(self.gateway, self.jobs)  # type: ignore[arg-type]

    async def asyncTearDown(self) -> None:
        await self.jobs.aclose()

    async def _drain(self, job_id: str) -> Any:
        for _ in range(200):
            view = self.jobs.get(job_id)
            if view.status not in {"pending", "running"}:
                return view
            await asyncio.sleep(0.01)
        raise AssertionError("job did not finish")

    async def test_single_command(self) -> None:
        view = await self.service.run("sbx_1", cmd="goto https://example.com", timeout=30)
        done = await self._drain(view.id)
        self.assertEqual(done.status, "succeeded")
        self.assertEqual(done.result["execution_id"], "exec-1")
        call = self.gateway.calls[-1]
        self.assertEqual(call[0], "exec")
        self.assertEqual(call[1]["cmd"], "goto https://example.com")
        self.assertEqual(call[1]["description"], "manager:console")

    async def test_empty_command_rejected(self) -> None:
        with self.assertRaises(NeoError):
            await self.service.run("sbx_1", cmd="   ")

    async def test_profile_without_browser_is_rejected_early(self) -> None:
        self.gateway.detail = {
            "id": "sbx_1",
            "status": "ready",
            "profile": "python-default",
            "capabilities": ["filesystem", "python", "shell"],
        }
        with self.assertRaises(NeoError) as ctx:
            await self.service.run("sbx_1", cmd="goto https://example.com")
        self.assertEqual(ctx.exception.code, "capability_not_supported")

    async def test_screenshot_returns_inline_data_url(self) -> None:
        result = await self.service.screenshot("sbx_1")
        self.assertEqual(result["content_type"], "image/png")
        self.assertTrue(result["data_url"].startswith("data:image/png;base64,"))
        commands = [call for call in self.gateway.calls if call[0] == "exec"]
        self.assertIn("screenshot /workspace/", commands[-1][1]["cmd"])
        self.assertIn("delete", [call[0] for call in self.gateway.calls])

    async def test_timeout_bounds(self) -> None:
        with self.assertRaises(NeoError):
            await self.service.run("sbx_1", cmd="goto x", timeout=999)

    async def test_batch_aggregates_output(self) -> None:
        view = await self.service.run_batch("sbx_1", commands=["goto x", "screenshot"])
        done = await self._drain(view.id)
        self.assertEqual(done.status, "succeeded")
        self.assertIn("$ goto x", done.result["output"])
        self.assertIn("$ screenshot", done.result["output"])
        self.assertEqual(done.result["total_steps"], 2)
        self.assertEqual(len(done.result["steps"]), 2)

    async def test_batch_rejects_empty_list(self) -> None:
        with self.assertRaises(NeoError):
            await self.service.run_batch("sbx_1", commands=[" "])

    async def test_batch_limits_size(self) -> None:
        with self.assertRaises(NeoError):
            await self.service.run_batch("sbx_1", commands=[f"cmd{i}" for i in range(21)])


class EventStreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.jobs = JobManager(concurrency=2)
        self.audit = AuditLog(Path(tempfile.mkdtemp()) / "audit.jsonl")

    async def asyncTearDown(self) -> None:
        await self.jobs.aclose()

    async def test_job_transition_is_pushed(self) -> None:
        started = asyncio.Event()

        async def runner() -> dict[str, Any]:
            started.set()
            await asyncio.sleep(0.1)
            return {"ok": True}

        view = await self.jobs.submit("python", "sbx_1", runner)
        await started.wait()

        stream = event_stream(self.jobs, self.audit, interval=0.01)
        first = await asyncio.wait_for(stream.__anext__(), timeout=2)
        self.assertIn("keepalive", first)

        await asyncio.sleep(0.15)
        frame = None
        for _ in range(10):
            frame = await asyncio.wait_for(stream.__anext__(), timeout=2)
            if '"type": "job"' in frame:
                break
        await stream.aclose()
        self.assertIsNotNone(frame)
        self.assertIn(view.id, frame)
        self.assertIn('"succeeded"', frame)

    async def test_audit_instance_filter(self) -> None:
        stream = event_stream(self.jobs, self.audit, instance_id="lab", interval=0.01)
        await asyncio.wait_for(stream.__anext__(), timeout=2)
        await self.audit.record("sandbox.stop", "sbx_1", actor="alice", instance="prod")
        frame = await asyncio.wait_for(stream.__anext__(), timeout=2)
        await stream.aclose()
        self.assertNotIn('"type": "audit"', frame)

    async def test_audit_records_instance(self) -> None:
        await self.audit.record("sandbox.stop", "sbx_1", actor="alice", instance="lab")
        event = (await self.audit.tail(limit=1))[0]
        self.assertEqual(event["instance"], "lab")

    async def test_audit_line_is_pushed(self) -> None:
        stream = event_stream(self.jobs, self.audit, interval=0.01)
        await asyncio.wait_for(stream.__anext__(), timeout=2)
        await self.audit.record("sandbox.stop", "sbx_1", actor="alice")

        frame = None
        for _ in range(10):
            frame = await asyncio.wait_for(stream.__anext__(), timeout=2)
            if '"type": "audit"' in frame:
                break
        await stream.aclose()
        self.assertIsNotNone(frame)
        self.assertIn("sandbox.stop", frame)

    async def test_job_carries_instance(self) -> None:
        async def runner() -> dict[str, Any]:
            return {}

        view = await self.jobs.submit("python", "sbx_1", runner, instance_id="lab")
        self.assertEqual(view.instance_id, "lab")
        self.assertEqual(self.jobs.get(view.id).instance_id, "lab")

    async def test_instance_filter_skips_other_jobs(self) -> None:
        started = asyncio.Event()

        async def runner() -> dict[str, Any]:
            started.set()
            await asyncio.sleep(0.1)
            return {}

        await self.jobs.submit("python", "sbx_1", runner, instance_id="prod")
        await started.wait()
        stream = event_stream(self.jobs, self.audit, instance_id="lab", interval=0.01)
        await asyncio.wait_for(stream.__anext__(), timeout=2)
        await asyncio.sleep(0.15)
        frame = await asyncio.wait_for(stream.__anext__(), timeout=2)
        await stream.aclose()
        self.assertNotIn('"type": "job"', frame)

    async def test_sandbox_filter_skips_other_jobs(self) -> None:
        started = asyncio.Event()

        async def runner() -> dict[str, Any]:
            started.set()
            await asyncio.sleep(0.1)
            return {}

        await self.jobs.submit("python", "sbx_other", runner)
        await started.wait()
        stream = event_stream(self.jobs, self.audit, sandbox_id="sbx_mine", interval=0.01)
        await asyncio.wait_for(stream.__anext__(), timeout=2)
        await asyncio.sleep(0.15)
        frame = await asyncio.wait_for(stream.__anext__(), timeout=2)
        await stream.aclose()
        self.assertNotIn('"type": "job"', frame)


if __name__ == "__main__":
    unittest.main()
