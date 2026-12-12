"""Path validation rules shared by filesystem and shell calls."""

from __future__ import annotations

import unittest

from ._bootstrap import install

install()

from plugin_under_test.core.errors import NeoError  # noqa: E402
from plugin_under_test.core.paths import (  # noqa: E402
    join_workspace_path,
    normalize_workspace_path,
    safe_filename,
)


class NormalizePathTests(unittest.TestCase):
    def test_keeps_relative_path(self) -> None:
        self.assertEqual(normalize_workspace_path("reports/out.txt"), "reports/out.txt")

    def test_strips_leading_dot_and_slashes(self) -> None:
        self.assertEqual(normalize_workspace_path("./a//b/"), "a/b")

    def test_root_allowed_only_when_requested(self) -> None:
        self.assertEqual(normalize_workspace_path(".", allow_root=True), ".")
        with self.assertRaises(NeoError):
            normalize_workspace_path("")

    def test_rejects_absolute_posix_path(self) -> None:
        with self.assertRaises(NeoError) as ctx:
            normalize_workspace_path("/workspace/a.txt")
        self.assertEqual(ctx.exception.code, "invalid_path")

    def test_rejects_windows_absolute_path(self) -> None:
        with self.assertRaises(NeoError) as ctx:
            normalize_workspace_path("C:/temp/a.txt")
        self.assertEqual(ctx.exception.code, "invalid_path")

    def test_rejects_traversal(self) -> None:
        with self.assertRaises(NeoError) as ctx:
            normalize_workspace_path("a/../../etc/passwd")
        self.assertEqual(ctx.exception.code, "invalid_path")

    def test_rejects_control_characters(self) -> None:
        with self.assertRaises(NeoError):
            normalize_workspace_path("a\x00b")

    def test_converts_backslashes(self) -> None:
        self.assertEqual(normalize_workspace_path("a\\b\\c.txt"), "a/b/c.txt")


class JoinPathTests(unittest.TestCase):
    def test_joins_at_root(self) -> None:
        self.assertEqual(join_workspace_path(".", "a.txt"), "a.txt")

    def test_joins_in_directory(self) -> None:
        self.assertEqual(join_workspace_path("data", "a.txt"), "data/a.txt")

    def test_rejects_nested_name(self) -> None:
        with self.assertRaises(NeoError):
            join_workspace_path("data", "../escape.txt")


class SafeFilenameTests(unittest.TestCase):
    def test_strips_directories(self) -> None:
        self.assertEqual(safe_filename("/tmp/x/report.csv"), "report.csv")

    def test_falls_back(self) -> None:
        self.assertEqual(safe_filename(""), "download.bin")
        self.assertEqual(safe_filename(".."), "download.bin")


if __name__ == "__main__":
    unittest.main()
