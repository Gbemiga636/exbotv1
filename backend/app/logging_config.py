"""JSON logs with secret redaction."""

import json
import logging
import sys
from datetime import datetime, timezone

REDACT_KEYS = {
    "api_key",
    "api_secret",
    "secret",
    "password",
    "passphrase",
    "authorization",
    "token",
    "exbot_secret_key",
    "exbot_encryption_key",
    "llm_api_key",
}


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        lowered = message.lower()
        if any(key in lowered for key in ("api_secret", "apikey", "api_key=", "authorization:", "service_role", "supabase_anon", "supabase_service")):
            record.msg = "[redacted log line]"
            record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging() -> None:
    root = logging.getLogger()
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactingFilter())
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)
