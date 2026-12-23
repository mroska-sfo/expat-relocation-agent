"""Shared synthetic catalog loader and guided error-response builders."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.schemas import ToolErrorOutput

CATALOG_PATH = Path(__file__).resolve().parent.parent / "data" / "relocation_catalog.json"
SUPPORTED_COUNTRIES = ["portugal", "netherlands", "spain", "japan"]


@lru_cache(maxsize=1)
def load_catalog() -> dict[str, Any]:
    """Load the synthetic relocation catalog JSON from disk once per process."""
    with CATALOG_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def build_guided_error(
    error_code: str,
    message: str,
    recovery_instruction: str,
    valid_options: list[str] | None = None,
) -> dict[str, Any]:
    """Return a validated structured error payload with recovery guidance for the LLM."""
    payload = ToolErrorOutput(
        error_code=error_code,
        message=message,
        recovery_instruction=recovery_instruction,
        valid_options=valid_options or [],
    )
    return payload.model_dump(mode="json")


def handle_validation_error(exc: ValidationError, tool_name: str) -> dict[str, Any]:
    """Convert Pydantic ValidationError into an LLM-friendly recovery dictionary."""
    issues = "; ".join(
        f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
        for err in exc.errors()
    )
    return build_guided_error(
        error_code="INVALID_TOOL_ARGUMENTS",
        message=f"Validation failed for {tool_name}: {issues}",
        recovery_instruction=(
            "Review the invalid fields above, fix argument types/ranges or ask the family "
            "for clarification, and retry the tool call."
        ),
        valid_options=SUPPORTED_COUNTRIES,
    )
