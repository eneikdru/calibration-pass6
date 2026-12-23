"""Focused unit tests for the SQLite measurement storage layer."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

from app.storage import (
    DEFAULT_DB_PATH,
    MeasurementStore,
    get_db_path,
    get_measurement,
    init_db,
    insert_measurement,
    list_measurements,
)


class TestMeasurementStorage(unittest.TestCase):
    def test_default_db_path_when_env_unset(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(get_db_path(), DEFAULT_DB_PATH)
            self.assertEqual(get_db_path(), "/tmp/measurements.db")

    def test_custom_db_path_from_env_initializes_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "custom.db"
            with mock.patch.dict(os.environ, {"DB_PATH": str(db_file)}, clear=False):
                resolved = init_db()
                self.assertEqual(resolved, str(db_file))
                self.assertTrue(db_file.is_file())

            conn = sqlite3.connect(db_file)
            try:
                columns = [
                    row[1]
                    for row in conn.execute("PRAGMA table_info(measurements)").fetchall()
                ]
                journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            finally:
                conn.close()

            self.assertEqual(columns, ["id", "sensor", "value"])
            self.assertEqual(journal_mode.lower(), "wal")

    def test_explicit_db_path_creates_parent_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            nested_db = Path(tmpdir) / "nested" / "dir" / "sensors.db"
            resolved = init_db(nested_db)
            self.assertEqual(resolved, str(nested_db))
            self.assertTrue(nested_db.is_file())

    def test_init_db_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "idempotent.db"
            init_db(db_file)
            insert_measurement("temp-1", 21.5, db_path=db_file)
            init_db(db_file)
            items = list_measurements(db_path=db_file)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["sensor"], "temp-1")
            self.assertAlmostEqual(items[0]["value"], 21.5)

    def test_insert_and_list_measurements_deterministic_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "ordered.db"
            init_db(db_file)

            first = insert_measurement("temp-1", 23.5, db_path=db_file)
            second = insert_measurement("humidity-2", 60, db_path=db_file)
            third = insert_measurement("temp-1", -4.25, db_path=db_file)

            self.assertIsInstance(first["id"], int)
            self.assertIsInstance(first["sensor"], str)
            self.assertIsInstance(first["value"], float)
            self.assertIsInstance(second["value"], float)

            self.assertEqual(first["id"], 1)
            self.assertEqual(second["id"], 2)
            self.assertEqual(third["id"], 3)

            items = list_measurements(db_path=db_file)
            self.assertEqual([item["id"] for item in items], [1, 2, 3])
            self.assertEqual(
                [item["sensor"] for item in items],
                ["temp-1", "humidity-2", "temp-1"],
            )
            self.assertAlmostEqual(items[0]["value"], 23.5)
            self.assertAlmostEqual(items[1]["value"], 60.0)
            self.assertAlmostEqual(items[2]["value"], -4.25)

    def test_get_measurement_by_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "lookup.db"
            created = insert_measurement("pressure-1", 1013.25, db_path=db_file)
            fetched = get_measurement(created["id"], db_path=db_file)
            self.assertIsNotNone(fetched)
            assert fetched is not None
            self.assertEqual(fetched["id"], created["id"])
            self.assertEqual(fetched["sensor"], "pressure-1")
            self.assertAlmostEqual(fetched["value"], 1013.25)
            self.assertIsNone(get_measurement(9999, db_path=db_file))

    def test_validation_rejects_invalid_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "validation.db"
            init_db(db_file)

            invalid_cases: list[tuple[object, object]] = [
                ("", 10.0),
                ("   ", 10.0),
                (None, 10.0),
                (123, 10.0),
                ("temp-1", True),
                ("temp-1", False),
                ("temp-1", "23.5"),
                ("temp-1", None),
                ("temp-1", float("nan")),
                ("temp-1", float("inf")),
                ("temp-1", float("-inf")),
            ]
            for sensor, value in invalid_cases:
                with self.subTest(sensor=sensor, value=value):
                    with self.assertRaises(ValueError):
                        insert_measurement(sensor, value, db_path=db_file)  # type: ignore[arg-type]

            self.assertEqual(list_measurements(db_path=db_file), [])

    def test_measurement_store_wrapper(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "store.db"
            store = MeasurementStore(db_file)
            created = store.insert("temp-9", 18.75)
            self.assertEqual(created["id"], 1)
            self.assertEqual(store.get(1), created)
            self.assertEqual(store.list_all(), [created])


if __name__ == "__main__":
    unittest.main()
