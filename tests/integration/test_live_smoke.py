"""Live smoke test against a running Bay.

Skipped unless ``NEO_TEST_ENDPOINT`` (and optionally ``NEO_TEST_TOKEN``) is set::

    NEO_TEST_ENDPOINT=http://127.0.0.1:8114 NEO_TEST_TOKEN=sk-bay-... \\
        .venv/bin/python -m unittest tests.integration.test_live_smoke -v

It creates a sandbox, writes a file, runs Python, reads the file back, then
deletes the sandbox. Only run it against a disposable Bay deployment.
"""

from __future__ import annotations

import asyncio
import os
import unittest
from pathlib import Path

from ..unit._bootstrap import install

ROOT = install()

from plugin_under_test.core.config import InstanceSettings, Settings  # noqa: E402
from plugin_under_test.core.container import AppContainer  # noqa: E402

ENDPOINT = os.environ.get("NEO_TEST_ENDPOINT", "")
TOKEN = os.environ.get("NEO_TEST_TOKEN", "")


@unittest.skipUnless(ENDPOINT and TOKEN, "set NEO_TEST_ENDPOINT and NEO_TEST_TOKEN to run")
class LiveSmokeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        instance = InstanceSettings(
            id="live",
            label="Live",
            endpoint=ENDPOINT,
            access_token=TOKEN,
            default_profile=os.environ.get("NEO_TEST_PROFILE", "python-default"),
        )
        settings = Settings(instances=(instance,), request_timeout=30.0)
        self.app = AppContainer(settings, Path(__file__).parent / "_data")
        self.sandbox_id = ""

    async def asyncTearDown(self) -> None:
        if self.sandbox_id:
            try:
                await self.app.sandboxes.delete(self.sandbox_id)
            except Exception:
                pass
        await self.app.aclose()

    async def test_full_cycle(self) -> None:
        health = await self.app.ops.health()
        self.assertTrue(health["ok"], health)

        created = await self.app.sandboxes.create(wait_seconds=120, actuator="smoke")
        self.sandbox_id = created.id
        self.assertIn(created.status, {"ready", "idle"})

        await self.app.files.write(created.id, "smoke/hello.txt", "hello")
        content = await self.app.files.read(created.id, "smoke/hello.txt")
        self.assertEqual(content.content, "hello")

        job = await self.app.executions.run_python(created.id, code="print(6*7)", timeout=30)
        for _ in range(300):
            view = self.app.jobs.get(job.id)
            if view.status not in {"pending", "running"}:
                break
            await asyncio.sleep(0.2)
        self.assertEqual(view.status, "succeeded", view.error)
        self.assertIn("42", view.result["output"])

        entries, total = await self.app.history.list(created.id, limit=10)
        self.assertGreaterEqual(total, 1)
        self.assertTrue(any(entry.success for entry in entries))


if __name__ == "__main__":
    unittest.main()
