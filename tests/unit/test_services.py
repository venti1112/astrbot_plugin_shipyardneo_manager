"""Domain services against a fake gateway (no network)."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from typing import Any

from ._bootstrap import install

install()

from plugin_under_test.core.errors import NeoError  # noqa: E402
from plugin_under_test.domain.cargos import CargoService  # noqa: E402
from plugin_under_test.domain.executions import ExecutionService  # noqa: E402
from plugin_under_test.domain.files import FileService  # noqa: E402
from plugin_under_test.domain.history import HistoryService  # noqa: E402
from plugin_under_test.domain.jobs import JobManager  # noqa: E402
from plugin_under_test.domain.ops import OpsService  # noqa: E402
from plugin_under_test.domain.profiles import ProfileService  # noqa: E402
from plugin_under_test.domain.registry import RegistryStore  # noqa: E402
from plugin_under_test.domain.sandboxes import SandboxService  # noqa: E402


def sandbox_payload(sandbox_id: str = "sbx_1", status: str = "idle") -> dict[str, Any]:
    return {
        "id": sandbox_id,
        "status": status,
        "profile": "python-default",
        "cargo_id": "crg_1",
        "capabilities": ["python", "shell", "filesystem"],
        "created_at": "2026-01-01T00:00:00Z",
        "expires_at": "2026-01-01T01:00:00Z",
        "idle_expires_at": None,
    }


class FakeGateway:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.files: dict[str, str] = {"notes/a.txt": "hello"}
        self.sandboxes: dict[str, dict[str, Any]] = {"sbx_1": sandbox_payload()}
        self.details: dict[str, dict[str, Any]] = {}
        self.shell_result: dict[str, Any] = {"success": True, "output": "", "error": "", "exit_code": 0}
        self.python_result: dict[str, Any] = {
            "success": True,
            "output": "hi\n",
            "error": "",
            "execution_id": "exe_1",
            "execution_time_ms": 12,
            "data": {"output": {"text": "hi\n", "images": []}},
        }

    def _record(self, name: str, **kwargs: Any) -> None:
        self.calls.append((name, kwargs))

    async def list_sandboxes(self, **kwargs: Any) -> dict[str, Any]:
        self._record("list_sandboxes", **kwargs)
        items = list(self.sandboxes.values())
        status = kwargs.get("status")
        if status:
            items = [item for item in items if item["status"] == status]
        return {"items": items, "next_cursor": None}

    async def get_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        self._record("get_sandbox", sandbox_id=sandbox_id)
        if sandbox_id not in self.sandboxes:
            raise NeoError("not_found", "missing")
        return self.details.get(sandbox_id, self.sandboxes[sandbox_id])

    async def create_sandbox(self, **kwargs: Any) -> dict[str, Any]:
        self._record("create_sandbox", **kwargs)
        payload = sandbox_payload("sbx_new", status="starting")
        payload["profile"] = kwargs.get("profile", "")
        self.sandboxes["sbx_new"] = payload
        return payload

    async def extend_ttl(self, sandbox_id: str, extend_by: int) -> dict[str, Any]:
        self._record("extend_ttl", sandbox_id=sandbox_id, extend_by=extend_by)
        payload = dict(self.sandboxes[sandbox_id])
        payload["expires_at"] = "2026-01-01T02:00:00Z"
        return payload

    async def keepalive(self, sandbox_id: str) -> dict[str, Any]:
        self._record("keepalive", sandbox_id=sandbox_id)
        return {"status": "ok"}

    async def stop_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        self._record("stop_sandbox", sandbox_id=sandbox_id)
        return {"status": "stopped"}

    async def delete_sandbox(self, sandbox_id: str) -> None:
        self._record("delete_sandbox", sandbox_id=sandbox_id)
        self.sandboxes.pop(sandbox_id, None)

    async def list_files(self, sandbox_id: str, path: str) -> dict[str, Any]:
        self._record("list_files", sandbox_id=sandbox_id, path=path)
        return {
            "entries": [
                {"name": "b.txt", "is_file": True, "is_dir": False, "size": 3},
                {"name": "a_dir", "is_file": False, "is_dir": True, "size": None},
                {"name": "c_dir", "type": "directory"},
            ]
        }

    async def read_file(self, sandbox_id: str, path: str) -> str:
        self._record("read_file", sandbox_id=sandbox_id, path=path)
        if path not in self.files:
            raise NeoError("file_not_found", "missing")
        return self.files[path]

    async def write_file(self, sandbox_id: str, path: str, content: str) -> None:
        self._record("write_file", sandbox_id=sandbox_id, path=path)
        self.files[path] = content

    async def delete_file(self, sandbox_id: str, path: str) -> None:
        self._record("delete_file", sandbox_id=sandbox_id, path=path)
        self.files.pop(path, None)

    async def shell_exec(self, sandbox_id: str, command: str, **kwargs: Any) -> dict[str, Any]:
        self._record("shell_exec", sandbox_id=sandbox_id, command=command, **kwargs)
        return dict(self.shell_result)

    async def python_exec(self, sandbox_id: str, code: str, **kwargs: Any) -> dict[str, Any]:
        self._record("python_exec", sandbox_id=sandbox_id, code=code, **kwargs)
        return self.python_result

    async def execution_history(self, sandbox_id: str, **kwargs: Any) -> dict[str, Any]:
        self._record("execution_history", sandbox_id=sandbox_id, **kwargs)
        return {
            "entries": [
                {
                    "id": "exe_1",
                    "exec_type": "python",
                    "success": True,
                    "execution_time_ms": 12,
                    "output": "hi\n",
                    "code": "print('hi')",
                    "session_id": "sess-1",
                    "description": None,
                },
                {
                    "id": "exe_2",
                    "exec_type": "shell",
                    "success": True,
                    "code": "mkdir -p reports",
                    "session_id": "sess-1",
                    "description": "manager:path-op",
                },
                {
                    "id": "exe_3",
                    "exec_type": "shell",
                    "success": True,
                    "code": "ls",
                    "session_id": "sess-2",
                    "description": "chat:/sbsh",
                },
            ],
            "total": 3,
        }

    async def list_cargos(self, **kwargs: Any) -> dict[str, Any]:
        self._record("list_cargos", **kwargs)
        return {"items": [{"id": "crg_1", "managed": False, "backend": "docker-volume"}], "next_cursor": None}

    async def create_cargo(self, **kwargs: Any) -> dict[str, Any]:
        self._record("create_cargo", **kwargs)
        return {"id": "crg_2", "managed": False, "backend": "docker-volume"}

    async def delete_cargo(self, cargo_id: str) -> None:
        self._record("delete_cargo", cargo_id=cargo_id)

    async def list_profiles(self, detail: bool = True) -> dict[str, Any]:
        self._record("list_profiles", detail=detail)
        return {
            "items": [
                {"id": "python-default", "capabilities": ["python", "shell", "filesystem"]},
                {"id": "browser-python", "capabilities": ["python", "browser"]},
            ]
        }

    async def gc_status(self) -> dict[str, Any]:
        self._record("gc_status")
        return {"enabled": True, "is_running": False, "interval_seconds": 60, "tasks": {}}

    async def gc_run(self, tasks: list[str] | None = None) -> dict[str, Any]:
        self._record("gc_run", tasks=tasks)
        return {"total_cleaned": 2, "total_errors": 0, "duration_ms": 5}

    async def health(self) -> dict[str, Any]:
        return {"ok": True, "status_code": 200, "latency_ms": 3, "detail": {}}


class ServiceTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.gateway = FakeGateway()
        self.dir = Path(tempfile.mkdtemp())
        self.registry = RegistryStore(self.dir / "registry.json")
        self.sandboxes = SandboxService(self.gateway, self.registry, page_size=20)


class SandboxServiceTests(ServiceTestCase):
    async def test_list_enriches_from_ledger(self) -> None:
        await self.registry.upsert("sbx_1", alias="训练环境", tags=["ml"], source="manager")
        views, cursor = await self.sandboxes.list()
        self.assertIsNone(cursor)
        self.assertEqual(views[0].alias, "训练环境")
        self.assertEqual(views[0].tags, ["ml"])

    async def test_list_aggregates_container_health_on_demand(self) -> None:
        self.gateway.sandboxes["sbx_1"]["status"] = "ready"
        self.gateway.details["sbx_1"] = {
            **sandbox_payload(status="ready"),
            "containers": [
                {
                    "name": "ship",
                    "runtime_type": "ship",
                    "status": "running",
                    "healthy": True,
                }
            ],
        }
        views, _ = await self.sandboxes.list(include_containers=True)
        self.assertEqual(len(views[0].containers or []), 1)
        self.assertEqual(views[0].containers[0].name, "ship")
        self.assertIn(("get_sandbox", {"sandbox_id": "sbx_1"}), self.gateway.calls)

    async def test_list_skips_container_aggregation_by_default(self) -> None:
        await self.sandboxes.list()
        self.assertNotIn("get_sandbox", [name for name, _ in self.gateway.calls])

    async def test_list_filters_status(self) -> None:
        self.gateway.sandboxes["sbx_2"] = sandbox_payload("sbx_2", status="ready")
        views, _ = await self.sandboxes.list(status="ready")
        self.assertEqual([view.id for view in views], ["sbx_2"])

    async def test_search_uses_ledger(self) -> None:
        await self.registry.upsert("sbx_1", alias="gpu-box", source="manager")
        views, _ = await self.sandboxes.list(query="gpu")
        self.assertEqual([view.id for view in views], ["sbx_1"])
        self.assertEqual(self.gateway.calls[-1][0], "get_sandbox")

    async def test_search_miss_skips_gateway(self) -> None:
        views, _ = await self.sandboxes.list(query="nothing")
        self.assertEqual(views, [])
        self.assertEqual(self.gateway.calls, [])

    async def test_create_registers_ledger(self) -> None:
        view = await self.sandboxes.create(alias="新环境", actuator="tester")
        self.assertEqual(view.id, "sbx_new")
        entry = await self.registry.get("sbx_new")
        self.assertEqual(entry.alias, "新环境")
        self.assertEqual(entry.source, "manager")
        self.assertEqual(entry.created_by, "tester")

    async def test_create_defaults(self) -> None:
        await self.sandboxes.create(default_profile="browser-python", default_ttl=900)
        _, kwargs = self.gateway.calls[-1]
        self.assertEqual(kwargs["profile"], "browser-python")
        self.assertEqual(kwargs["ttl"], 900)

    async def test_extend_ttl_rejects_non_positive(self) -> None:
        with self.assertRaises(NeoError):
            await self.sandboxes.extend_ttl("sbx_1", 0)

    async def test_delete_forgets_ledger(self) -> None:
        await self.registry.upsert("sbx_1", alias="x", source="manager")
        await self.sandboxes.delete("sbx_1")
        self.assertIsNone(await self.registry.get("sbx_1"))

    async def test_wait_ready_returns_terminal_state(self) -> None:
        self.gateway.sandboxes["sbx_1"]["status"] = "failed"
        view = await self.sandboxes.wait_ready("sbx_1", timeout=1)
        self.assertEqual(view.status, "failed")


class FileServiceTests(ServiceTestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.files = FileService(self.gateway, max_text_kb=1, max_upload_mb=1)

    async def test_list_builds_paths_and_sorts_directories_first(self) -> None:
        path, entries = await self.files.list("sbx_1", "data")
        self.assertEqual(path, "data")
        self.assertEqual(
            [(entry.name, entry.type) for entry in entries],
            [("a_dir", "directory"), ("c_dir", "directory"), ("b.txt", "file")],
        )
        self.assertEqual(entries[0].path, "data/a_dir")
        self.assertEqual(entries[0].size, 0)
        self.assertEqual(entries[-1].size, 3)

    async def test_read_returns_etag(self) -> None:
        result = await self.files.read("sbx_1", "./notes/a.txt")
        self.assertEqual(result.path, "notes/a.txt")
        self.assertEqual(result.content, "hello")
        self.assertEqual(len(result.etag), 12)

    async def test_read_maps_ship_error_to_not_text(self) -> None:
        async def boom(sandbox_id, path):
            raise NeoError("ship_error", "Ship request failed: 400")

        self.gateway.read_file = boom  # type: ignore[assignment]
        with self.assertRaises(NeoError) as ctx:
            await self.files.read("sbx_1", "logo.png")
        self.assertEqual(ctx.exception.code, "not_text")

    async def test_read_rejects_large_file(self) -> None:
        self.gateway.files["big.txt"] = "x" * (17 * 1024)
        with self.assertRaises(NeoError) as ctx:
            await self.files.read("sbx_1", "big.txt")
        self.assertEqual(ctx.exception.code, "too_large")

    async def test_write_with_matching_etag(self) -> None:
        current = await self.files.read("sbx_1", "notes/a.txt")
        saved = await self.files.write("sbx_1", "notes/a.txt", "updated", etag=current.etag)
        self.assertEqual(saved.content, "updated")
        self.assertNotEqual(saved.etag, current.etag)

    async def test_write_with_stale_etag(self) -> None:
        with self.assertRaises(NeoError) as ctx:
            await self.files.write("sbx_1", "notes/a.txt", "updated", etag="deadbeefcafe")
        self.assertEqual(ctx.exception.code, "stale_file")

    async def test_write_new_file_with_etag_is_stale(self) -> None:
        with self.assertRaises(NeoError):
            await self.files.write("sbx_1", "notes/new.txt", "x", etag="deadbeefcafe")

    async def test_delete_root_refused(self) -> None:
        with self.assertRaises(NeoError):
            await self.files.delete("sbx_1", ".")

    async def test_create_file_writes_content(self) -> None:
        created = await self.files.create_path("sbx_1", "notes/new.md", content="hi")
        self.assertEqual(created.path, "notes/new.md")
        self.assertEqual(self.files._gateway.files["notes/new.md"], "hi")
        command = [call for call in self.gateway.calls if call[0] == "shell_exec"][-1][1]["command"]
        self.assertIn("mkdir -p", command)
        self.assertIn("test ! -e", command)

    async def test_create_file_conflict(self) -> None:
        self.gateway.shell_result = {"success": False, "output": "", "error": "", "exit_code": 4}
        with self.assertRaises(NeoError) as ctx:
            await self.files.create_path("sbx_1", "notes/a.txt")
        self.assertEqual(ctx.exception.code, "conflict")

    async def test_create_directory(self) -> None:
        created = await self.files.create_path("sbx_1", "reports", kind="directory")
        self.assertEqual(created, "reports")
        command = [call for call in self.gateway.calls if call[0] == "shell_exec"][-1][1]["command"]
        self.assertIn("mkdir -p", command)

    async def test_create_requires_shell_capability(self) -> None:
        self.gateway.sandboxes["sbx_1"]["capabilities"] = ["python", "filesystem"]
        with self.assertRaises(NeoError) as ctx:
            await self.files.create_path("sbx_1", "x.txt")
        self.assertEqual(ctx.exception.code, "capability_not_supported")

    async def test_rename_ok(self) -> None:
        result = await self.files.rename_path("sbx_1", "notes/a.txt", "notes/b.txt")
        self.assertEqual(result, {"from": "notes/a.txt", "to": "notes/b.txt"})
        command = [call for call in self.gateway.calls if call[0] == "shell_exec"][-1][1]["command"]
        self.assertIn("mv --", command)

    async def test_rename_missing_source(self) -> None:
        self.gateway.shell_result = {"success": False, "output": "", "error": "", "exit_code": 3}
        with self.assertRaises(NeoError) as ctx:
            await self.files.rename_path("sbx_1", "ghost.txt", "b.txt")
        self.assertEqual(ctx.exception.code, "file_not_found")

    async def test_rename_target_exists(self) -> None:
        self.gateway.shell_result = {"success": False, "output": "", "error": "", "exit_code": 4}
        with self.assertRaises(NeoError) as ctx:
            await self.files.rename_path("sbx_1", "a.txt", "b.txt")
        self.assertEqual(ctx.exception.code, "conflict")

    async def test_rename_same_path_rejected(self) -> None:
        with self.assertRaises(NeoError):
            await self.files.rename_path("sbx_1", "a.txt", "./a.txt")

    async def test_upload_rejects_oversize(self) -> None:
        with self.assertRaises(NeoError) as ctx:
            await self.files.upload(
                "sbx_1", directory=".", filename="big.bin", content=b"x" * (1024 * 1024 + 1)
            )
        self.assertEqual(ctx.exception.code, "too_large")


class ExecutionTests(ServiceTestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.jobs = JobManager(concurrency=2)
        self.executions = ExecutionService(self.gateway, self.jobs)

    async def asyncTearDown(self) -> None:
        await self.jobs.aclose()

    async def _drain(self, job_id: str) -> Any:
        for _ in range(100):
            view = self.jobs.get(job_id)
            if view.status not in {"pending", "running"}:
                return view
            await asyncio.sleep(0.01)
        raise AssertionError("job did not finish")

    async def test_python_job_normalizes_output(self) -> None:
        view = await self.executions.run_python("sbx_1", code="print('hi')", timeout=5)
        done = await self._drain(view.id)
        self.assertEqual(done.status, "succeeded")
        self.assertEqual(done.result["output"], "hi\n")
        self.assertEqual(done.result["execution_id"], "exe_1")

    async def test_empty_code_rejected(self) -> None:
        with self.assertRaises(NeoError):
            await self.executions.run_python("sbx_1", code="   ")

    async def test_timeout_bounds(self) -> None:
        with self.assertRaises(NeoError):
            await self.executions.run_shell("sbx_1", command="ls", timeout=999)

    async def test_console_execution_is_tagged(self) -> None:
        view = await self.executions.run_shell("sbx_1", command="ls")
        await self._drain(view.id)
        _, kwargs = self.gateway.calls[-1]
        self.assertEqual(kwargs["description"], "manager:console")

    async def test_console_execution_keeps_user_description(self) -> None:
        view = await self.executions.run_python(
            "sbx_1", code="print(1)", description="check env"
        )
        await self._drain(view.id)
        _, kwargs = self.gateway.calls[-1]
        self.assertEqual(kwargs["description"], "manager:console check env")

    async def test_shell_defaults_cwd_none(self) -> None:
        view = await self.executions.run_shell("sbx_1", command="ls")
        await self._drain(view.id)
        name, kwargs = self.gateway.calls[-1]
        self.assertEqual(name, "shell_exec")
        self.assertIsNone(kwargs["cwd"])
        self.assertEqual(kwargs["timeout"], 30)


class OpsTests(ServiceTestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.jobs = JobManager(concurrency=1)
        self.settings = type(
            "S",
            (),
            {"active": type("I", (), {"public": lambda self: {"id": "default"}})()},
        )()
        self.ops = OpsService(self.gateway, self.sandboxes, self.jobs, self.settings)  # type: ignore[arg-type]

    async def asyncTearDown(self) -> None:
        await self.jobs.aclose()

    async def test_gc_default_uses_safe_tasks(self) -> None:
        result = await self.ops.gc_run()
        self.assertEqual(result["total_cleaned"], 2)
        self.assertEqual(
            self.gateway.calls[-1][1]["tasks"],
            ["expired_sandbox", "orphan_cargo", "orphan_container"],
        )

    async def test_gc_idle_session_requires_flag(self) -> None:
        with self.assertRaises(NeoError) as ctx:
            await self.ops.gc_run(tasks=["idle_session"])
        self.assertEqual(ctx.exception.code, "idle_session_requires_confirmation")

    async def test_gc_idle_session_allowed_with_flag(self) -> None:
        await self.ops.gc_run(tasks=["idle_session"], include_idle=True)
        self.assertEqual(self.gateway.calls[-1][1]["tasks"], ["idle_session"])

    async def test_gc_rejects_unknown_task(self) -> None:
        with self.assertRaises(NeoError):
            await self.ops.gc_run(tasks=["nuke_everything"])

    async def test_overview_counts_and_expiring(self) -> None:
        self.gateway.sandboxes["sbx_2"] = sandbox_payload("sbx_2", status="ready")
        overview = await self.ops.overview()
        self.assertEqual(overview.total, 2)
        self.assertEqual(overview.counts["ready"], 1)
        self.assertTrue(overview.health["ok"])
        self.assertIsNotNone(overview.gc)


class HistoryAndMiscTests(ServiceTestCase):
    async def test_history_list_maps_entries(self) -> None:
        history = HistoryService(self.gateway)
        entries, total = await history.list("sbx_1", limit=10)
        self.assertEqual(total, 3)
        self.assertEqual(entries[0].exec_type, "python")
        self.assertTrue(entries[0].success)
        self.assertEqual(entries[0].source, "agent")

    async def test_history_classifies_sources(self) -> None:
        history = HistoryService(self.gateway)
        entries, _ = await history.list("sbx_1", limit=10)
        self.assertEqual([entry.source for entry in entries], ["agent", "manager", "chat"])

    async def test_history_filters_by_source(self) -> None:
        history = HistoryService(self.gateway)
        entries, total = await history.list("sbx_1", source="manager")
        self.assertEqual(total, 1)
        self.assertEqual(entries[0].id, "exe_2")

    async def test_history_filters_by_session(self) -> None:
        history = HistoryService(self.gateway)
        entries, total = await history.list("sbx_1", session_id="sess-2")
        self.assertEqual(total, 1)
        self.assertEqual(entries[0].id, "exe_3")

    async def test_history_session_filter_paginates_locally(self) -> None:
        history = HistoryService(self.gateway)
        entries, total = await history.list("sbx_1", session_id="sess-1", limit=1, offset=1)
        self.assertEqual(total, 2)
        self.assertEqual([entry.id for entry in entries], ["exe_2"])

    async def test_cargo_list_defaults_to_external(self) -> None:
        cargos = CargoService(self.gateway)
        items, cursor = await cargos.list()
        self.assertIsNone(cursor)
        self.assertFalse(items[0].managed)

    async def test_cargo_size_bounds(self) -> None:
        cargos = CargoService(self.gateway)
        with self.assertRaises(NeoError):
            await cargos.create(size_limit_mb=0)

    async def test_profiles_browser_filter(self) -> None:
        profiles = ProfileService(self.gateway)
        self.assertEqual(await profiles.browser_profiles(), ["browser-python"])


if __name__ == "__main__":
    unittest.main()
