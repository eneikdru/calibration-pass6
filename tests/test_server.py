"""Unit and integration tests for the sensor measurements HTTP server."""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any
import unittest
from unittest import mock

from app.server import PayloadValidationError, create_server, parse_and_validate_payload


class TestPayloadValidation(unittest.TestCase):
    """Unit tests for request payload parsing and validation."""

    def test_valid_payload_returns_normalized_values(self) -> None:
        sensor, value = parse_and_validate_payload(b'{"sensor": "temp-1", "value": 23.5}')
        self.assertEqual(sensor, "temp-1")
        self.assertAlmostEqual(value, 23.5, places=6)

    def test_valid_integer_value_converts_to_float(self) -> None:
        sensor, value = parse_and_validate_payload(b'{"sensor": "hum-1", "value": 42}')
        self.assertEqual(sensor, "hum-1")
        self.assertAlmostEqual(value, 42.0, places=6)

    def test_invalid_payloads_raise_validation_error(self) -> None:
        invalid_bodies = [
            b"",
            b"{malformed",
            b"\xff\xfe",
            b"[]",
            b'"string"',
            b"123",
            b"null",
            b"{}",
            b'{"sensor": "temp-1"}',
            b'{"value": 23.5}',
            b'{"sensor": "", "value": 23.5}',
            b'{"sensor": "   ", "value": 23.5}',
            b'{"sensor": 123, "value": 23.5}',
            b'{"sensor": null, "value": 23.5}',
            b'{"sensor": "temp-1", "value": "23.5"}',
            b'{"sensor": "temp-1", "value": null}',
            b'{"sensor": "temp-1", "value": true}',
            b'{"sensor": "temp-1", "value": false}',
            b'{"sensor": "temp-1", "value": NaN}',
            b'{"sensor": "temp-1", "value": Infinity}',
            b'{"sensor": "temp-1", "value": -Infinity}',
        ]
        for raw_body in invalid_bodies:
            with self.subTest(raw_body=raw_body):
                with self.assertRaises(PayloadValidationError):
                    parse_and_validate_payload(raw_body)


class TestMeasurementServerIntegration(unittest.TestCase):
    """Integration tests for GET /health, POST /measurements, and GET /measurements."""

    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._temp_dir.name) / "test_measurements.db"
        self.server = create_server(host="127.0.0.1", port=0, db_path=self.db_path)
        self.port = int(self.server.server_address[1])
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=5)
        self._temp_dir.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            req_headers = dict(headers) if headers is not None else {}
            if body is not None and "Content-Type" not in req_headers:
                req_headers["Content-Type"] = "application/json"
            conn.request(method, path, body=body, headers=req_headers)
            response = conn.getresponse()
            raw = response.read()
            resp_headers = {k.lower(): v for k, v in response.getheaders()}
            data = json.loads(raw.decode("utf-8"))
            return response.status, resp_headers, data
        finally:
            conn.close()

    def test_get_health_returns_200_ok(self) -> None:
        status, headers, data = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(headers.get("content-type", "").startswith("application/json"))
        self.assertEqual(data, {"status": "ok"})

    def test_get_measurements_empty_initially(self) -> None:
        status, headers, data = self._request("GET", "/measurements")
        self.assertEqual(status, 200)
        self.assertTrue(headers.get("content-type", "").startswith("application/json"))
        self.assertEqual(data, {"items": []})

    def test_post_and_get_measurements_persists_records(self) -> None:
        first_payload = json.dumps({"sensor": "temp-1", "value": 23.5}).encode("utf-8")
        status, headers, created_first = self._request("POST", "/measurements", body=first_payload)
        self.assertEqual(status, 201)
        self.assertTrue(headers.get("content-type", "").startswith("application/json"))
        self.assertIsInstance(created_first["id"], int)
        self.assertEqual(created_first["sensor"], "temp-1")
        self.assertAlmostEqual(float(created_first["value"]), 23.5, places=6)

        second_payload = json.dumps({"sensor": "hum-1", "value": 42}).encode("utf-8")
        status, _, created_second = self._request("POST", "/measurements", body=second_payload)
        self.assertEqual(status, 201)
        self.assertIsInstance(created_second["id"], int)
        self.assertGreater(created_second["id"], created_first["id"])
        self.assertEqual(created_second["sensor"], "hum-1")
        self.assertAlmostEqual(float(created_second["value"]), 42.0, places=6)

        status, _, listed = self._request("GET", "/measurements")
        self.assertEqual(status, 200)
        self.assertIn("items", listed)
        self.assertEqual(len(listed["items"]), 2)
        self.assertEqual(listed["items"][0]["id"], created_first["id"])
        self.assertEqual(listed["items"][0]["sensor"], "temp-1")
        self.assertAlmostEqual(float(listed["items"][0]["value"]), 23.5, places=6)
        self.assertEqual(listed["items"][1]["id"], created_second["id"])
        self.assertEqual(listed["items"][1]["sensor"], "hum-1")
        self.assertAlmostEqual(float(listed["items"][1]["value"]), 42.0, places=6)

    def test_post_measurements_validation_errors_return_400_without_persisting(self) -> None:
        invalid_payloads = [
            b"{not-json",
            b"",
            b"[1, 2, 3]",
            b'{"sensor": "temp-1"}',
            b'{"value": 23.5}',
            b'{"sensor": "", "value": 23.5}',
            b'{"sensor": "   ", "value": 23.5}',
            b'{"sensor": 42, "value": 23.5}',
            b'{"sensor": "temp-1", "value": "23.5"}',
            b'{"sensor": "temp-1", "value": true}',
            b'{"sensor": "temp-1", "value": false}',
            b'{"sensor": "temp-1", "value": NaN}',
        ]
        for raw_body in invalid_payloads:
            with self.subTest(raw_body=raw_body):
                status, headers, data = self._request("POST", "/measurements", body=raw_body)
                self.assertEqual(status, 400)
                self.assertTrue(headers.get("content-type", "").startswith("application/json"))
                self.assertIn("error", data)
                self.assertIsInstance(data["error"], str)

        status, _, listed = self._request("GET", "/measurements")
        self.assertEqual(status, 200)
        self.assertEqual(listed, {"items": []})

    def test_unknown_route_returns_404(self) -> None:
        for method in ("GET", "POST"):
            with self.subTest(method=method):
                body = b"{}" if method == "POST" else None
                status, _, data = self._request(method, "/unknown", body=body)
                self.assertEqual(status, 404)
                self.assertIn("error", data)

    def test_method_not_allowed_returns_405(self) -> None:
        status, _, data = self._request("POST", "/health", body=b"{}")
        self.assertEqual(status, 405)
        self.assertIn("error", data)

        status, _, data = self._request("DELETE", "/measurements")
        self.assertEqual(status, 405)
        self.assertIn("error", data)

    def test_create_server_respects_db_path_env_variable(self) -> None:
        env_db_path = Path(self._temp_dir.name) / "env_subdir" / "env.db"
        with mock.patch.dict(os.environ, {"DB_PATH": str(env_db_path)}, clear=False):
            env_server = create_server(host="127.0.0.1", port=0)
            env_port = int(env_server.server_address[1])
            thread = threading.Thread(target=env_server.serve_forever, daemon=True)
            thread.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", env_port, timeout=5)
                try:
                    payload = json.dumps({"sensor": "env-sensor", "value": 19.25}).encode("utf-8")
                    conn.request(
                        "POST",
                        "/measurements",
                        body=payload,
                        headers={"Content-Type": "application/json"},
                    )
                    resp = conn.getresponse()
                    self.assertEqual(resp.status, 201)
                    resp.read()
                finally:
                    conn.close()

                self.assertTrue(env_db_path.exists())
            finally:
                env_server.shutdown()
                env_server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
