"""HTTP server for the sensor measurements API using Python's standard library."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import math
import os
from typing import Any
from urllib.parse import urlsplit

from app.storage import MeasurementStore, init_db, validate_measurement

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8000
MAX_BODY_BYTES = 1_048_576

logger = logging.getLogger(__name__)


class PayloadValidationError(ValueError):
    """Raised when a client request payload fails API contract validation."""


def _reject_non_finite_constant(constant: str) -> Any:
    raise PayloadValidationError(f"Non-finite numeric constant is not allowed: {constant}")


def parse_and_validate_payload(raw_body: bytes) -> tuple[str, float]:
    """Parse raw JSON request bytes and validate sensor measurement fields."""
    if not raw_body:
        raise PayloadValidationError("Request body must not be empty")

    try:
        decoded = raw_body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PayloadValidationError("Request body must be valid UTF-8") from exc

    try:
        payload = json.loads(decoded, parse_constant=_reject_non_finite_constant)
    except PayloadValidationError:
        raise
    except json.JSONDecodeError as exc:
        raise PayloadValidationError("Malformed JSON payload") from exc

    if not isinstance(payload, dict):
        raise PayloadValidationError("JSON payload must be an object")

    if "sensor" not in payload or "value" not in payload:
        raise PayloadValidationError("Fields 'sensor' and 'value' are required")

    sensor = payload["sensor"]
    value = payload["value"]

    if not isinstance(sensor, str) or not sensor.strip():
        raise PayloadValidationError("Field 'sensor' must be a non-empty string")

    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PayloadValidationError("Field 'value' must be a finite number")

    try:
        return validate_measurement(sensor, value)
    except (ValueError, TypeError) as exc:
        raise PayloadValidationError(str(exc)) from exc


class MeasurementHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server bound to a MeasurementStore instance."""

    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        request_handler_class: type[BaseHTTPRequestHandler],
        store: MeasurementStore,
    ) -> None:
        self.store = store
        super().__init__(server_address, request_handler_class)


class MeasurementRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for /health and /measurements endpoints."""

    server: MeasurementHTTPServer

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_request_body(self) -> bytes:
        content_length_header = self.headers.get("Content-Length")
        if content_length_header is None:
            raise PayloadValidationError("Missing Content-Length header")

        try:
            content_length = int(content_length_header)
        except ValueError as exc:
            raise PayloadValidationError("Invalid Content-Length header") from exc

        if content_length < 0:
            raise PayloadValidationError("Content-Length must be non-negative")

        if content_length > MAX_BODY_BYTES:
            raise PayloadValidationError("Request body exceeds maximum allowed size")

        return self.rfile.read(content_length)

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path

        if path == "/health":
            self._send_json(200, {"status": "ok"})
            return

        if path == "/measurements":
            try:
                items = self.server.store.list_all()
                self._send_json(200, {"items": items})
            except Exception:
                logger.exception("Failed to list measurements on GET %s", path)
                self._send_json(500, {"error": "Internal server error"})
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path

        if path == "/health":
            self._send_json(405, {"error": "Method not allowed"})
            return

        if path != "/measurements":
            self._send_json(404, {"error": "Not found"})
            return

        try:
            raw_body = self._read_request_body()
            sensor, value = parse_and_validate_payload(raw_body)
            record = self.server.store.insert(sensor, value)
            self._send_json(201, dict(record))
        except PayloadValidationError as exc:
            logger.warning("Validation error on POST %s: %s", path, exc)
            self._send_json(400, {"error": str(exc)})
        except Exception:
            logger.exception("Failed to persist measurement on POST %s", path)
            self._send_json(500, {"error": "Internal server error"})

    def _handle_unsupported_method(self) -> None:
        path = urlsplit(self.path).path
        if path in {"/health", "/measurements"}:
            self._send_json(405, {"error": "Method not allowed"})
            return
        self._send_json(404, {"error": "Not found"})

    do_PUT = _handle_unsupported_method  # noqa: N802
    do_DELETE = _handle_unsupported_method  # noqa: N802
    do_PATCH = _handle_unsupported_method  # noqa: N802

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        logger.info("%s - %s", self.address_string(), format % args)


def create_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    db_path: str | os.PathLike[str] | None = None,
) -> MeasurementHTTPServer:
    """Initialize SQLite storage and create a configured HTTP server."""
    resolved_db_path = init_db(db_path)
    store = MeasurementStore(db_path=resolved_db_path)
    return MeasurementHTTPServer((host, port), MeasurementRequestHandler, store=store)


def run_server(
    host: str | None = None,
    port: int | None = None,
    db_path: str | os.PathLike[str] | None = None,
) -> None:
    """Run the measurements HTTP server until interrupted."""
    resolved_host = host if host is not None else os.environ.get("HOST", DEFAULT_HOST)
    resolved_port = port if port is not None else int(os.environ.get("PORT", str(DEFAULT_PORT)))
    server = create_server(host=resolved_host, port=resolved_port, db_path=db_path)
    bound_host, bound_port = server.server_address[:2]
    logger.info("Measurements server listening on http://%s:%s", bound_host, bound_port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down measurements server")
    finally:
        server.server_close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    run_server()
