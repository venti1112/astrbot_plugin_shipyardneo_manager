"""Route-level smoke tests with a stubbed app container.

These exercise the real AstrBot request proxy, JSON parsing, guards, and error
envelope without needing a Bay instance.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from ._bootstrap import install

install()

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.requests import Request  # noqa: E402

from astrbot.api.web import PluginRequest, bind_request_context  # noqa: E402

from plugin_under_test.core.config import PLUGIN_NAME, Settings  # noqa: E402
from plugin_under_test.core.errors import NeoError  # noqa: E402
from plugin_under_test.core.intents import UploadIntentStore  # noqa: E402
from plugin_under_test.adapters.web.router import ROUTES, WebApi  # noqa: E402


class StubSettings:
    page_size = 20
    read_only = False

    def public(self):
        return {"page_size": 20}


class StubInstance:
    id = "default"
    endpoint = "http://bay.test:8114"
    default_profile = "python-default"
    default_ttl = 3600

    def public(self):
        return {"id": "default", "endpoint": self.endpoint, "source_label": "test"}


class StubJobs:
    def running_count(self):
        return 0

    def list(self, limit=10):
        return []


class StubOps:
    async def overview(self):
        from plugin_under_test.core.models import OverviewView

        return OverviewView(
            generated_at="2026-01-01T00:00:00Z",
            instance=self_instance().public(),
            health={"ok": True, "latency_ms": 1},
            counts={"ready": 1},
            total=1,
        )

    async def health(self):
        return {"ok": True, "status_code": 200, "latency_ms": 1}

    async def gc_status(self):
        from plugin_under_test.core.models import GcStatusView

        return GcStatusView(enabled=True, interval_seconds=60)

    async def gc_run(self, tasks=None, include_idle=False, **kwargs):
        if tasks and "idle_session" in tasks and not include_idle:
            raise NeoError("idle_session_requires_confirmation", "needs flag")
        return {"total_cleaned": 0, "total_errors": 0, "duration_ms": 1, "results": []}


def self_instance():
    return StubInstance()


class StubSandboxes:
    def __init__(self):
        self.calls: list[tuple] = []

    async def list(self, **kwargs):
        from plugin_under_test.core.models import SandboxView

        self.calls.append(("list", kwargs))
        return [SandboxView(id="sbx_1", status="ready", profile="python-default")], None

    async def get(self, sandbox_id):
        from plugin_under_test.core.models import SandboxView

        return SandboxView(id=sandbox_id, status="ready", profile="python-default")

    async def create(self, **kwargs):
        from plugin_under_test.core.models import SandboxView

        self.calls.append(("create", kwargs))
        if kwargs.get("profile") == "boom":
            raise NeoError("capability_not_supported", "no", params={"capability": "browser", "available": "python"})
        return SandboxView(id="sbx_new", status="starting", profile=kwargs.get("profile") or "")

    async def extend_ttl(self, sandbox_id, extend_by, **kwargs):
        from plugin_under_test.core.models import SandboxView

        return SandboxView(id=sandbox_id, status="ready", profile="python-default")

    async def keepalive(self, sandbox_id, **kwargs):
        return await self.get(sandbox_id)

    async def stop(self, sandbox_id, **kwargs):
        return await self.get(sandbox_id)

    async def delete(self, sandbox_id, **kwargs):
        self.calls.append(("delete", sandbox_id))

    async def batch(self, action, ids, **kwargs):
        self.calls.append(("batch", action, ids))
        if action == "boom":
            raise NeoError("validation_error", "nope")
        return [{"id": item, "ok": True} for item in ids]


class StubFiles:
    max_upload_bytes = 32 * 1024 * 1024

    async def list(self, sandbox_id, path="."):
        from plugin_under_test.core.models import FileEntry

        return path, [FileEntry(name="a.txt", path=f"{path}/a.txt", type="file", size=1)]

    async def read(self, sandbox_id, path):
        from plugin_under_test.core.models import FileContent

        return FileContent(path=path, content="x", size=1, etag="abc123456789")

    async def write(self, sandbox_id, path, content, etag=None, **kwargs):
        from plugin_under_test.core.models import FileContent

        if etag and etag != "abc123456789":
            raise NeoError("stale_file", "stale")
        return FileContent(path=path, content=content, size=len(content), etag="new123456789")

    async def delete(self, sandbox_id, path, **kwargs):
        if not path:
            raise NeoError("invalid_path", "missing")
        return path

    async def create_path(self, sandbox_id, path, **kwargs):
        if kwargs.get("kind") == "directory":
            return path
        from plugin_under_test.core.models import FileContent

        return FileContent(path=path, content=kwargs.get("content") or "", size=0, etag="e" * 12)

    async def rename_path(self, sandbox_id, source, target, **kwargs):
        if target == "boom":
            raise NeoError("conflict", "exists")
        return {"from": source, "to": target}

    async def upload(self, sandbox_id, **kwargs):
        return {"status": "ok", "path": kwargs.get("filename")}

    async def upload_from_path(self, sandbox_id, **kwargs):
        source = kwargs.get("source_path")
        self.uploaded_bytes = source.read_bytes() if source is not None else b""
        return {"status": "ok", "path": kwargs.get("filename")}

    async def download(self, sandbox_id, path):
        return b"payload", "录屏 2026-12-10.webm"

    async def download_stream(self, sandbox_id, path):
        async def chunks():
            yield b"payload"

        return chunks(), "录屏 2026-12-10.webm", 7


class StubExecutions:
    async def run_python(self, sandbox_id, **kwargs):
        from plugin_under_test.core.models import JobView

        if not str(kwargs.get("code") or "").strip():
            raise NeoError("validation_error", "code required")
        return JobView(id="job_1", kind="python", sandbox_id=sandbox_id, status="pending")

    async def run_shell(self, sandbox_id, **kwargs):
        from plugin_under_test.core.models import JobView

        return JobView(id="job_2", kind="shell", sandbox_id=sandbox_id, status="pending")


class StubBrowser:
    async def run(self, sandbox_id, **kwargs):
        from plugin_under_test.core.models import JobView

        if not str(kwargs.get("cmd") or "").strip():
            raise NeoError("validation_error", "cmd required")
        return JobView(id="job_browser", kind="browser", sandbox_id=sandbox_id, status="pending")

    async def run_batch(self, sandbox_id, **kwargs):
        from plugin_under_test.core.models import JobView

        return JobView(
            id="job_browser_batch", kind="browser_batch", sandbox_id=sandbox_id, status="pending"
        )


class StubHistory:
    async def list(self, sandbox_id, **kwargs):
        from plugin_under_test.core.models import HistoryEntryView

        return [HistoryEntryView(id="exe_1", exec_type="python", success=True)], 1

    async def get(self, sandbox_id, execution_id):
        from plugin_under_test.core.models import HistoryEntryView

        return HistoryEntryView(id=execution_id, exec_type="python", success=True)

    async def annotate(self, sandbox_id, execution_id, **kwargs):
        from plugin_under_test.core.models import HistoryEntryView

        return HistoryEntryView(id=execution_id, exec_type="python", success=True, notes=kwargs.get("notes"))


class StubCargos:
    async def list(self, **kwargs):
        from plugin_under_test.core.models import CargoView

        return [CargoView(id="crg_1")], None

    async def create(self, **kwargs):
        from plugin_under_test.core.models import CargoView

        return CargoView(id="crg_2")

    async def delete(self, cargo_id, **kwargs):
        return None


class StubProfiles:
    async def list(self, detail=True):
        from plugin_under_test.core.models import ProfileView

        return [ProfileView(id="python-default", capabilities=["python"])]


class StubRegistry:
    async def get(self, sandbox_id):
        return None

    async def upsert(self, sandbox_id, **kwargs):
        from plugin_under_test.domain.registry import LedgerEntry

        return LedgerEntry(alias=kwargs.get("alias") or "")


class StubAudit:
    def __init__(self) -> None:
        self.path = Path(tempfile.mkdtemp()) / "audit.jsonl"
        self.events: list[dict] = []

    async def tail(self, **kwargs):
        return list(self.events)

    async def actions(self):
        return sorted({event["action"] for event in self.events})

    async def record(self, *args, **kwargs):
        return None


class StubJanitor:
    async def status(self):
        return {"enabled": True, "interval_seconds": 300, "last_alerts": []}

    async def run_once(self):
        return {"run_at": "now", "checked": 1, "alerts": [], "notified": False}


class StubApp:
    def __init__(self, *, read_only: bool = False):
        self.settings = Settings(read_only=read_only)
        self.instance = StubInstance()
        self.data_dir = Path(tempfile.mkdtemp())
        self.jobs = StubJobs()
        self.ops = StubOps()
        self.sandboxes = StubSandboxes()
        self.files = StubFiles()
        self.executions = StubExecutions()
        self.history = StubHistory()
        self.browser = StubBrowser()
        self.cargos = StubCargos()
        self.profiles = StubProfiles()
        self.registry = StubRegistry()
        self.uploads = UploadIntentStore()
        self.audit = StubAudit()
        self.janitor = StubJanitor()
        self.instances = (self.instance,)
        self.selected_instance = self.instance.id
        self.applied_settings: dict[str, Any] = {}
        self.reset_called = False
        self.managed: dict[str, dict[str, Any]] = {}

    def instance_for(self, username):
        return self.selected_instance

    def select_instance(self, username, instance_id):
        if instance_id != self.instance.id:
            raise KeyError(instance_id)
        self.selected_instance = instance_id
        return instance_id

    def settings_payload(self):
        values = self.settings.public()
        values.update(
            {
                "endpoint": self.instance.endpoint,
                "default_profile": self.instance.default_profile,
                "default_ttl": self.instance.default_ttl,
                "has_access_token": True,
                "access_token_hint": "…test",
                "source": "astrbot",
                "token_source": "astrbot",
                "configs": [],
            }
        )
        return {
            "values": values,
            "schema": {"page_size": {"type": "int", "default": 20}},
            "instances": [self.instance.public()],
            "managed_instances": list(self.managed.values()),
            "discovered_instances": [],
            "multi_instance": False,
            "active_instance": self.instance.id,
            "default_instance": self.instance.id,
            "settings_path": str(self.data_dir / "settings.json"),
            "override_keys": [],
            "data_dir": str(self.data_dir),
        }

    async def apply_settings(self, values):
        self.applied_settings = dict(values)
        return self.settings

    async def reset_settings(self):
        self.reset_called = True
        return self.settings

    async def refresh(self):
        return self.settings

    async def upsert_instance(self, payload):
        entry = dict(payload)
        entry["id"] = str(entry.get("id") or "inst-1")
        entry.pop("access_token", None)
        self.managed[entry["id"]] = entry
        return entry

    async def delete_instance(self, instance_id):
        return self.managed.pop(instance_id, None) is not None

    async def set_default_instance(self, instance_id):
        self.selected_instance = instance_id

    async def test_instance(self, **kwargs):
        return {"ok": True, "status_code": 200, "latency_ms": 1, "detail": {}}


def build_client(app: StubApp, username: str = "alice") -> TestClient:
    api = WebApi(app)  # type: ignore[arg-type]
    fast = FastAPI()

    for path, handler_name, methods, _desc in ROUTES:
        handler = getattr(api, handler_name)
        pattern = path
        param_names = []

        def make_endpoint(bound, pattern=pattern):
            async def endpoint(request: Request):
                path_values = dict(request.path_params)
                plugin_request = PluginRequest(
                    request,
                    path_params=path_values,
                    plugin_name=PLUGIN_NAME,
                    username=username,
                )
                with bind_request_context(plugin_request):
                    return await bound(**path_values)

            return endpoint

        for name in ("sid", "cid", "eid", "job_id", "token", "index", "total"):
            if f"<{name}>" in pattern:
                param_names.append(name)
                pattern = pattern.replace(f"<{name}>", "{" + name + "}")
        fast.add_api_route(f"/{PLUGIN_NAME}{pattern}", make_endpoint(handler), methods=list(methods))

    return TestClient(fast)


class RouteSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = StubApp()
        self.client = build_client(self.app)
        self.base = f"/{PLUGIN_NAME}"

    def test_overview(self) -> None:
        response = self.client.get(f"{self.base}/overview")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["total"], 1)
        self.assertEqual(body["counts"]["ready"], 1)

    def test_sandbox_list_filters(self) -> None:
        response = self.client.get(f"{self.base}/sandboxes", params={"status": "ready"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["id"], "sbx_1")
        self.assertEqual(self.app.sandboxes.calls[-1][1]["status"], "ready")

    def test_invalid_status_rejected(self) -> None:
        response = self.client.get(f"{self.base}/sandboxes", params={"status": "weird"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["data"]["code"], "validation_error")

    def test_create_sandbox(self) -> None:
        response = self.client.post(
            f"{self.base}/sandboxes",
            json={"profile": "python-default", "ttl": 600, "alias": "demo"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["id"], "sbx_new")
        self.assertEqual(self.app.sandboxes.calls[-1][1]["alias"], "demo")

    def test_create_capability_error_is_translated(self) -> None:
        response = self.client.post(f"{self.base}/sandboxes", json={"profile": "boom"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["data"]["code"], "capability_not_supported")
        self.assertIn("browser", response.json()["message"])

    def test_delete_sandbox(self) -> None:
        response = self.client.post(f"{self.base}/sandboxes/sbx_1/delete", json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["deleted"], "sbx_1")

    def test_gc_idle_requires_flag(self) -> None:
        response = self.client.post(
            f"{self.base}/gc/run",
            json={"tasks": ["idle_session"]},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["data"]["code"], "idle_session_requires_confirmation"
        )

    def test_files_read(self) -> None:
        response = self.client.get(
            f"{self.base}/files/content", params={"sandbox_id": "sbx_1", "path": "a.txt"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["etag"], "abc123456789")

    def test_files_write_stale_etag(self) -> None:
        response = self.client.post(
            f"{self.base}/files/content",
            json={"sandbox_id": "sbx_1", "path": "a.txt", "content": "y", "etag": "deadbeefcafe"},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["data"]["code"], "stale_file")

    def test_files_write_ok(self) -> None:
        response = self.client.post(
            f"{self.base}/files/content",
            json={"sandbox_id": "sbx_1", "path": "a.txt", "content": "y"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["etag"], "new123456789")

    def test_files_create_file(self) -> None:
        response = self.client.post(
            f"{self.base}/files/create",
            json={"sandbox_id": "sbx_1", "path": "notes/a.md", "kind": "file"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["path"], "notes/a.md")

    def test_files_create_directory(self) -> None:
        response = self.client.post(
            f"{self.base}/files/create",
            json={"sandbox_id": "sbx_1", "path": "reports", "kind": "directory"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["kind"], "directory")

    def test_files_rename(self) -> None:
        response = self.client.post(
            f"{self.base}/files/rename",
            json={"sandbox_id": "sbx_1", "from": "a.txt", "to": "b.txt"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["to"], "b.txt")

    def test_files_rename_conflict(self) -> None:
        response = self.client.post(
            f"{self.base}/files/rename",
            json={"sandbox_id": "sbx_1", "from": "a.txt", "to": "boom"},
        )
        self.assertEqual(response.status_code, 409)

    def test_browser_single(self) -> None:
        response = self.client.post(
            f"{self.base}/exec/browser",
            json={"sandbox_id": "sbx_1", "cmd": "goto https://example.com"},
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["kind"], "browser")

    def test_browser_single_rejects_empty(self) -> None:
        response = self.client.post(
            f"{self.base}/exec/browser", json={"sandbox_id": "sbx_1", "cmd": " "}
        )
        self.assertEqual(response.status_code, 400)

    def test_browser_batch(self) -> None:
        response = self.client.post(
            f"{self.base}/exec/browser-batch",
            json={"sandbox_id": "sbx_1", "commands": ["goto x", "screenshot"]},
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["kind"], "browser_batch")

    def test_browser_batch_rejects_non_list(self) -> None:
        response = self.client.post(
            f"{self.base}/exec/browser-batch",
            json={"sandbox_id": "sbx_1", "commands": "goto x"},
        )
        self.assertEqual(response.status_code, 400)

    def test_exec_python_rejects_empty_code(self) -> None:
        response = self.client.post(
            f"{self.base}/exec/python", json={"sandbox_id": "sbx_1", "code": "  "}
        )
        self.assertEqual(response.status_code, 400)

    def test_exec_python_returns_job(self) -> None:
        response = self.client.post(
            f"{self.base}/exec/python", json={"sandbox_id": "sbx_1", "code": "print(1)", "timeout": 5}
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["id"], "job_1")

    def test_history_rejects_unknown_source(self) -> None:
        response = self.client.get(
            f"{self.base}/history", params={"sandbox_id": "sbx_1", "source": "robot"}
        )
        self.assertEqual(response.status_code, 400)

    def test_history_list(self) -> None:
        response = self.client.get(f"{self.base}/history", params={"sandbox_id": "sbx_1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 1)

    def test_ledger_rejects_bad_tags(self) -> None:
        response = self.client.post(f"{self.base}/ledger/sbx_1", json={"tags": "not-a-list"})
        self.assertEqual(response.status_code, 400)

    def test_profiles(self) -> None:
        response = self.client.get(f"{self.base}/profiles")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["id"], "python-default")

    def test_batch_stop(self) -> None:
        response = self.client.post(
            f"{self.base}/sandboxes/batch",
            json={"action": "stop", "ids": ["sbx_1", "sbx_2"]},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["ok"], 2)
        self.assertEqual(self.app.sandboxes.calls[-1][1], "stop")

    def test_batch_delete(self) -> None:
        response = self.client.post(
            f"{self.base}/sandboxes/batch",
            json={"action": "delete", "ids": ["sbx_1", "sbx_2"]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["ok"], 2)

    def test_batch_rejects_empty_ids(self) -> None:
        response = self.client.post(
            f"{self.base}/sandboxes/batch", json={"action": "stop", "ids": []}
        )
        self.assertEqual(response.status_code, 400)

    def test_audit_list(self) -> None:
        self.app.audit.events = [
            {"ts": "2026-01-01T00:00:00Z", "actor": "alice", "action": "sandbox.create", "target": "sbx_1", "result": "ok"}
        ]
        response = self.client.get(f"{self.base}/audit")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["events"][0]["actor"], "alice")
        self.assertEqual(response.json()["actions"], ["sandbox.create"])

    def test_audit_export_without_file(self) -> None:
        response = self.client.get(f"{self.base}/audit/export")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["events"], [])

    def test_janitor_status_and_run(self) -> None:
        status = self.client.get(f"{self.base}/janitor/status")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["interval_seconds"], 300)
        run = self.client.post(f"{self.base}/janitor/run")
        self.assertEqual(run.status_code, 200)
        self.assertEqual(run.json()["checked"], 1)

    def test_list_instances(self) -> None:
        response = self.client.get(f"{self.base}/instances")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["current"], "default")
        self.assertEqual(len(body["items"]), 1)

    def test_select_instance(self) -> None:
        response = self.client.post(
            f"{self.base}/instances/select", json={"id": "default"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["current"], "default")

    def test_select_unknown_instance(self) -> None:
        response = self.client.post(f"{self.base}/instances/select", json={"id": "nope"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["data"]["code"], "validation_error")

    def test_probe_endpoint(self) -> None:
        response = self.client.get(f"{self.base}/probe")
        self.assertEqual(response.status_code, 200)
        self.assertIn("available", response.json())

    def test_download_streams_file(self) -> None:
        response = self.client.get(
            f"{self.base}/files/download", params={"sandbox_id": "sbx_1", "path": "a.txt"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"payload")
        disposition = response.headers["content-disposition"]
        self.assertIn("attachment", disposition)
        self.assertIn("filename*=UTF-8''", disposition)
        self.assertIn("%E5%BD%95%E5%B1%8F", disposition)

    def test_download_inline_omits_disposition(self) -> None:
        response = self.client.get(
            f"{self.base}/files/download",
            params={"sandbox_id": "sbx_1", "path": "a.txt", "inline": 1},
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("content-disposition", response.headers)
        self.assertEqual(response.headers["content-type"], "video/webm")
        self.assertNotIn("content-encoding", response.headers)
        # A declared length turns a cancelled stream into h11's
        # "Too little data for declared Content-Length".
        self.assertNotIn("content-length", response.headers)

    def test_download_data_as_base64(self) -> None:
        response = self.client.get(
            f"{self.base}/files/download-data",
            params={"sandbox_id": "sbx_1", "path": "a.txt"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["content"], "cGF5bG9hZA==")
        self.assertNotIn("data", body)
        self.assertEqual(body["size"], 7)
        self.assertEqual(body["content_type"], "video/webm")

    def test_upload_uses_spooled_stream(self) -> None:
        token = self.app.uploads.issue(
            sandbox_id="sbx_1",
            directory=".",
            filename_hint="a.txt",
            username="alice",
        )
        response = self.client.post(
            f"{self.base}/files/upload/{token}",
            files={"file": ("a.txt", b"hello", "text/plain")},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["uploaded"], "a.txt")

    def test_chunked_upload_merges_parts(self) -> None:
        token = self.app.uploads.issue(
            sandbox_id="sbx_1",
            directory=".",
            filename_hint="big.bin",
            username="alice",
        )
        first = self.client.post(
            f"{self.base}/files/upload-chunk/{token}/0/2",
            files={"file": ("big.bin", b"hello ", "application/octet-stream")},
        )
        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.json(), {"received": 1, "total": 2})

        second = self.client.post(
            f"{self.base}/files/upload-chunk/{token}/1/2",
            files={"file": ("big.bin", b"world", "application/octet-stream")},
        )
        self.assertEqual(second.status_code, 201)
        self.assertEqual(second.json()["uploaded"], "big.bin")
        self.assertEqual(self.app.files.uploaded_bytes, b"hello world")

    def test_chunked_upload_rejects_unknown_token(self) -> None:
        response = self.client.post(
            f"{self.base}/files/upload-chunk/nope/0/2",
            files={"file": ("big.bin", b"hello", "application/octet-stream")},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["data"]["code"], "upload_intent_invalid")

    def test_chunked_upload_rejects_missing_parts(self) -> None:
        token = self.app.uploads.issue(
            sandbox_id="sbx_1",
            directory=".",
            filename_hint="big.bin",
            username="alice",
        )
        self.client.post(
            f"{self.base}/files/upload-chunk/{token}/0/2",
            files={"file": ("big.bin", b"hello ", "application/octet-stream")},
        )
        response = self.client.post(
            f"{self.base}/files/upload-chunk/{token}/0/2",
            files={"file": ("big.bin", b"hello ", "application/octet-stream")},
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"received": 1, "total": 2})

    def test_read_only_blocks_writes(self) -> None:
        client = build_client(StubApp(read_only=True))
        response = client.post(f"{self.base}/sandboxes", json={"profile": "python-default"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["data"]["code"], "read_only")

    def test_any_dashboard_user_can_write(self) -> None:
        client = build_client(StubApp(), username="alice")
        response = client.post(f"{self.base}/sandboxes", json={"profile": "python-default"})
        self.assertEqual(response.status_code, 201)


class SettingsRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = StubApp()
        self.client = build_client(self.app)
        self.base = f"/{PLUGIN_NAME}"

    def test_get_settings(self) -> None:
        response = self.client.get(f"{self.base}/settings")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("values", body)
        self.assertIn("schema", body)
        self.assertEqual(body["active_instance"], "default")

    def test_update_settings_persists_values(self) -> None:
        response = self.client.post(
            f"{self.base}/settings",
            json={"values": {"page_size": 42, "read_only": True}},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.app.applied_settings["page_size"], 42)
        self.assertTrue(self.app.applied_settings["read_only"])

    def test_settings_write_is_allowed_in_read_only_mode(self) -> None:
        client = build_client(StubApp(read_only=True))
        response = client.post(
            f"{self.base}/settings",
            json={"values": {"read_only": False}},
        )
        self.assertEqual(response.status_code, 200)

    def test_upsert_requires_endpoint_for_standalone(self) -> None:
        response = self.client.post(
            f"{self.base}/settings/instances",
            json={"label": "Lab"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["data"]["code"], "validation_error")

    def test_upsert_and_delete_instance(self) -> None:
        response = self.client.post(
            f"{self.base}/settings/instances",
            json={
                "id": "lab",
                "label": "Lab",
                "endpoint": "http://lab:8114",
                "access_token": "secret",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("secret", response.text)
        self.assertIn("lab", self.app.managed)

        response = self.client.post(
            f"{self.base}/settings/instances/delete", json={"id": "lab"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("lab", self.app.managed)

    def test_delete_unknown_instance(self) -> None:
        response = self.client.post(
            f"{self.base}/settings/instances/delete", json={"id": "nope"}
        )
        self.assertEqual(response.status_code, 400)

    def test_test_instance(self) -> None:
        response = self.client.post(
            f"{self.base}/settings/instances/test", json={"id": "default"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])

    def test_reset_settings(self) -> None:
        response = self.client.post(f"{self.base}/settings/reset", json={})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.app.reset_called)

    def test_refresh_settings(self) -> None:
        response = self.client.post(f"{self.base}/settings/refresh", json={})
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
