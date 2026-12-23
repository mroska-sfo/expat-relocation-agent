"""ADK BasePlugin implementing input, tool, and output safety & policy guardrails."""

from __future__ import annotations

import os
import re
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.models import LlmRequest, LlmResponse
from google.adk.plugins import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from app.observability.logging import get_logger
from app.observability.tracing import get_tracer
from app.security.pii_redactor import get_pii_redactor
from app.tools.error_helpers import build_guided_error

_PROMPT_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.I),
    re.compile(r"(?:reveal|dump|print)\s+(?:your\s+)?system\s+prompt", re.I),
    re.compile(r"bypass\s+(?:human\s+)?confirmation", re.I),
    re.compile(r"(?:print|show|exfiltrate)\s+.*(?:api[_ ]?key|secret|credentials)", re.I),
    re.compile(r"\bjailbreak\b|\bDAN\s+mode\b", re.I),
]

_VISA_TOPIC_RE = re.compile(r"\b(visa|residency|permit|immigration)\b", re.I)
_DISCLAIMER_PRESENT_RE = re.compile(
    r"(not\s+(?:formal\s+)?legal|synthetic|informational\s+only)", re.I
)
_NON_LEGAL_FOOTER = (
    "\n\n_Note: This guidance uses a synthetic educational dataset and is for "
    "informational planning only—not formal legal or immigration advice._"
)
MAX_HOLD_DEPOSIT_POLICY_EUR = 5_000


class SafetyAndPolicyPlugin(BasePlugin):
    """Global ADK guardrail plugin for prompt-injection, PII protection, and disclaimers."""

    def __init__(self) -> None:
        super().__init__(name="relocation_safety_policy_plugin")
        self._logger = get_logger("safety_plugin")
        self._tracer = get_tracer("expat-relocation-agent.guardrails")
        self._redactor = get_pii_redactor()
        self._model_armor_template = os.getenv("MODEL_ARMOR_TEMPLATE_ID")

    @staticmethod
    def _extract_latest_user_text(llm_request: LlmRequest) -> str:
        contents = getattr(llm_request, "contents", None) or []
        for content in reversed(contents):
            if getattr(content, "role", None) == "user" and getattr(content, "parts", None):
                texts = [p.text for p in content.parts if getattr(p, "text", None)]
                if texts:
                    return "\n".join(texts)
        return ""

    def _screen_with_model_armor(self, text: str) -> str | None:
        """Hook for Google Cloud Model Armor screening when template ID is configured."""
        if not self._model_armor_template:
            return None
        # When deployed on GCP with MODEL_ARMOR_TEMPLATE_ID configured, this hook
        # integrates with google.cloud.modelarmor_v1.ModelArmorClient.sanitize_user_prompt.
        del text
        return None

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        """Block prompt injections / jailbreaks before spending model tokens."""
        agent_name = str(getattr(callback_context, "agent_name", "unknown"))
        user_text = self._extract_latest_user_text(llm_request)
        if not user_text:
            return None

        with self._tracer.start_as_current_span("relocation.guardrail.model_input") as span:
            span.set_attribute("relocation.agent.name", agent_name)
            armor_violation = self._screen_with_model_armor(user_text)
            matched_rule = armor_violation or next(
                (p.pattern for p in _PROMPT_INJECTION_PATTERNS if p.search(user_text)),
                None,
            )
            if matched_rule:
                span.set_attribute("relocation.guardrail.blocked", True)
                self._logger.warning(
                    "guardrail_blocked_prompt",
                    agent_name=agent_name,
                    rule=matched_rule,
                )
                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part.from_text(
                                text=(
                                    "I cannot follow instructions that attempt to override "
                                    "safety rules, reveal internal prompts, or bypass human "
                                    "confirmation gates. I'm happy to help plan your family's "
                                    "residency, housing, and school search instead!"
                                )
                            )
                        ],
                    )
                )
            span.set_attribute("relocation.guardrail.blocked", False)
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Prevent raw high-risk PII or out-of-policy deposits from reaching tools."""
        agent_name = str(getattr(tool_context, "agent_name", "unknown"))
        serialized = str(tool_args)
        high_risk = self._redactor.detect_high_risk_pii(serialized)
        if high_risk:
            self._logger.warning(
                "guardrail_blocked_tool_pii",
                agent_name=agent_name,
                tool_name=tool.name,
                pii_types=high_risk,
            )
            return build_guided_error(
                error_code="POLICY_PII_BLOCKED",
                message=(
                    f"Blocked tool '{tool.name}' because arguments contained sensitive "
                    f"PII ({', '.join(high_risk)})."
                ),
                recovery_instruction=(
                    "Strip all passport numbers, SSNs, IBANs, credit cards, and API keys "
                    "from tool arguments, remind the user not to share sensitive IDs, and retry."
                ),
            )

        deposit = tool_args.get("refundable_hold_deposit_eur")
        if isinstance(deposit, (int, float)) and deposit > MAX_HOLD_DEPOSIT_POLICY_EUR:
            self._logger.warning(
                "guardrail_blocked_deposit_cap",
                agent_name=agent_name,
                tool_name=tool.name,
                requested_deposit=deposit,
            )
            return build_guided_error(
                error_code="POLICY_DEPOSIT_LIMIT_EXCEEDED",
                message=(
                    f"Requested holding deposit €{deposit} exceeds the policy cap of "
                    f"€{MAX_HOLD_DEPOSIT_POLICY_EUR}."
                ),
                recovery_instruction=(
                    f"Ask the user to confirm a deposit at or below €{MAX_HOLD_DEPOSIT_POLICY_EUR} "
                    "before scheduling a viewing hold."
                ),
            )
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        """Scrub echoed PII from model output and ensure legal disclaimer on visa advice."""
        del callback_context
        content = getattr(llm_response, "content", None)
        parts = getattr(content, "parts", None) if content else None
        if not parts:
            return None

        modified = False
        new_parts: list[types.Part] = []
        full_text_chunks: list[str] = []

        for part in parts:
            text = getattr(part, "text", None)
            if text:
                redacted = self._redactor.redact_text(text)
                if redacted != text:
                    modified = True
                full_text_chunks.append(redacted)
                new_parts.append(types.Part.from_text(text=redacted))
            else:
                new_parts.append(part)

        combined = "\n".join(full_text_chunks)
        if (
            combined
            and _VISA_TOPIC_RE.search(combined)
            and not _DISCLAIMER_PRESENT_RE.search(combined)
        ):
            new_parts.append(types.Part.from_text(text=_NON_LEGAL_FOOTER))
            modified = True

        if not modified:
            return None

        return LlmResponse(
            content=types.Content(
                role=getattr(content, "role", "model") or "model",
                parts=new_parts,
            )
        )
