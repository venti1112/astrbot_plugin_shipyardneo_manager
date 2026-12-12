"""Upload intents, registry, and job runner."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path

from ._bootstrap import install

install()

from plugin_under_test.core.errors import NeoError  # noqa: E402
from plugin_under_test.core.intents import UploadIntentStore  # noqa: E402
from plugin_under_test.domain.jobs import JobManager  # noqa: E402
from plugin_under_test.domain.registry import RegistryStore  # noqa: E402


class UploadIntentTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        store = UploadIntentStore()
        token = store.issue(
            sandbox_id="sbx_1", directory="data", filename_hint="a.csv", username="alice"
        )
        intent = store.consume(token, "alice")
        self.assertEqual(intent.sandbox_id, "sbx_1")
        self.assertEqual(intent.directory, "data")

    def test_single_use(self) -> None:
        store = UploadIntentStore()
        token = store.issue(
            sandbox_id="sbx_1", directory=".", filename_hint="a.csv", username="alice"
        )
        store.consume(token, "alice")
        with self.assertRaises(NeoError):
            store.consume(token, "alice")

    def test_user_binding(self) -> None:
        store = UploadIntentStore()
        token = store.issue(
            sandbox_id="sbx_1", directory=".", filename_hint="a.csv", username="alice"
        )
        with self.assertRaises(NeoError):
            store.consume(token, "bob")


class RegistryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.store = RegistryStore(self.dir / "registry.json")

    async def test_upsert_and_get(self) -> None:
        await self.store.upsert("sbx_1", alias="训练环境", tags=["gpu"], source="manager")
        entry = await self.store.get("sbx_1")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.alias, "训练环境")
        self.assertEqual(entry.tags, ["gpu"])

    async def test_persists_to_disk(self) -> None:
        await self.store.upsert("sbx_1", alias="a")
        raw = json.loads((self.dir / "registry.json").read_text(encoding="utf-8"))
        self.assertIn("sbx_1", raw["sandboxes"])

        reloaded = RegistryStore(self.dir / "registry.json")
        entry = await reloaded.get("sbx_1")
        self.assertEqual(entry.alias, "a")

    async def test_partial_update_keeps_fields(self) -> None:
        await self.store.upsert("sbx_1", alias="a", tags=["x"], note="hello")
        await self.store.upsert("sbx_1", alias="b")
        entry = await self.store.get("sbx_1")
        self.assertEqual(entry.alias, "b")
        self.assertEqual(entry.tags, ["x"])
        self.assertEqual(entry.note, "hello")

    async def test_search_matches_alias_tags_and_id(self) -> None:
        await self.store.upsert("sbx_1", alias="train-gpu", tags=["ml"])
        await self.store.upsert("sbx_2", alias="scratch")
        self.assertEqual(await self.store.search("gpu"), {"sbx_1"})
        self.assertEqual(await self.store.search("ml"), {"sbx_1"})
        self.assertEqual(await self.store.search("sbx_2"), {"sbx_2"})
        self.assertEqual(await self.store.search(""), set())

    async def test_observe_marks_missing_and_prunes(self) -> None:
        await self.store.upsert("sbx_1", alias="a", source="manager")
        await self.store.observe(set(), known_sources={"manager"})
        entry = await self.store.get("sbx_1")
        self.assertIsNotNone(entry.missing_since)

        entry.missing_since = time.time() - 8 * 24 * 3600
        await self.store.observe(set(), known_sources={"manager"})
        self.assertIsNone(await self.store.get("sbx_1"))

    async def test_observe_skips_foreign_sources(self) -> None:
        await self.store.upsert("sbx_1", alias="a", source="unknown")
        await self.store.observe(set(), known_sources={"manager"})
        entry = await self.store.get("sbx_1")
        self.assertIsNone(entry.missing_since)

    async def test_remove(self) -> None:
        await self.store.upsert("sbx_1", alias="a")
        await self.store.remove("sbx_1")
        self.assertIsNone(await self.store.get("sbx_1"))


class JobManagerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.jobs = JobManager(concurrency=2)

    async def asyncTearDown(self) -> None:
        await self.jobs.aclose()

    async def _wait(self, job_id: str, timeout: float = 3.0) -> str:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            view = self.jobs.get(job_id)
            if view.status not in {"pending", "running"}:
                return view.status
            await asyncio.sleep(0.02)
        raise AssertionError("job did not finish")

    async def test_successful_job(self) -> None:
        async def runner():
            return {"output": "hello"}

        view = await self.jobs.submit("python", "sbx_1", runner)
        self.assertIn(view.status, {"pending", "running"})
        await self._wait(view.id)
        done = self.jobs.get(view.id)
        self.assertEqual(done.status, "succeeded")
        self.assertEqual(done.result["output"], "hello")
        self.assertIsNotNone(done.finished_at)

    async def test_failed_job_records_error(self) -> None:
        async def runner():
            raise NeoError("timeout", "took too long")

        view = await self.jobs.submit("shell", "sbx_1", runner)
        await self._wait(view.id)
        done = self.jobs.get(view.id)
        self.assertEqual(done.status, "failed")
        self.assertEqual(done.error["code"], "timeout")

    async def test_cancelled_job(self) -> None:
        async def runner():
            await asyncio.sleep(5)
            return {}

        view = await self.jobs.submit("python", "sbx_1", runner)
        await self.jobs.aclose()
        with self.assertRaises(NeoError):
            self.jobs.get(view.id)

    async def test_unknown_job(self) -> None:
        with self.assertRaises(NeoError) as ctx:
            self.jobs.get("job_missing")
        self.assertEqual(ctx.exception.code, "job_not_found")

    async def test_list_returns_newest_first(self) -> None:
        async def runner():
            return {}

        first = await self.jobs.submit("python", "sbx_1", runner)
        second = await self.jobs.submit("python", "sbx_2", runner)
        await self._wait(first.id)
        await self._wait(second.id)
        ids = [view.id for view in self.jobs.list(5)]
        self.assertEqual(ids[0], second.id)


if __name__ == "__main__":
    unittest.main()
