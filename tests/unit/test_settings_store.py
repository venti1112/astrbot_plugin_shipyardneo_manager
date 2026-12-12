"""Panel settings overlay and multi-instance merging."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from ._bootstrap import install

install()

from plugin_under_test.core.config import InstanceSettings, Settings  # noqa: E402
from plugin_under_test.core.settings_store import SettingsStore, merge_instances  # noqa: E402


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


def discovered() -> list[dict]:
    return [
        {
            "id": "cfg-a",
            "label": "Profile A",
            "endpoint": "http://a:8114",
            "access_token": "token-a",
            "default_profile": "python-default",
            "default_ttl": 60,
            "configs": [{"id": "a", "name": "Profile A"}],
        },
        {
            "id": "cfg-b",
            "label": "Profile B",
            "endpoint": "http://a:8114",
            "access_token": "token-a",
            "default_profile": "browser-python",
            "default_ttl": 120,
            "configs": [{"id": "b", "name": "Profile B"}],
        },
    ]


class SettingsStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "settings.json"

    def test_scalar_overrides_are_persisted_and_clamped(self) -> None:
        store = SettingsStore(self.path, base_settings())
        store.save_values(
            {
                "page_size": 42,
                "read_only": True,
                "janitor_interval": 120,
                "max_upload_mb": 9999,
            }
        )
        effective = store.effective([])
        self.assertEqual(effective.page_size, 42)
        self.assertTrue(effective.read_only)
        self.assertEqual(effective.janitor_interval, 120)
        self.assertEqual(effective.max_upload_mb, 256)

        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["values"]["page_size"], 42)
        if os.name == "posix":
            mode = stat.S_IMODE(self.path.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_discovered_instances_are_deduplicated_by_endpoint_and_token(self) -> None:
        store = SettingsStore(self.path, base_settings())
        effective = store.effective(discovered())
        ids = [item.id for item in effective.instances]
        self.assertIn("cfg-a", ids)
        self.assertNotIn("cfg-b", ids, "same endpoint+token must collapse")
        merged = next(item for item in effective.instances if item.id == "cfg-a")
        self.assertEqual({cfg["id"] for cfg in merged.configs}, {"a", "b"})

    def test_standalone_managed_instance_wins_over_discovered(self) -> None:
        store = SettingsStore(self.path, base_settings())
        store.upsert_instance(
            {
                "id": "lab",
                "label": "Lab",
                "endpoint": "http://a:8114",
                "access_token": "token-a",
                "default_profile": "python-default",
                "default_ttl": 300,
            }
        )
        effective = store.effective(discovered())
        matches = [item for item in effective.instances if item.endpoint == "http://a:8114"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].id, "lab")
        self.assertEqual(matches[0].source, "panel")
        self.assertEqual({cfg["id"] for cfg in matches[0].configs}, {"a", "b"})

    def test_override_reuses_discovered_token(self) -> None:
        store = SettingsStore(self.path, base_settings())
        store.upsert_instance(
            {
                "id": "ovr-a",
                "base_id": "cfg-a",
                "label": "Renamed",
                "default_profile": "browser-python",
                "default_ttl": 900,
            }
        )
        effective = store.effective(discovered())
        match = next(item for item in effective.instances if item.id == "cfg-a")
        self.assertEqual(match.label, "Renamed")
        self.assertEqual(match.access_token, "token-a")
        self.assertEqual(match.default_profile, "browser-python")
        self.assertEqual(match.default_ttl, 900)
        self.assertEqual(match.source, "panel")

    def test_delete_override_restores_discovered_instance(self) -> None:
        store = SettingsStore(self.path, base_settings())
        _, entry = store.upsert_instance(
            {"id": "ovr-a", "base_id": "cfg-a", "label": "Renamed"}
        )
        self.assertTrue(store.delete_instance(entry["id"]))
        effective = store.effective(discovered())
        match = next(item for item in effective.instances if item.id == "cfg-a")
        self.assertEqual(match.label, "Profile A")
        self.assertEqual(match.source, "astrbot")

    def test_blank_token_update_keeps_existing_secret(self) -> None:
        store = SettingsStore(self.path, base_settings())
        store.upsert_instance(
            {
                "id": "lab",
                "label": "Lab",
                "endpoint": "http://lab:8114",
                "access_token": "secret",
            }
        )
        store.upsert_instance({"id": "lab", "label": "Lab 2"})
        effective = store.effective([])
        match = next(item for item in effective.instances if item.id == "lab")
        self.assertEqual(match.access_token, "secret")
        self.assertEqual(match.label, "Lab 2")

    def test_default_instance_and_reset(self) -> None:
        store = SettingsStore(self.path, base_settings())
        store.set_active("cfg-a")
        effective = store.effective(discovered())
        self.assertEqual(effective.active.id, "cfg-a")
        reset = store.clear()
        self.assertEqual(reset.active.id, "default")
        self.assertFalse(self.path.exists())

    def test_merge_keeps_unique_ids_for_different_endpoints(self) -> None:
        base = base_settings()
        merged = merge_instances(
            base,
            [
                {"id": "same", "label": "One", "endpoint": "http://one:1", "access_token": "a"},
                {"id": "same", "label": "Two", "endpoint": "http://two:2", "access_token": "b"},
            ],
            [],
        )
        ids = [item.id for item in merged]
        self.assertEqual(len(ids), len(set(ids)))
