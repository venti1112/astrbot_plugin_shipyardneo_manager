"""Wiring checks against the real AstrBot runtime.

These tests import AstrBot itself, so they verify that route syntax, command
groups, view declarations, and translated keys line up with the host.
"""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from ._bootstrap import install

ROOT = install()

import yaml  # noqa: E402

from plugin_under_test.core.config import PLUGIN_NAME, Settings  # noqa: E402
from plugin_under_test.core.container import AppContainer  # noqa: E402
from plugin_under_test.adapters.web.router import ROUTES, WebApi  # noqa: E402

SAMPLE_VALUES = {
    "sid": "sbx_1234",
    "cid": "crg_1234",
    "eid": "exe_1234",
    "job_id": "job_1234",
    "token": "uploadtoken",
    "index": "0",
    "total": "2",
}


def concrete(path: str) -> str:
    def repl(match: re.Match[str]) -> str:
        return SAMPLE_VALUES[match.group(1)]

    return f"/{PLUGIN_NAME}" + re.sub(r"<(\w+)>", repl, path)


def flatten(node, prefix=""):
    keys = set()
    for key, value in node.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            keys |= flatten(value, full)
        else:
            keys.add(full)
    return keys


class MetadataTests(unittest.TestCase):
    def test_metadata_parses_and_declares_view(self) -> None:
        metadata = yaml.safe_load((ROOT / "metadata.yaml").read_text(encoding="utf-8"))
        self.assertEqual(metadata["name"], PLUGIN_NAME)
        self.assertTrue(metadata["desc"])
        views = metadata.get("views") or []
        self.assertEqual(views[0]["name"], "console")
        self.assertEqual(views[0]["target"], "plugin_page")
        self.assertTrue((ROOT / "views" / "console" / "index.html").is_file())

    def test_conf_schema_is_valid_json(self) -> None:
        schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
        self.assertIn("endpoint", schema)
        self.assertTrue(schema["access_token"]["secret"])

    def test_requirements_adds_no_packages(self) -> None:
        lines = [
            line.strip()
            for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertEqual(lines, [])


class I18nTests(unittest.TestCase):
    def test_locales_have_identical_keys(self) -> None:
        zh = flatten(json.loads((ROOT / "i18n" / "zh-CN.json").read_text(encoding="utf-8")))
        en = flatten(json.loads((ROOT / "i18n" / "en-US.json").read_text(encoding="utf-8")))
        self.assertEqual(zh - en, set(), "missing en-US keys")
        self.assertEqual(en - zh, set(), "missing zh-CN keys")

    def test_every_error_code_has_translation(self) -> None:
        from plugin_under_test.core import errors

        zh = json.loads((ROOT / "i18n" / "zh-CN.json").read_text(encoding="utf-8"))
        for code in errors._ERROR_SPECS:
            self.assertIn(code, zh["error"], f"missing error.{code}")
        for code in errors._ERROR_SPECS:
            hint_key = errors._ERROR_SPECS[code][1]
            if hint_key == "hint.upload_intent_invalid":
                continue
            leaf = hint_key.split(".", 1)[1]
            self.assertIn(leaf, zh["hint"], f"missing {hint_key}")

    def test_plugin_i18n_locales_match(self) -> None:
        base = ROOT / ".astrbot-plugin" / "i18n"
        zh = flatten(json.loads((base / "zh-CN.json").read_text(encoding="utf-8")))
        en = flatten(json.loads((base / "en-US.json").read_text(encoding="utf-8")))
        self.assertEqual(zh, en)


class ViewSandboxTests(unittest.TestCase):
    """The view iframe has no allow-same-origin; some browser APIs throw."""

    FORBIDDEN = ("sessionStorage", "localStorage", "document.cookie", "window.prompt")

    def test_no_storage_or_modal_apis_in_views(self) -> None:
        offenders = []
        for path in (ROOT / "views").rglob("*.js"):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("//", 1)[0]
                for needle in self.FORBIDDEN:
                    if needle in code:
                        offenders.append(f"{path.name}:{number} uses {needle}")
        self.assertEqual(offenders, [], "sandboxed iframe cannot use these APIs")

    def test_entry_module_calls_start(self) -> None:
        app = (ROOT / "views" / "console" / "app.js").read_text(encoding="utf-8")
        self.assertIn("void start();", app, "app.js must invoke start()")

    def test_index_has_boot_fallback(self) -> None:
        html = (ROOT / "views" / "console" / "index.html").read_text(encoding="utf-8")
        self.assertIn("__neoFatal", html)
        self.assertIn("unhandledrejection", html)


class FrontendI18nTests(unittest.TestCase):
    """Every static Chinese label must have an English entry."""

    @staticmethod
    def _ui_strings() -> set[str]:
        import re

        found: set[str] = set()
        for path in (ROOT / "views").rglob("*.js"):
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r'"([^"\n]*[\u4e00-\u9fff][^"\n]*)"', text):
                value = match.group(1)
                if "${" in value or value.startswith(("}", "·")):
                    continue
                found.add(value)
        return found

    @staticmethod
    def _translations() -> set[str]:
        import re

        text = (ROOT / "views" / "console" / "lib" / "lang.js").read_text(encoding="utf-8")
        block = text.split("const RULES", 1)[0]
        return set(re.findall(r'^\s{2}"([^"]+)":', block, flags=re.MULTILINE))

    def test_no_missing_translations(self) -> None:
        missing = sorted(self._ui_strings() - self._translations())
        self.assertEqual(missing, [], "add these keys to views/console/lib/lang.js")

    def test_translator_is_wired(self) -> None:
        app = (ROOT / "views" / "console" / "app.js").read_text(encoding="utf-8")
        self.assertIn("createTranslator", app)
        self.assertIn("translator.start(document.body)", app)


class RouteCompatibilityTests(unittest.TestCase):
    def test_routes_match_astrbot_patterns(self) -> None:
        from astrbot.dashboard.api.plugins import _match_registered_web_api

        registered = [
            (f"/{PLUGIN_NAME}{path}", f"handler:{name}", methods, "")
            for path, name, methods, _ in ROUTES
        ]
        for path, name, methods, _ in ROUTES:
            for method in methods:
                matched = _match_registered_web_api(registered, concrete(path).lstrip("/"), method)
                self.assertIsNotNone(matched, f"route {method} {path} does not match")
                _, values = matched
                self.assertTrue(all(value for value in values.values()), f"{path} produced empty params")

    def test_every_route_handler_exists(self) -> None:
        app = AppContainer(Settings(), Path(tempfile.mkdtemp()))
        api = WebApi(app)
        for path, name, _methods, _desc in ROUTES:
            handler = getattr(api, name, None)
            self.assertTrue(callable(handler), f"{path} -> missing handler {name}")


class CommandWiringTests(unittest.TestCase):
    def test_command_group_and_subcommands_registered(self) -> None:
        import plugin_under_test.main  # noqa: F401  (registers handlers)
        from astrbot.core.star.star_handler import star_handlers_registry

        handlers = {handler.handler_name: handler for handler in star_handlers_registry}
        self.assertIn("sbm", handlers)
        self.assertIn("sbm_gc", handlers)

        subcommands = {
            "sbm_status": ("status", ["sbm"]),
            "sbm_ls": ("ls", ["sbm"]),
            "sbm_info": ("info", ["sbm"]),
            "sbm_new": ("new", ["sbm"]),
            "sbm_rm": ("rm", ["sbm"]),
            "sbm_history": ("history", ["sbm"]),
            "sbm_umo": ("umo", ["sbm"]),
            "sbm_gc_status": ("status", ["sbm gc"]),
            "sbm_gc_run": ("run", ["sbm gc"]),
        }
        for handler_name, (command, parents) in subcommands.items():
            handler = handlers[handler_name]
            command_filters = [f for f in handler.event_filters if hasattr(f, "command_name")]
            self.assertTrue(command_filters, f"{handler_name} has no command filter")
            self.assertEqual(command_filters[0].command_name, command)
            self.assertEqual(command_filters[0].parent_command_names, parents)

    def test_exec_commands_are_top_level_and_admin_only(self) -> None:
        import plugin_under_test.main  # noqa: F401
        from astrbot.core.star.filter.permission import PermissionType, PermissionTypeFilter
        from astrbot.core.star.star_handler import star_handlers_registry

        handlers = {handler.handler_name: handler for handler in star_handlers_registry}
        for name in ("sbsh", "sbpy"):
            handler = handlers[name]
            command_filters = [f for f in handler.event_filters if hasattr(f, "command_name")]
            self.assertTrue(command_filters, f"{name} has no command filter")
            self.assertEqual(command_filters[0].command_name, name)
            self.assertEqual(command_filters[0].parent_command_names, [""])
            permissions = [f for f in handler.event_filters if isinstance(f, PermissionTypeFilter)]
            self.assertTrue(permissions, f"{name} lacks a permission filter")
            self.assertEqual(permissions[0].permission_type, PermissionType.ADMIN)

    def test_sbm_commands_require_admin(self) -> None:
        import plugin_under_test.main  # noqa: F401
        from astrbot.core.star.filter.permission import PermissionType, PermissionTypeFilter
        from astrbot.core.star.star_handler import star_handlers_registry

        for handler in star_handlers_registry:
            if not handler.handler_name.startswith("sbm_"):
                continue
            permissions = [f for f in handler.event_filters if isinstance(f, PermissionTypeFilter)]
            self.assertTrue(permissions, f"{handler.handler_name} lacks a permission filter")
            self.assertEqual(permissions[0].permission_type, PermissionType.ADMIN)

    def test_sbm_commands_expose_typed_params(self) -> None:
        import plugin_under_test.main  # noqa: F401
        from astrbot.core.star.star_handler import star_handlers_registry

        handlers = {handler.handler_name: handler for handler in star_handlers_registry}
        expected = {
            "sbm_ls": ["status", "page"],
            "sbm_info": ["sandbox_id"],
            "sbm_new": ["profile", "ttl", "alias"],
            "sbm_rm": ["sandbox_id"],
            "sbm_ttl": ["sandbox_id", "seconds"],
            "sbm_history": ["sandbox_id", "count"],
            "sbm_gc_run": ["tasks", "include_idle"],
        }
        for handler_name, params in expected.items():
            command_filters = [
                f for f in handlers[handler_name].event_filters if hasattr(f, "handler_params")
            ]
            self.assertTrue(command_filters, f"{handler_name} has no command filter")
            self.assertEqual(list(command_filters[0].handler_params), params)


if __name__ == "__main__":
    unittest.main()
