"""Gateway behaviour against a mocked Bay transport."""

from __future__ import annotations

import io
import json
import unittest

from ._bootstrap import install

install()

import httpx  # noqa: E402

from plugin_under_test.core.config import InstanceSettings  # noqa: E402
from plugin_under_test.core.errors import NeoError  # noqa: E402
from plugin_under_test.core.gateway import BayGateway  # noqa: E402


def make_instance(token: str = "sk-bay-test") -> InstanceSettings:
    return InstanceSettings(
        id="test",
        label="Test",
        endpoint="http://bay.test:8114",
        access_token=token,
    )


class GatewayTestCase(unittest.IsolatedAsyncioTestCase):
    def build(self, handler, *, token: str = "sk-bay-test") -> BayGateway:
        gateway = BayGateway(make_instance(token), request_timeout=5, connect_timeout=2)
        gateway._client = httpx.AsyncClient(
            base_url="http://bay.test:8114",
            transport=httpx.MockTransport(handler),
            headers={"Authorization": f"Bearer {token}"},
        )
        return gateway

    async def asyncTearDown(self) -> None:
        for gateway in getattr(self, "_gateways", []):
            await gateway.aclose()

    def track(self, gateway: BayGateway) -> BayGateway:
        self._gateways = getattr(self, "_gateways", []) + [gateway]
        return gateway


class RequestTests(GatewayTestCase):
    async def test_returns_json(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.headers["authorization"], "Bearer sk-bay-test")
            return httpx.Response(200, json={"items": [], "next_cursor": None})

        gateway = self.track(self.build(handler))
        payload = await gateway.list_sandboxes(limit=10)
        self.assertEqual(payload["items"], [])

    async def test_maps_error_envelope(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                401,
                json={"error": {"code": "unauthorized", "message": "no token"}},
                headers={"x-request-id": "req-9"},
            )

        gateway = self.track(self.build(handler))
        with self.assertRaises(NeoError) as ctx:
            await gateway.get_sandbox("sbx_1")
        self.assertEqual(ctx.exception.code, "unauthorized")
        self.assertEqual(ctx.exception.request_id, "req-9")

    async def test_session_not_ready_retries(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(
                    503,
                    json={
                        "error": {
                            "code": "session_not_ready",
                            "message": "starting",
                            "details": {"retry_after_ms": 10},
                        }
                    },
                )
            return httpx.Response(200, json={"success": True, "output": "ok"})

        gateway = self.track(self.build(handler))
        payload = await gateway.python_exec("sbx_1", "print(1)", timeout=5)
        self.assertTrue(payload["success"])
        self.assertEqual(calls["count"], 2)

    async def test_retries_get_on_server_error(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(502, json={"error": {"code": "ship_error", "message": "boom"}})
            return httpx.Response(200, json={"id": "sbx_1", "status": "ready"})

        gateway = self.track(self.build(handler, token="t"))
        payload = await gateway.get_sandbox("sbx_1")
        self.assertEqual(calls["count"], 2)
        self.assertEqual(payload["status"], "ready")

    async def test_post_without_idempotency_does_not_retry(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(504, json={"error": {"code": "timeout", "message": "slow"}})

        gateway = self.track(self.build(handler))
        with self.assertRaises(NeoError):
            await gateway.shell_exec("sbx_1", "ls", timeout=5)
        self.assertEqual(calls["count"], 1)

    async def test_create_sends_idempotency_key(self) -> None:
        seen: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["idempotency"] = request.headers.get("idempotency-key", "")
            seen["body"] = json.loads(request.content.decode())
            return httpx.Response(201, json={"id": "sbx_new", "status": "idle", "profile": "python-default"})

        gateway = self.track(self.build(handler))
        payload = await gateway.create_sandbox(profile="python-default", ttl=600)
        self.assertEqual(payload["id"], "sbx_new")
        self.assertTrue(seen["idempotency"].startswith("sbm-"))
        self.assertEqual(seen["body"], {"profile": "python-default", "ttl": 600})

    async def test_omits_none_query_params(self) -> None:
        captured: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["query"] = request.url.query.decode()
            return httpx.Response(200, json={"items": []})

        gateway = self.track(self.build(handler))
        await gateway.list_sandboxes(limit=20, cursor=None, status=None)
        self.assertIn("limit=20", captured["query"])
        self.assertNotIn("cursor", captured["query"])
        self.assertNotIn("status", captured["query"])

    async def test_download_reads_filename(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.params["path"], "out/report.csv")
            return httpx.Response(
                200,
                content=b"a,b\n1,2\n",
                headers={"content-disposition": 'attachment; filename="report.csv"'},
            )

        gateway = self.track(self.build(handler))
        content, filename = await gateway.download_file("sbx_1", "out/report.csv")
        self.assertEqual(content, b"a,b\n1,2\n")
        self.assertEqual(filename, "report.csv")

    async def test_download_stream_yields_chunks(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.params["path"], "out/report.csv")
            return httpx.Response(
                200,
                content=b"streamed",
                headers={"content-disposition": 'attachment; filename="report.csv"'},
            )

        gateway = self.track(self.build(handler))
        stream, filename, length = await gateway.download_stream("sbx_1", "out/report.csv")
        chunks = [chunk async for chunk in stream]
        self.assertEqual(b"".join(chunks), b"streamed")
        self.assertEqual(filename, "report.csv")
        self.assertEqual(length, 8)

    async def test_download_stream_maps_errors(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                404,
                json={"error": {"code": "file_not_found", "message": "missing"}},
            )

        gateway = self.track(self.build(handler))
        with self.assertRaises(NeoError) as ctx:
            await gateway.download_stream("sbx_1", "missing.txt")
        self.assertEqual(ctx.exception.code, "file_not_found")

    async def test_upload_file_obj_streams_a_file(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.assertIn(b"payload", request.content)
            return httpx.Response(200, json={"status": "ok", "path": "data/a.bin"})

        gateway = self.track(self.build(handler))
        result = await gateway.upload_file_obj(
            "sbx_1",
            "data/a.bin",
            filename="a.bin",
            fileobj=io.BytesIO(b"payload"),
            content_type="application/octet-stream",
        )
        self.assertEqual(result["status"], "ok")

    async def test_health_reports_failure_without_raising(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("boom", request=request)

        gateway = self.track(self.build(handler))
        result = await gateway.health()
        self.assertFalse(result["ok"])
        self.assertIsNone(result["status_code"])

    async def test_missing_token_raises_not_configured(self) -> None:
        gateway = BayGateway(make_instance(""), request_timeout=5, connect_timeout=2)
        with self.assertRaises(NeoError) as ctx:
            await gateway.get_sandbox("sbx_1")
        self.assertEqual(ctx.exception.code, "not_configured")


if __name__ == "__main__":
    unittest.main()
