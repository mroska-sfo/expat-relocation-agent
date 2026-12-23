"""ADK BasePlugin capturing structured tool intent vs. outcome logs and OTel spans."""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any

from google.adk.plugins import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from opentelemetry.trace import Span, Status, StatusCode

from app.observability.logging import get_logger
from app.observability.tracing import get_tracer
from app.security.pii_redactor import get_pii_redactor
from app.tools.error_helpers import build_guided_error


class ObservabilityPlugin(BasePlugin):
    """Logs intended tool calls before execution and actual outcomes/errors after."""

    def __init__(self) -> None:
        super().__init__(name="relocation_observability_plugin")
        self._logger = get_logger("observability_plugin")
        self._tracer = get_tracer("expat-relocation-agent.tools")
        self._redactor = get_pii_redactor()
        self._inflight: dict[tuple[str, str], list[tuple[float, Span]]] = defaultdict(list)

    @staticmethod
    def _call_key(tool: BaseTool, tool_context: ToolContext) -> tuple[str, str]:
        inv_id = str(getattr(tool_context, "invocation_id", "unknown"))
        return (inv_id, tool.name)

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Record explicit agent INTENT before executing the tool and start an OTel span."""
        key = self._call_key(tool, tool_context)
        agent_name = str(getattr(tool_context, "agent_name", "unknown"))
        redacted_args = self._redactor.redact_value(tool_args)

        span = self._tracer.start_span(f"relocation.tool.{tool.name}")
        span.set_attribute("relocation.agent.name", agent_name)
        span.set_attribute("relocation.tool.name", tool.name)
        span.set_attribute("relocation.tool.phase", "intent")

        self._inflight[key].append((time.perf_counter(), span))
        self._logger.info(
            "tool_intent",
            agent_name=agent_name,
            tool_name=tool.name,
            invocation_id=key[0],
            intended_args=redacted_args,
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Record actual tool OUTCOME, latency, and close the correlated OTel span."""
        del tool_args
        key = self._call_key(tool, tool_context)
        agent_name = str(getattr(tool_context, "agent_name", "unknown"))
        duration_ms = 0.0

        stack = self._inflight.get(key)
        span: Span | None = None
        if stack:
            start_ts, span = stack.pop()
            duration_ms = round((time.perf_counter() - start_ts) * 1000.0, 2)

        outcome_status = (
            str(result.get("status", "ok")) if isinstance(result, dict) else "ok"
        )
        error_code = (
            str(result.get("error_code", "")) if isinstance(result, dict) else ""
        )

        if span is not None:
            span.set_attribute("relocation.tool.outcome_status", outcome_status)
            span.set_attribute("relocation.tool.duration_ms", duration_ms)
            if outcome_status == "error":
                span.set_attribute("relocation.tool.error_code", error_code)
            span.end()

        self._logger.info(
            "tool_outcome",
            agent_name=agent_name,
            tool_name=tool.name,
            invocation_id=key[0],
            outcome_status=outcome_status,
            error_code=error_code,
            duration_ms=duration_ms,
            result_keys=sorted(result.keys()) if isinstance(result, dict) else [],
        )
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        """Capture unexpected tool exceptions cleanly and return guided recovery info."""
        del tool_args
        key = self._call_key(tool, tool_context)
        agent_name = str(getattr(tool_context, "agent_name", "unknown"))
        duration_ms = 0.0

        stack = self._inflight.get(key)
        if stack:
            start_ts, span = stack.pop()
            duration_ms = round((time.perf_counter() - start_ts) * 1000.0, 2)
            span.set_status(Status(StatusCode.ERROR, str(error)))
            span.record_exception(error)
            span.end()

        redacted_err = self._redactor.redact_text(str(error))
        self._logger.error(
            "tool_error",
            agent_name=agent_name,
            tool_name=tool.name,
            invocation_id=key[0],
            error_type=type(error).__name__,
            error_message=redacted_err,
            duration_ms=duration_ms,
        )
        return build_guided_error(
            error_code="UNEXPECTED_TOOL_FAILURE",
            message=f"Tool '{tool.name}' encountered {type(error).__name__}.",
            recovery_instruction=(
                "Apologize briefly, verify tool arguments, and retry or offer alternative "
                "guidance without exposing internal tracebacks."
            ),
        )
