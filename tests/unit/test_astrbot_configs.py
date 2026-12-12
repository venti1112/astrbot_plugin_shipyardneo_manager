"""AstrBot configuration-profile discovery used by the settings page."""

from __future__ import annotations

import unittest

from ._bootstrap import install

install()

from plugin_under_test.core.config import InstanceSettings, Settings  # noqa: E402
from plugin_under_test.main import ShipyardNeoManagerPlugin  # noqa: E402


class FakeConfigManager:
    def __init__(self) -> None:
        self.confs = {
            "default": {
                "provider_settings": {
                    "sandbox": {
                        "booter": "shipyard_neo",
                        "shipyard_neo_endpoint": "http://a:8114",
                        "shipyard_neo_access_token": "",
                        "shipyard_neo_profile": "python-default",
                        "shipyard_neo_ttl": 60,
                    }
                }
            },
            "uuid-b": {
                "provider_settings": {
                    "sandbox": {
                        "booter": "shipyard_neo",
                        "shipyard_neo_endpoint": "http://b:8114",
                        "shipyard_neo_access_token": "tok-b",
                        "shipyard_neo_profile": "browser-python",
                        "shipyard_neo_ttl": 120,
                    }
                }
            },
            "uuid-local": {
                "provider_settings": {
                    "sandbox": {
                        "booter": "local",
                        "shipyard_neo_endpoint": "http://ignored:8114",
                    }
                }
            },
        }

    def get_conf_list(self):
        return [
            {"id": "default", "name": "Default"},
            {"id": "uuid-b", "name": "Bot B"},
            {"id": "uuid-local", "name": "Local"},
        ]

    def get_conf_info(self, umo: str):
        return {"id": "uuid-b", "name": "Bot B", "path": "abconf_uuid-b.json"}


class FakeContext:
    def __init__(self) -> None:
        self.astrbot_config_mgr = FakeConfigManager()


class ConfigDiscoveryTests(unittest.TestCase):
    def build(self) -> ShipyardNeoManagerPlugin:
        plugin = object.__new__(ShipyardNeoManagerPlugin)
        plugin.context = FakeContext()
        plugin._resolved_settings = Settings(
            instances=(
                InstanceSettings(
                    id="default",
                    label="Base",
                    endpoint="http://a:8114",
                    access_token="base-token",
                ),
            )
        )
        return plugin

    def test_catalog_filters_non_neo_profiles_and_reuses_base_token(self) -> None:
        catalog = self.build()._astrbot_config_catalog()
        by_id = {item["id"]: item for item in catalog}
        self.assertEqual(set(by_id), {"cfg-default", "cfg-uuid-b"})
        self.assertEqual(by_id["cfg-default"]["endpoint"], "http://a:8114")
        self.assertEqual(by_id["cfg-default"]["access_token"], "base-token")
        self.assertEqual(by_id["cfg-uuid-b"]["access_token"], "tok-b")
        self.assertEqual(by_id["cfg-uuid-b"]["default_profile"], "browser-python")
        self.assertEqual(by_id["cfg-uuid-b"]["configs"][0]["name"], "Bot B")

    def test_config_info_maps_umo(self) -> None:
        info = self.build()._astrbot_config_info("qq:group:1")
        self.assertEqual(info["name"], "Bot B")
