"""Unit tests for Milestone 3: compaction, persistent sessions, vector store, async memory."""

from __future__ import annotations

import pytest
from google.adk.sessions import DatabaseSessionService

from app.agent import app as adk_app
from app.config import AgentRuntimeConfig
from app.memory import (
    AsyncMemoryConsolidator,
    PersistentRelocationMemoryStore,
    build_session_service,
    retrieve_family_memory_and_guides,
)


def test_app_has_events_compaction_configured():
    cfg = adk_app.events_compaction_config
    assert cfg is not None
    assert cfg.compaction_interval == 4
    assert cfg.overlap_size == 1
    assert cfg.summarizer is not None


@pytest.mark.asyncio
async def test_persistent_database_session_survives_service_restart(tmp_path):
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'sessions.db'}"
    cfg = AgentRuntimeConfig(session_db_url=db_url)

    svc_1 = build_session_service(cfg)
    assert isinstance(svc_1, DatabaseSessionService)
    created = await svc_1.create_session(
        app_name="app",
        user_id="family_42",
        session_id="sess_001",
        state={"destination_country": "portugal", "child_ages": [6, 10]},
    )
    assert created.id == "sess_001"
    if hasattr(svc_1, "close"):
        await svc_1.close()

    # Re-open a brand new DatabaseSessionService pointing at the same SQLite DB
    svc_2 = build_session_service(cfg)
    restored = await svc_2.get_session(
        app_name="app",
        user_id="family_42",
        session_id="sess_001",
    )
    assert restored is not None
    assert restored.state["destination_country"] == "portugal"
    assert restored.state["child_ages"] == [6, 10]
    if hasattr(svc_2, "close"):
        await svc_2.close()


def test_persistent_vector_knowledge_store_and_guided_tool_error(tmp_path):
    db_path = tmp_path / "memory.db"
    store_1 = PersistentRelocationMemoryStore(db_path=db_path)
    store_1.upsert_family_memory(
        user_id="family_42",
        category="destination_country",
        summary="Interested in relocating to Portugal with IB schools",
    )

    # Re-open store from disk to verify durability
    store_2 = PersistentRelocationMemoryStore(db_path=db_path)
    guides = store_2.search_guides("Lisbon NIF tax number and healthcare", top_k=2)
    assert guides[0]["country"] == "portugal"

    memories = store_2.search_family_memories("family_42", "Portugal IB", top_k=2)
    assert len(memories) == 1
    assert "Portugal" in memories[0]["summary"]

    err = retrieve_family_memory_and_guides(query="   ")
    assert err["status"] == "error"
    assert err["error_code"] == "EMPTY_MEMORY_QUERY"


@pytest.mark.asyncio
async def test_async_memory_consolidation_is_non_blocking_and_scrubs_pii(tmp_path):
    store = PersistentRelocationMemoryStore(db_path=tmp_path / "async_mem.db")
    consolidator = AsyncMemoryConsolidator(store=store)

    task = consolidator.schedule_consolidation(
        user_id="family_async",
        session_id="sess_async",
        raw_text=(
            "We are moving to Spain with our dog and kids aged 6 and 10, budget €2600/mo, "
            "IB curriculum. Contact parent@example.com or passport AB1234567."
        ),
    )
    assert task is not None
    # Wait for background task completion
    await consolidator.flush()
    assert consolidator.pending_count == 0

    saved = store.list_family_memories("family_async")
    categories = {row["category"] for row in saved}
    assert {"destination_country", "housing_budget", "school_curriculum", "child_ages", "pets"} <= categories

    # Ensure raw email and passport were never stored
    joined = " ".join(row["summary"] for row in saved)
    assert "parent@example.com" not in joined
    assert "AB1234567" not in joined
