"""
Structured JSON logging with built-in PII redaction.

Why this exists: in a sales agent, *every* log line is a candidate for
containing a phone number, email, or raw customer message. If logs ship to
a third-party aggregator (Datadog, CloudWatch, etc.) that's a compliance
problem waiting to happen. So we redact at the logging layer itself, not
on a best-effort basis at each call site.
"""
import logging
import re
import sys

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"(?:\+?\d[\d\-\s]{7,}\d)")


def mask_pii(text: str) -> str:
    """Best-effort redaction of emails/phone numbers from free text before logging."""
    if not text:
        return text
    text = _EMAIL_RE.sub("[email-redacted]", text)
    text = _PHONE_RE.sub("[phone-redacted]", text)
    return text


class PiiRedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = mask_pii(record.msg)
        return True


class SimpleJsonFormatter(logging.Formatter):
    """Minimal JSON formatter (avoids pulling in an extra dependency)."""

    def format(self, record: logging.LogRecord) -> str:
        import json

        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(SimpleJsonFormatter())
    handler.addFilter(PiiRedactingFilter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    # Never let third-party libs accidentally log request bodies at DEBUG
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
