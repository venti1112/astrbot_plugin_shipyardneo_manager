"""Container-level settings application and discovery."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ._bootstrap import install

install()

from plugin_under_test.core.config import InstanceSettings, Settings  # noqa: E402
from plugin_under_test.core.container import AppContainer  # noqa: E402


def base_settings() -> Settings:
    return Settings(
        instances=(
            InstanceSettings(
                id="default",
                label="Base",
                endpoint="http://base:8114",
                access_token="base-token",
                source="astrbot",
                token_source="astrbot",
            ),
        ),
        default_instance="default",
    )


class ContainerSettingsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.app = AppContainer(base_settings(), self.dir)

    async def asyncTearDown(self) -> None:
        await self.app.aclose()

    async def test_apply_settings_rebuilds_services(self) -> None:
        await self.app.apply_settings({"page_size": 33, "read_only": True})
        self.assertEqual(self.app.settings.page_size, 33)
        self.assertTrue(self.app.settings.read_only)
        self.assertTrue(self.app.settings_store.path.exists())

    async def test_managed_instance_is_runtime_visible(self) -> None:
        await self.app.upsert_instance(
            {
                "id": "lab",
                "label": "Lab",
                "endpoint": "http://lab:8114",
                "access_token": "lab-token",
            }
        )
        self.assertIn("lab", [item.id for item in self.app.instances])
        payload = self.app.settings_payload()
        self.assertNotIn("lab-token", str(payload))
        self.assertTrue(any(item["id"] == "lab" for item in payload["managed_instances"]))

    async def test_delete_managed_instance(self) -> None:
        await self.app.upsert_instance(
            {
                "id": "lab",
                "label": "Lab",
                "endpoint": "http://lab:8114",
                "access_token": "lab-token",
            }
        )
        self.assertTrue(await self.app.delete_instance("lab"))
        self.assertNotIn("lab", [item.id for item in self.app.instances])

    async def test_reset_settings_restores_base(self) -> None:
        await self.app.apply_settings({"page_size": 44})
        await self.app.reset_settings()
        self.assertEqual(self.app.settings.page_size, 20)
        self.assertEqual([item.id for item in self.app.instances], ["default"])

    async def test_discovered_instance_override_and_default(self) -> None:
        discovered = [
            {
                "id": "cfg-a",
                "label": "Profile A",
                "endpoint": "http://a:8114",
                "access_token": "token-a",
                "default_profile": "python-default",
                "default_ttl": 60,
                "configs": [{"id": "a", "name": "Profile A"}],
            }
        ]
        app = AppContainer(
            base_settings(),
            Path(tempfile.mkdtemp()),
            config_catalog=lambda: discovered,
        )
        try:
            self.assertIn("cfg-a", [item.id for item in app.instances])
            payload = app.settings_payload()
            self.assertEqual(payload["discovered_instances"][0]["id"], "cfg-a")
            self.assertNotIn("token-a", str(payload))
            await app.upsert_instance(
                {"id": "ovr-a", "base_id": "cfg-a", "label": "Renamed"}
            )
            match = next(item for item in app.instances if item.id == "cfg-a")
            self.assertEqual(match.label, "Renamed")
            await app.set_default_instance("cfg-a")
            self.assertEqual(app.settings.active.id, "cfg-a")
        finally:
            await app.aclose()
