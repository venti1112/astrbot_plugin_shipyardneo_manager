"""Error normalization from Bay responses."""

from __future__ import annotations

import unittest

from ._bootstrap import install

install()

from plugin_under_test.core.errors import NeoError, from_http  # noqa: E402


class FromHttpTests(unittest.TestCase):
    def test_reads_bay_error_envelope(self) -> None:
        error = from_http(
            409,
            {
                "error": {
                    "code": "sandbox_expired",
                    "message": "sandbox is expired, cannot extend ttl",
                    "request_id": "req-1",
                    "details": {},
                }
            },
        )
        self.assertEqual(error.code, "sandbox_expired")
        self.assertEqual(error.status, 409)
        self.assertEqual(error.request_id, "req-1")
        self.assertEqual(error.hint_key, "hint.sandbox_expired")

    def test_extracts_capability_params(self) -> None:
        error = from_http(
            400,
            {
                "error": {
                    "code": "capability_not_supported",
                    "message": "Profile 'python-default' does not support capability: browser",
                    "details": {
                        "capability": "browser",
                        "available": ["filesystem", "python", "shell"],
                    },
                }
            },
        )
        self.assertEqual(error.params["capability"], "browser")
        self.assertIn("filesystem", error.params["available"])

    def test_extracts_conflicting_sandboxes(self) -> None:
        error = from_http(
            409,
            {
                "error": {
                    "code": "conflict",
                    "message": "Cargo is still referenced by active sandboxes",
                    "details": {"active_sandbox_ids": ["sbx_1", "sbx_2"]},
                }
            },
        )
        self.assertEqual(error.params["active_sandbox_ids"], "sbx_1, sbx_2")

    def test_falls_back_to_status_mapping(self) -> None:
        error = from_http(401, {"detail": "Not authenticated"})
        self.assertEqual(error.code, "validation_error")

        error = from_http(401, {})
        self.assertEqual(error.code, "unauthorized")

    def test_falls_back_to_generic_message(self) -> None:
        error = from_http(500, {})
        self.assertEqual(error.code, "internal_error")
        self.assertIn("500", error.message)

    def test_validation_detail_list(self) -> None:
        error = from_http(400, {"detail": [{"loc": ["body"], "msg": "bad"}]})
        self.assertEqual(error.code, "validation_error")

    def test_unknown_code_defaults_to_500(self) -> None:
        error = from_http(418, {"error": {"code": "teapot", "message": "short and stout"}})
        self.assertEqual(error.code, "teapot")
        self.assertEqual(error.status, 418)

    def test_to_dict_is_json_safe(self) -> None:
        error = NeoError("not_found", "missing", request_id="r", details={"a": 1})
        payload = error.to_dict()
        self.assertEqual(payload["code"], "not_found")
        self.assertEqual(payload["status"], 404)
        self.assertEqual(payload["details"], {"a": 1})


if __name__ == "__main__":
    unittest.main()
