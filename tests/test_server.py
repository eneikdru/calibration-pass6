"""Unit and integration tests for the sensor measurements HTTP server."""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
from typing import Any
import unittest
from unittest import mock

from app.server import PayloadValidationError, create_server, parse_and_validate_payload
from app.storage import (
    MeasurementStore,
    get_db_path,
    get_measurement,
    init_db,
    insert_measurement,
    list_measurements,
    validate_measurement,
)


class TestPayloadValidation(unittest.TestCase):
    """Unit tests for request payload parsing and validation."""

    def test_valid_payload_returns_normalized_values(self) -> None:
        sensor, value = parse_and_validate_payload(b'{"sensor": "temp-1", "value": 23.5}')
        self.assertEqual(sensor, "temp-1")
        self.assertAlmostEqual(value, 23.5, places=6)

    def test_valid_integer_value_converts_to_float(self) -> None:
        sensor, value = parse_and_validate_payload(b'{"sensor": "hum-1", "value": 42}')
        self.assertEqual(sensor, "hum-1")
        self.assertIsInstance(value, float)
        self.assertAlmostEqual(value, 42.0, places=6)

    def test_valid_negative_and_zero_values(self) -> None:
        cases = [
            (b'{"sensor": "temp-zero", "value": 0}', "temp-zero", 0.0),
            (b'{"sensor": "temp-neg", "value": -12.75}', "temp-neg", -12.75),
        ]
        for raw_body, expected_sensor, expected_value in cases:
            with self.subTest(raw_body=raw_body):
                sensor, value = parse_and_validate_payload(raw_body)
                self.assertEqual(sensor, expected_sensor)
                self.assertAlmostEqual(value, expected_value, places=6)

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


class TestStorageAndValidationHelpers(unittest.TestCase):
    """Unit tests for storage and validation helpers using an isolated DB_PATH."""

    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._temp_dir.name) / "unit_measurements.db"

    def tearDown(self) -> None:
        self._temp_dir.cleanup()

    def test_validate_measurement_accepts_valid_inputs(self) -> None:
        sensor, value = validate_measurement("temp-1", 23.5)
        self.assertEqual(sensor, "temp-1")
        self.assertAlmostEqual(value, 23.5, places=6)

        sensor_int, value_int = validate_measurement("hum-1", 50)
        self.assertEqual(sensor_int, "hum-1")
        self.assertIsInstance(value_int, float)
        self.assertAlmostEqual(value_int, 50.0, places=6)

    def test_validate_measurement_rejects_invalid_inputs(self) -> None:
        invalid_cases: list[tuple[Any, Any]] = [
            ("", 1.0),
            ("   ", 1.0),
            (None, 1.0),
            (42, 1.0),
            ("temp-1", "23.5"),
            ("temp-1", None),
            ("temp-1", True),
            ("temp-1", False),
            ("temp-1", float("nan")),
            ("temp-1", float("inf")),
            ("temp-1", float("-inf")),
        ]
        for sensor, value in invalid_cases:
            with self.subTest(sensor=sensor, value=value):
                with self.assertRaises(ValueError):
                    validate_measurement(sensor, value)

    def test_storage_helpers_persist_and_reject_via_db_path_env(self) -> None:
        with mock.patch.dict(os.environ, {"DB_PATH": str(self.db_path)}, clear=False):
            self.assertEqual(get_db_path(), str(self.db_path))
            self.assertEqual(init_db(), str(self.db_path))
            self.assertTrue(self.db_path.is_file())

            first = insert_measurement("temp-1", 23.5)
            second = insert_measurement("hum-1", 40)

            self.assertEqual(first["id"], 1)
            self.assertEqual(first["sensor"], "temp-1")
            self.assertAlmostEqual(first["value"], 23.5, places=6)

            self.assertEqual(second["id"], 2)
            self.assertEqual(second["sensor"], "hum-1")
            self.assertAlmostEqual(second["value"], 40.0, places=6)

            for bad_sensor, bad_value in (("", 1.0), ("temp-1", True), ("temp-1", float("nan"))):
                with self.subTest(bad_sensor=bad_sensor, bad_value=bad_value):
                    with self.assertRaises(ValueError):
                        insert_measurement(bad_sensor, bad_value)  # type: ignore[arg-type]

            items = list_measurements()
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0]["id"], first["id"])
            self.assertEqual(items[0]["sensor"], "temp-1")
            self.assertAlmostEqual(items[0]["value"], 23.5, places=6)
            self.assertEqual(items[1]["id"], second["id"])
            self.assertEqual(items[1]["sensor"], "hum-1")
            self.assertAlmostEqual(items[1]["value"], 40.0, places=6)

            fetched = get_measurement(first["id"])
            self.assertIsNotNone(fetched)
            assert fetched is not None
            self.assertEqual(fetched["sensor"], "temp-1")
            self.assertAlmostEqual(fetched["value"], 23.5, places=6)
            self.assertIsNone(get_measurement(99999))

    def test_measurement_store_uses_db_path_env(self) -> None:
        with mock.patch.dict(os.environ, {"DB_PATH": str(self.db_path)}, clear=False):
            store = MeasurementStore()
            created = store.insert("pressure-1", 1013.25)
            self.assertEqual(created["id"], 1)
            self.assertEqual(created["sensor"], "pressure-1")
            self.assertAlmostEqual(created["value"], 1013.25, places=6)
            self.assertEqual(store.get(created["id"]), created)
            self.assertEqual(store.list_all(), [created])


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
        port: int | None = None,
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        target_port = self.port if port is None else port
        conn = http.client.HTTPConnection("127.0.0.1", target_port, timeout=5)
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

    def _count_db_rows(self, db_path: Path | None = None) -> int:
        target_db = self.db_path if db_path is None else db_path
        conn = sqlite3.connect(target_db)
        try:
            row = conn.execute("SELECT COUNT(*) FROM measurements").fetchone()
            return int(row[0]) if row is not None else 0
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
        self.assertEqual(set(created_first.keys()), {"id", "sensor", "value"})
        self.assertIsInstance(created_first["id"], int)
        self.assertEqual(created_first["sensor"], "temp-1")
        self.assertAlmostEqual(float(created_first["value"]), 23.5, places=6)

        second_payload = json.dumps({"sensor": "hum-1", "value": 42}).encode("utf-8")
        status, _, created_second = self._request("POST", "/measurements", body=second_payload)
        self.assertEqual(status, 201)
        self.assertEqual(set(created_second.keys()), {"id", "sensor", "value"})
        self.assertIsInstance(created_second["id"], int)
        self.assertGreater(created_second["id"], created_first["id"])
        self.assertEqual(created_second["sensor"], "hum-1")
        self.assertAlmostEqual(float(created_second["value"]), 42.0, places=6)

        third_payload = json.dumps({"sensor": "temp-2", "value": -5.25}).encode("utf-8")
        status, _, created_third = self._request("POST", "/measurements", body=third_payload)
        self.assertEqual(status, 201)
        self.assertGreater(created_third["id"], created_second["id"])
        self.assertEqual(created_third["sensor"], "temp-2")
        self.assertAlmostEqual(float(created_third["value"]), -5.25, places=6)

        status, _, listed = self._request("GET", "/measurements")
        self.assertEqual(status, 200)
        self.assertEqual(set(listed.keys()), {"items"})
        self.assertEqual(len(listed["items"]), 3)
        self.assertEqual(listed["items"][0]["id"], created_first["id"])
        self.assertEqual(listed["items"][0]["sensor"], "temp-1")
        self.assertAlmostEqual(float(listed["items"][0]["value"]), 23.5, places=6)
        self.assertEqual(listed["items"][1]["id"], created_second["id"])
        self.assertEqual(listed["items"][1]["sensor"], "hum-1")
        self.assertAlmostEqual(float(listed["items"][1]["value"]), 42.0, places=6)
        self.assertEqual(listed["items"][2]["id"], created_third["id"])
        self.assertEqual(listed["items"][2]["sensor"], "temp-2")
        self.assertAlmostEqual(float(listed["items"][2]["value"]), -5.25, places=6)

        self.assertEqual(self._count_db_rows(), 3)

    def test_post_measurements_validation_errors_return_400_without_persisting(self) -> None:
        invalid_payloads = [
            b"{not-json",
            b"",
            b"\xff\xfe",
            b"[1, 2, 3]",
            b'"string"',
            b"123",
            b"null",
            b"{}",
            b'{"sensor": "temp-1"}',
            b'{"value": 23.5}',
            b'{"sensor": "", "value": 23.5}',
            b'{"sensor": "   ", "value": 23.5}',
            b'{"sensor": 42, "value": 23.5}',
            b'{"sensor": null, "value": 23.5}',
            b'{"sensor": "temp-1", "value": "23.5"}',
            b'{"sensor": "temp-1", "value": null}',
            b'{"sensor": "temp-1", "value": true}',
            b'{"sensor": "temp-1", "value": false}',
            b'{"sensor": "temp-1", "value": NaN}',
            b'{"sensor": "temp-1", "value": Infinity}',
            b'{"sensor": "temp-1", "value": -Infinity}',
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
        self.assertEqual(self._count_db_rows(), 0)

    def test_measurements_persist_across_server_restart(self) -> None:
        restart_db = Path(self._temp_dir.name) / "restart.db"
        first_server = create_server(host="127.0.0.1", port=0, db_path=restart_db)
        first_port = int(first_server.server_address[1])
        first_thread = threading.Thread(target=first_server.serve_forever, daemon=True)
        first_thread.start()
        try:
            payload = json.dumps({"sensor": "temp-1", "value": 23.5}).encode("utf-8")
            status, _, created = self._request("POST", "/measurements", body=payload, port=first_port)
            self.assertEqual(status, 201)
        finally:
            first_server.shutdown()
            first_server.server_close()
            first_thread.join(timeout=5)

        second_server = create_server(host="127.0.0.1", port=0, db_path=restart_db)
        second_port = int(second_server.server_address[1])
        second_thread = threading.Thread(target=second_server.serve_forever, daemon=True)
        second_thread.start()
        try:
            status, _, listed = self._request("GET", "/measurements", port=second_port)
            self.assertEqual(status, 200)
            self.assertEqual(len(listed["items"]), 1)
            self.assertEqual(listed["items"][0]["id"], created["id"])
            self.assertEqual(listed["items"][0]["sensor"], "temp-1")
            self.assertAlmostEqual(float(listed["items"][0]["value"]), 23.5, places=6)
        finally:
            second_server.shutdown()
            second_server.server_close()
            second_thread.join(timeout=5)

    def test_unknown_route_returns_404(self) -> None:
        for method in ("GET", "POST", "DELETE"):
            with self.subTest(method=method):
                body = b"{}" if method == "POST" else None
                status, _, data = self._request(method, "/unknown", body=body)
                self.assertEqual(status, 404)
                self.assertIn("error", data)

    def test_method_not_allowed_returns_405(self) -> None:
        for method, path in (
            ("POST", "/health"),
            ("PUT", "/health"),
            ("PATCH", "/health"),
            ("DELETE", "/health"),
            ("PUT", "/measurements"),
            ("PATCH", "/measurements"),
            ("DELETE", "/measurements"),
        ):
            with self.subTest(method=method, path=path):
                body = b"{}" if method in ("POST", "PUT", "PATCH") else None
                status, _, data = self._request(method, path, body=body)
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
                payload = json.dumps({"sensor": "env-sensor", "value": 19.25}).encode("utf-8")
                status, _, created = self._request(
                    "POST", "/measurements", body=payload, port=env_port
                )
                self.assertEqual(status, 201)
                self.assertEqual(created["sensor"], "env-sensor")
                self.assertAlmostEqual(float(created["value"]), 19.25, places=6)

                status, _, listed = self._request("GET", "/measurements", port=env_port)
                self.assertEqual(status, 200)
                self.assertEqual(len(listed["items"]), 1)
                self.assertEqual(listed["items"][0]["sensor"], "env-sensor")
                self.assertAlmostEqual(float(listed["items"][0]["value"]), 19.25, places=6)
                self.assertTrue(env_db_path.is_file())
            finally:
                env_server.shutdown()
                env_server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
