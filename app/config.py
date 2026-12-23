"""Centralized runtime configuration, Secret Manager wiring, and model routing."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

from app.security.secrets import SecretManagerConfig

TaskTier = Literal["fast", "reasoning"]


@dataclass(frozen=True)
class AgentRuntimeConfig:
    """Configuration for model routing, orchestration bounds, and cloud telemetry."""

    app_name: str = "app"
    fast_model: str = "gemini-3.5-flash-lite"
    reasoning_model: str = "gemini-3.8-flash"
    gcp_project_id: str | None = None
    gcp_location: str = "us-central1"
    max_plan_refinement_iterations: int = 2
    compaction_interval_turns: int = 4
    compaction_overlap_turns: int = 1
    session_db_url: str = "sqlite+aiosqlite:///./data/sessions.db"
    memory_db_path: str = "./data/family_memory.db"
    model_armor_template_id: str | None = None

    def select_model(self, tier: TaskTier) -> str:
        """Route a task tier to the optimal Gemini model."""
        if tier == "reasoning":
            return self.reasoning_model
        return self.fast_model


def load_runtime_config(
    secret_manager: SecretManagerConfig | None = None,
) -> AgentRuntimeConfig:
    """Load runtime configuration using Secret Manager (when enabled) with env fallback."""
    sm = secret_manager or SecretManagerConfig()
    session_db_url = (
        sm.get_secret(
            "expat-relocation-session-db-url",
            env_var="SESSION_DB_URL",
            default="sqlite+aiosqlite:///./data/sessions.db",
        )
        or "sqlite+aiosqlite:///./data/sessions.db"
    )
    model_armor_template = sm.get_secret(
        "expat-relocation-model-armor-template",
        env_var="MODEL_ARMOR_TEMPLATE_ID",
        default=None,
    )
    return AgentRuntimeConfig(
        fast_model=os.getenv("FAST_MODEL", "gemini-3.5-flash-lite"),
        reasoning_model=os.getenv("REASONING_MODEL", "gemini-3.8-flash"),
        gcp_project_id=os.getenv("GOOGLE_CLOUD_PROJECT"),
        gcp_location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"),
        session_db_url=session_db_url,
        memory_db_path=os.getenv("MEMORY_DB_PATH", "./data/family_memory.db"),
        model_armor_template_id=model_armor_template,
    )
