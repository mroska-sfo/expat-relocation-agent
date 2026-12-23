"""OpenTelemetry distributed tracing setup with Cloud Trace export support."""

from __future__ import annotations

import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

SERVICE_NAME = "expat-relocation-agent"
_TRACING_CONFIGURED = False


def configure_tracing(
    *,
    service_name: str = SERVICE_NAME,
    enable_cloud_trace: bool | None = None,
) -> TracerProvider:
    """Configure OpenTelemetry TracerProvider and optional GCP Cloud Trace exporter."""
    global _TRACING_CONFIGURED

    existing = trace.get_tracer_provider()
    if _TRACING_CONFIGURED and isinstance(existing, TracerProvider):
        return existing

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    project_id = os.getenv("GOOGLE_CLOUD_PROJECT")
    if enable_cloud_trace is None:
        enable_cloud_trace = os.getenv("ENABLE_CLOUD_TRACE", "false").lower() == "true"

    if enable_cloud_trace and project_id:
        try:
            from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

            exporter = CloudTraceSpanExporter(project_id=project_id)
            provider.add_span_processor(BatchSpanProcessor(exporter))
        except Exception:
            # Keep local tracing functional even if GCP credentials are unavailable
            pass

    trace.set_tracer_provider(provider)
    _TRACING_CONFIGURED = True
    return provider


def get_tracer(name: str = SERVICE_NAME) -> trace.Tracer:
    """Return an OpenTelemetry tracer for custom spans."""
    return trace.get_tracer(name)


def get_current_trace_context() -> dict[str, str]:
    """Extract active OpenTelemetry trace_id and span_id for structured log correlation."""
    span = trace.get_current_span()
    ctx = span.get_span_context() if span else None
    if ctx and ctx.is_valid:
        return {
            "trace_id": format(ctx.trace_id, "032x"),
            "span_id": format(ctx.span_id, "016x"),
        }
    return {"trace_id": "", "span_id": ""}
