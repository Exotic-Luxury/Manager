import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


class JsonFormatter(logging.Formatter):
    """Only bounded operational metadata is added; no bodies or credentials."""

    fields = (
        "request_id",
        "method",
        "route",
        "status_code",
        "duration_ms",
        "event_id",
        "delivery_id",
        "delivery_status",
        "attempt",
        "error_code",
        "worker_id",
        "service_credential_id",
    )

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage() if record.name.startswith("apps.") else "Application event"
        data = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat().replace("+00:00", "Z"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": message,
        }
        request_id = request_id_var.get()
        if request_id:
            data["request_id"] = request_id
        for field in self.fields:
            if hasattr(record, field):
                data[field] = getattr(record, field)
        if record.exc_info:
            data["error_code"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
        return json.dumps(data, ensure_ascii=False, default=str, separators=(",", ":"))
