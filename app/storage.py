"""SQLite persistence layer for sensor measurements using Python 3.12 stdlib."""

from __future__ import annotations

from contextlib import contextmanager
import math
import os
from pathlib import Path
import sqlite3
from typing import Any, Iterator, TypedDict

DEFAULT_DB_PATH = "/tmp/measurements.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS measurements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sensor TEXT NOT NULL CHECK (length(trim(sensor)) > 0),
    value REAL NOT NULL
)
"""


class Measurement(TypedDict):
    """Typed representation of a persisted sensor measurement."""

    id: int
    sensor: str
    value: float


def get_db_path(db_path: str | os.PathLike[str] | None = None) -> str:
    """Resolve the SQLite database path from argument, DB_PATH env var, or default."""
    if db_path is not None:
        resolved = str(db_path).strip()
        if resolved:
            return resolved
    env_path = os.environ.get("DB_PATH", "").strip()
    if env_path:
        return env_path
    return DEFAULT_DB_PATH


def _ensure_parent_dir(db_path: str) -> None:
    """Create parent directories for file-backed SQLite databases."""
    if db_path == ":memory:" or db_path.startswith("file:"):
        return
    parent = Path(db_path).parent
    if str(parent) not in ("", "."):
        parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def get_connection(
    db_path: str | os.PathLike[str] | None = None,
) -> Iterator[sqlite3.Connection]:
    """Open a transactional SQLite connection configured with WAL mode."""
    resolved = get_db_path(db_path)
    _ensure_parent_dir(resolved)
    conn = sqlite3.connect(resolved)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | os.PathLike[str] | None = None) -> str:
    """Initialize the SQLite database file and measurements table."""
    resolved = get_db_path(db_path)
    with get_connection(resolved) as conn:
        conn.execute(SCHEMA_SQL)
    return resolved


def validate_measurement(sensor: Any, value: Any) -> tuple[str, float]:
    """Validate and normalize measurement fields before persistence."""
    if not isinstance(sensor, str) or not sensor.strip():
        raise ValueError("sensor must be a non-empty string")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("value must be a finite number")
    numeric_value = float(value)
    if not math.isfinite(numeric_value):
        raise ValueError("value must be a finite number")
    return sensor, numeric_value


def insert_measurement(
    sensor: str,
    value: int | float,
    db_path: str | os.PathLike[str] | None = None,
) -> Measurement:
    """Persist a validated sensor measurement and return its stored record."""
    clean_sensor, numeric_value = validate_measurement(sensor, value)
    with get_connection(db_path) as conn:
        conn.execute(SCHEMA_SQL)
        cursor = conn.execute(
            "INSERT INTO measurements (sensor, value) VALUES (?, ?)",
            (clean_sensor, numeric_value),
        )
        row_id = cursor.lastrowid
        if row_id is None:
            raise RuntimeError("Failed to retrieve inserted measurement id")
    return {
        "id": int(row_id),
        "sensor": clean_sensor,
        "value": numeric_value,
    }


def list_measurements(
    db_path: str | os.PathLike[str] | None = None,
) -> list[Measurement]:
    """Return all persisted measurements ordered deterministically by id ascending."""
    with get_connection(db_path) as conn:
        conn.execute(SCHEMA_SQL)
        rows = conn.execute(
            "SELECT id, sensor, value FROM measurements ORDER BY id ASC"
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "sensor": str(row["sensor"]),
            "value": float(row["value"]),
        }
        for row in rows
    ]


def get_measurement(
    measurement_id: int,
    db_path: str | os.PathLike[str] | None = None,
) -> Measurement | None:
    """Fetch a single persisted measurement by integer id, or None if not found."""
    if isinstance(measurement_id, bool) or not isinstance(measurement_id, int):
        raise ValueError("measurement_id must be an integer")
    with get_connection(db_path) as conn:
        conn.execute(SCHEMA_SQL)
        row = conn.execute(
            "SELECT id, sensor, value FROM measurements WHERE id = ?",
            (measurement_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": int(row["id"]),
        "sensor": str(row["sensor"]),
        "value": float(row["value"]),
    }


class MeasurementStore:
    """Thin stateful wrapper around the SQLite measurement storage functions."""

    def __init__(self, db_path: str | os.PathLike[str] | None = None) -> None:
        self.db_path = get_db_path(db_path)
        init_db(self.db_path)

    def insert(self, sensor: str, value: int | float) -> Measurement:
        return insert_measurement(sensor, value, db_path=self.db_path)

    def list_all(self) -> list[Measurement]:
        return list_measurements(db_path=self.db_path)

    def get(self, measurement_id: int) -> Measurement | None:
        return get_measurement(measurement_id, db_path=self.db_path)
