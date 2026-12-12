"""Configuration resolution chain."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ._bootstrap import install

install()

from plugin_under_test.core.config import (  # noqa: E402
    DEFAULT_ENDPOINT,
    PLUGIN_NAME,
    normalize_endpoint,
    resolve_settings,
)


class EndpointNormalizationTests(unittest.TestCase):
    def test_adds_scheme(self) -> None:
        self.assertEqual(normalize_endpoint("127.0.0.1:8114"), "http://127.0.0.1:8114")

    def test_strips_trailing_slash(self) -> None:
        self.assertEqual(normalize_endpoint("https://bay.local/"), "https://bay.local")

    def test_empty_falls_back(self) -> None:
        self.assertEqual(normalize_endpoint(""), DEFAULT_ENDPOINT)


class ResolutionTests(unittest.TestCase):
    def test_default_when_nothing_configured(self) -> None:
        settings = resolve_settings({}, data_dirs=[Path(tempfile.mkdtemp())])
        self.assertEqual(settings.active.endpoint, DEFAULT_ENDPOINT)
        self.assertEqual(settings.active.source, "default")
        self.assertEqual(settings.active.token_source, "none")

    def test_astrbot_provider_settings_are_reused(self) -> None:
        settings = resolve_settings(
            {},
            astrbot_config={
                "provider_settings": {
                    "sandbox": {
                        "shipyard_neo_endpoint": "http://bay:8114/",
                        "shipyard_neo_access_token": "sk-bay-token",
                        "shipyard_neo_profile": "browser-python",
                        "shipyard_neo_ttl": 1200,
                    }
                }
            },
            data_dirs=[Path(tempfile.mkdtemp())],
        )
        instance = settings.active
        self.assertEqual(instance.endpoint, "http://bay:8114")
        self.assertEqual(instance.access_token, "sk-bay-token")
        self.assertEqual(instance.source, "astrbot")
        self.assertEqual(instance.token_source, "astrbot")
        self.assertEqual(instance.default_profile, "browser-python")
        self.assertEqual(instance.default_ttl, 1200)

    def test_plugin_endpoint_overrides_astrbot(self) -> None:
        settings = resolve_settings(
            {"endpoint": "https://plugin.local", "access_token": "abc"},
            astrbot_config={
                "provider_settings": {"sandbox": {"shipyard_neo_endpoint": "http://bay:8114"}}
            },
            data_dirs=[Path(tempfile.mkdtemp())],
        )
        self.assertEqual(settings.active.endpoint, "https://plugin.local")
        self.assertEqual(settings.active.source, "plugin_legacy")

    def test_token_discovered_from_credentials_file(self) -> None:
        directory = Path(tempfile.mkdtemp())
        (directory / "credentials.json").write_text(
            json.dumps({"api_key": "sk-bay-discovered"}), encoding="utf-8"
        )
        settings = resolve_settings({}, data_dirs=[directory])
        self.assertEqual(settings.active.access_token, "sk-bay-discovered")
        self.assertEqual(settings.active.token_source, "credentials")

    def test_instances_json_is_parsed(self) -> None:
        settings = resolve_settings(
            {
                "instances": json.dumps(
                    [
                        {
                            "id": "lab",
                            "label": "Lab",
                            "endpoint": "http://lab:8114",
                            "access_token": "t1",
                            "default_profile": "python-default",
                        },
                        {"id": "prod", "endpoint": "http://prod:8114", "access_token": "t2"},
                    ]
                )
            },
            data_dirs=[Path(tempfile.mkdtemp())],
        )
        self.assertEqual(len(settings.instances), 2)
        self.assertEqual(settings.active.id, "lab")
        self.assertEqual(settings.instance("prod").endpoint, "http://prod:8114")

    def test_invalid_instances_json_falls_back(self) -> None:
        settings = resolve_settings({"instances": "{not json"}, data_dirs=[Path(tempfile.mkdtemp())])
        self.assertEqual(len(settings.instances), 1)
        self.assertEqual(settings.active.source, "default")

    def test_read_only_blocks_writes(self) -> None:
        settings = resolve_settings({"read_only": True}, data_dirs=[Path(tempfile.mkdtemp())])
        self.assertTrue(settings.read_only)

    def test_public_payload_hides_secret(self) -> None:
        settings = resolve_settings(
            {"endpoint": "http://bay:8114", "access_token": "sk-bay-secret-1234"},
            data_dirs=[Path(tempfile.mkdtemp())],
        )
        payload = settings.active.public()
        self.assertNotIn("access_token", payload)
        self.assertEqual(payload["token_hint"], "…1234")

    def test_plugin_name_matches_metadata(self) -> None:
        self.assertEqual(PLUGIN_NAME, "astrbot_plugin_shipyardneo_manager")


if __name__ == "__main__":
    unittest.main()
