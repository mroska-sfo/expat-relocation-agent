"""Structured JSON logging via structlog with OTel trace correlation & PII redaction."""

from __future__ import annotations

import sys
from typing import Any, TextIO

import structlog

from app.observability.tracing import get_current_trace_context
from app.security.pii_redactor import get_pii_redactor


def _add_cloud_severity(
    _logger: Any,
    method_name: str,
    event_dict: dict[str, Any],
) -> dict[str, Any]:
    """Map structlog level to Google Cloud Logging severity."""
    event_dict["severity"] = method_name.upper()
    return event_dict


def _inject_otel_trace(
    _logger: Any,
    _method_name: str,
    event_dict: dict[str, Any],
) -> dict[str, Any]:
    """Attach active OpenTelemetry trace_id and span_id to every JSON log entry."""
    trace_ctx = get_current_trace_context()
    event_dict.setdefault("trace_id", trace_ctx["trace_id"])
    event_dict.setdefault("span_id", trace_ctx["span_id"])
    return event_dict


def _redact_pii_processor(
    _logger: Any,
    _method_name: str,
    event_dict: dict[str, Any],
) -> dict[str, Any]:
    """Actively scrub PII from every structured log field prior to emission."""
    redactor = get_pii_redactor()
    return redactor.redact_value(event_dict)


def configure_structured_logging(stream: TextIO | None = None) -> None:
    """Configure process-wide JSON structured logging with PII scrubbing."""
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _add_cloud_severity,
            _inject_otel_trace,
            _redact_pii_processor,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.PrintLoggerFactory(file=stream or sys.stdout),
        cache_logger_on_first_use=False,
    )


def get_logger(component: str = "relocation_agent") -> Any:
    """Return a structured JSON logger bound with component metadata."""
    return structlog.get_logger().bind(component=component)
