"""Multi-instance container and host probe behaviour."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ._bootstrap import install

ROOT = install()

from plugin_under_test.core.config import resolve_settings  # noqa: E402
from plugin_under_test.core.container import AppContainer  # noqa: E402
from plugin_under_test.core.context import current_instance  # noqa: E402


def two_instance_settings():
    return resolve_settings(
        {
            "instances": json.dumps(
                [
                    {"id": "lab", "label": "Lab", "endpoint": "http://lab:8114", "access_token": "t1"},
                    {"id": "prod", "label": "Prod", "endpoint": "http://prod:8114", "access_token": "t2"},
                ]
            )
        },
        data_dirs=[Path(tempfile.mkdtemp())],
    )


class MultiInstanceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.app = AppContainer(two_instance_settings(), self.dir)

    async def asyncTearDown(self) -> None:
        await self.app.aclose()

    def test_runtimes_built_per_instance(self) -> None:
        self.assertEqual(set(self.app._runtimes), {"lab", "prod"})
        self.assertEqual(self.app.runtime("prod").instance.endpoint, "http://prod:8114")

    def test_unknown_runtime_falls_back_to_active(self) -> None:
        self.assertEqual(self.app.runtime("missing").instance.id, "lab")

    def test_selection_is_per_user(self) -> None:
        self.app.select_instance("alice", "prod")
        self.assertEqual(self.app.instance_for("alice"), "prod")
        self.assertEqual(self.app.instance_for("bob"), "lab")
        self.assertEqual(self.app.instance_for(None), "lab")

    def test_select_rejects_unknown_instance(self) -> None:
        with self.assertRaises(KeyError):
            self.app.select_instance("alice", "nope")

    def test_attribute_access_follows_selection(self) -> None:
        self.app.select_instance("alice", "prod")
        token = current_instance.set(self.app.instance_for("alice"))
        try:
            self.assertIs(self.app.sandboxes, self.app.runtime("prod").sandboxes)
            self.assertIs(self.app.ops, self.app.runtime("prod").ops)
            self.assertEqual(self.app.instance.id, "prod")
        finally:
            current_instance.reset(token)
        self.assertIs(self.app.sandboxes, self.app.runtime("lab").sandboxes)

    def test_runtime_services_carry_instance_id(self) -> None:
        self.assertEqual(self.app.runtime("prod").executions._instance_id, "prod")
        self.assertEqual(self.app.runtime("lab").browser._instance_id, "lab")

    def test_instances_property(self) -> None:
        self.assertEqual([item.id for item in self.app.instances], ["lab", "prod"])

    def test_single_instance_default(self) -> None:
        app = AppContainer(resolve_settings({}, data_dirs=[self.dir]), self.dir)
        self.assertEqual(len(app.instances), 1)
        self.assertEqual(app.instance.id, "default")
        self.assertIsNotNone(app.janitor)


class ProbeTests(unittest.TestCase):
    def test_probe_degrades_or_reports_bindings(self) -> None:
        from plugin_under_test.adapters.integrations.astrbot_probe import collect

        report = collect()
        self.assertIn("available", report)
        self.assertIn("sessions", report)
        self.assertIn("bindings", report)
        self.assertIsInstance(report["bindings"], list)
        if not report["available"]:
            self.assertTrue(report["error"])


class ProbeResolverTests(unittest.TestCase):
    def test_resolves_sandbox_property(self) -> None:
        from plugin_under_test.adapters.integrations.astrbot_probe import _sandbox_id

        class Sandbox:
            id = "sandbox-abc"

        class Booter:
            sandbox = Sandbox()

        self.assertEqual(_sandbox_id(Booter()), "sandbox-abc")

    def test_resolves_flat_attribute(self) -> None:
        from plugin_under_test.adapters.integrations.astrbot_probe import _sandbox_id

        class Booter:
            sandbox_id = "sbx_1"

        self.assertEqual(_sandbox_id(Booter()), "sbx_1")

    def test_none_for_unrelated_booter(self) -> None:
        from plugin_under_test.adapters.integrations.astrbot_probe import _sandbox_id

        class Booter:
            pass

        self.assertIsNone(_sandbox_id(Booter()))


class ViewWiringTests(unittest.TestCase):
    def test_instance_selector_and_probe_badge_exist(self) -> None:
        html = (ROOT / "views" / "console" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="instance"', html)
        app_js = (ROOT / "views" / "console" / "app.js").read_text(encoding="utf-8")
        self.assertIn("instances/select", app_js)
        sandbox_js = (ROOT / "views" / "console" / "tabs" / "sandboxes.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("api.get(\"probe\")", sandbox_js)
        self.assertIn("AstrBot 在用", sandbox_js)


if __name__ == "__main__":
    unittest.main()
