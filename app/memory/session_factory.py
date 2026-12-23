"""Factory for persistent ADK SessionService and MemoryService backends."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from google.adk.sessions import DatabaseSessionService

from app.config import AgentRuntimeConfig, load_runtime_config
from app.memory.knowledge_store import PersistentRelocationMemoryStore


def _ensure_sqlite_parent_dir(db_url: str) -> None:
    """Create parent directory if db_url targets a local SQLite file."""
    prefix = "sqlite+aiosqlite:///"
    if db_url.startswith(prefix):
        raw_path = db_url[len(prefix) :]
        if raw_path and raw_path != ":memory:":
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


def build_session_service(config: AgentRuntimeConfig | None = None) -> Any:
    """Return a persistent ADK SessionService (Vertex AI Agent Engine or SQL DB)."""
    cfg = config or load_runtime_config()
    agent_engine_id = os.getenv("VERTEX_AI_AGENT_ENGINE_ID")

    if agent_engine_id and cfg.gcp_project_id:
        from google.adk.sessions import VertexAiSessionService

        return VertexAiSessionService(
            project=cfg.gcp_project_id,
            location=cfg.gcp_location,
            agent_engine_id=agent_engine_id,
        )

    _ensure_sqlite_parent_dir(cfg.session_db_url)
    return DatabaseSessionService(db_url=cfg.session_db_url)


def build_memory_service(config: AgentRuntimeConfig | None = None) -> Any:
    """Return a persistent Memory backend (Vertex AI Memory Bank or SQLite vector store)."""
    cfg = config or load_runtime_config()
    agent_engine_id = os.getenv("VERTEX_AI_AGENT_ENGINE_ID")

    if agent_engine_id and cfg.gcp_project_id:
        from google.adk.memory import VertexAiMemoryBankService

        return VertexAiMemoryBankService(
            project=cfg.gcp_project_id,
            location=cfg.gcp_location,
            agent_engine_id=agent_engine_id,
        )

    return PersistentRelocationMemoryStore(db_path=cfg.memory_db_path)
