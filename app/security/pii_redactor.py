"""Active PII redaction via Google Cloud DLP with deterministic regex fallback."""

from __future__ import annotations

import os
import re
from typing import Any

_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "EMAIL",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "PASSPORT",
        re.compile(
            r"\b(?:passport\s*(?:#|no\.?|number)?\s*[:=]?\s*)([A-Z0-9]{6,12})\b",
            re.IGNORECASE,
        ),
        "passport [REDACTED_PASSPORT]",
    ),
    (
        "SSN_OR_TAX_ID",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        "[REDACTED_TAX_ID]",
    ),
    (
        "CREDIT_CARD",
        re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
        "[REDACTED_CARD]",
    ),
    (
        "IBAN",
        re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),
        "[REDACTED_IBAN]",
    ),
    (
        "PHONE",
        re.compile(r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}\b"),
        "[REDACTED_PHONE]",
    ),
    (
        "API_KEY",
        re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
        "[REDACTED_API_KEY]",
    ),
]

_HIGH_RISK_KINDS = {"PASSPORT", "SSN_OR_TAX_ID", "CREDIT_CARD", "IBAN", "API_KEY"}


class PiiRedactor:
    """Scrubs sensitive family PII before logging, tool execution, or memory storage."""

    def __init__(
        self,
        *,
        gcp_project_id: str | None = None,
        enable_cloud_dlp: bool | None = None,
    ) -> None:
        self.gcp_project_id = gcp_project_id or os.getenv("GOOGLE_CLOUD_PROJECT")
        if enable_cloud_dlp is None:
            enable_cloud_dlp = os.getenv("ENABLE_CLOUD_DLP", "false").lower() == "true"
        self.enable_cloud_dlp = bool(enable_cloud_dlp and self.gcp_project_id)
        self._dlp_client: Any = None

    def _deidentify_with_cloud_dlp(self, text: str) -> str:
        """Optionally invoke Google Cloud Sensitive Data Protection (Cloud DLP)."""
        if not self.enable_cloud_dlp or not self.gcp_project_id:
            return text
        try:
            if self._dlp_client is None:
                from google.cloud import dlp_v2

                self._dlp_client = dlp_v2.DlpServiceClient()

            parent = f"projects/{self.gcp_project_id}/locations/global"
            inspect_config = {
                "info_types": [
                    {"name": "EMAIL_ADDRESS"},
                    {"name": "PHONE_NUMBER"},
                    {"name": "PASSPORT"},
                    {"name": "US_SOCIAL_SECURITY_NUMBER"},
                    {"name": "CREDIT_CARD_NUMBER"},
                    {"name": "IBAN_CODE"},
                ]
            }
            deidentify_config = {
                "info_type_transformations": {
                    "transformations": [
                        {
                            "primitive_transformation": {
                                "replace_with_info_type_config": {}
                            }
                        }
                    ]
                }
            }
            response = self._dlp_client.deidentify_content(
                request={
                    "parent": parent,
                    "inspect_config": inspect_config,
                    "deidentify_config": deidentify_config,
                    "item": {"value": text},
                }
            )
            return str(response.item.value)
        except Exception:
            # Fail safe to deterministic local regex redaction so PII is never leaked
            return text

    def redact_text(self, text: str) -> str:
        """Redact PII from text using Cloud DLP (when enabled) plus local regex rules."""
        if not text:
            return text
        scrubbed = self._deidentify_with_cloud_dlp(text)
        for _kind, pattern, replacement in _PATTERNS:
            scrubbed = pattern.sub(replacement, scrubbed)
        return scrubbed

    def detect_high_risk_pii(self, text: str) -> list[str]:
        """Return list of high-risk PII types detected in text (passports, SSNs, cards)."""
        found: list[str] = []
        for kind, pattern, _replacement in _PATTERNS:
            if kind in _HIGH_RISK_KINDS and pattern.search(text):
                found.append(kind)
        return found

    def redact_value(self, value: Any) -> Any:
        """Recursively redact PII across nested dicts, lists, tuples, and strings."""
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, dict):
            return {k: self.redact_value(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.redact_value(v) for v in value]
        if isinstance(value, tuple):
            return tuple(self.redact_value(v) for v in value)
        return value


_DEFAULT_REDACTOR: PiiRedactor | None = None


def get_pii_redactor() -> PiiRedactor:
    """Return the shared process-wide PII redactor."""
    global _DEFAULT_REDACTOR
    if _DEFAULT_REDACTOR is None:
        _DEFAULT_REDACTOR = PiiRedactor()
    return _DEFAULT_REDACTOR
