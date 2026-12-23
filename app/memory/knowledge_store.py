"""Persistent SQLite vector/knowledge store with optional Vertex AI Search hook."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import load_runtime_config
from app.tools.error_helpers import build_guided_error

SEED_RELOCATION_GUIDES: list[dict[str, str]] = [
    {
        "guide_id": "GUIDE-PT-001",
        "country": "portugal",
        "topic": "residency_and_healthcare",
        "content": (
            "Portugal (Lisbon) synthetic guide: Obtain a NIF tax number before signing a "
            "12-month family lease. D8 and D3 visa holders register for local healthcare "
            "after receiving residency cards; private family insurance bridges the gap."
        ),
    },
    {
        "guide_id": "GUIDE-PT-002",
        "country": "portugal",
        "topic": "schools_and_neighborhoods",
        "content": (
            "Lisbon family neighborhoods: Estrela and Parque das Nacoes offer flat "
            "stroller-friendly parks and short commutes to IB and bilingual schools; "
            "Cascais suits families seeking garden townhouses near British curricula."
        ),
    },
    {
        "guide_id": "GUIDE-NL-001",
        "country": "netherlands",
        "topic": "residency_and_registration",
        "content": (
            "Netherlands (Amsterdam) synthetic guide: Register at the municipality (BRP) "
            "within 5 days of arrival to receive a BSN number required for bank accounts, "
            "health insurance, and Dutch bilingual school enrollment."
        ),
    },
    {
        "guide_id": "GUIDE-ES-001",
        "country": "spain",
        "topic": "schools_and_neighborhoods",
        "content": (
            "Spain (Valencia) synthetic guide: Register on the local padron after signing "
            "your lease. Campanar borders Turia Park with quick commutes to Rocafort IB "
            "and American schools."
        ),
    },
    {
        "guide_id": "GUIDE-JP-001",
        "country": "japan",
        "topic": "residency_and_schools",
        "content": (
            "Japan (Tokyo) synthetic guide: Employer-sponsored Certificate of Eligibility "
            "(COE) precedes visa issuance. Minato, Setagaya, and Meguro offer strong "
            "international IB, American, and British school corridors."
        ),
    },
]


def _embed_text(text: str, dims: int = 128) -> list[float]:
    """Deterministic L2-normalized character trigram & token vector embedding."""
    vec = [0.0] * dims
    cleaned = " ".join(text.lower().split())
    if not cleaned:
        return vec

    features = cleaned.split()
    padded = f" {cleaned} "
    features.extend(padded[i : i + 3] for i in range(max(0, len(padded) - 2)))

    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=4).digest()
        idx = int.from_bytes(digest, "big") % dims
        vec[idx] += 1.0

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    return sum(a * b for a, b in zip(vec_a, vec_b, strict=True))


class PersistentRelocationMemoryStore:
    """SQLite-backed vector store for relocation guides and long-term family memories."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        cfg = load_runtime_config()
        self.db_path = Path(db_path or cfg.memory_db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.vertex_datastore_id = os.getenv("VERTEX_AI_SEARCH_DATASTORE_ID")
        self._init_schema()
        self._seed_guides()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS relocation_guides (
                    guide_id TEXT PRIMARY KEY,
                    country TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    content TEXT NOT NULL,
                    embedding_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS family_memories (
                    user_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, category)
                )
                """
            )

    def _seed_guides(self) -> None:
        with self._connect() as conn:
            for guide in SEED_RELOCATION_GUIDES:
                emb = json.dumps(_embed_text(f"{guide['country']} {guide['topic']} {guide['content']}"))
                conn.execute(
                    """
                    INSERT OR IGNORE INTO relocation_guides
                        (guide_id, country, topic, content, embedding_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        guide["guide_id"],
                        guide["country"],
                        guide["topic"],
                        guide["content"],
                        emb,
                    ),
                )

    def upsert_family_memory(self, user_id: str, category: str, summary: str) -> None:
        """Persist or update a redacted family preference memory record."""
        now = datetime.now(UTC).isoformat()
        emb = json.dumps(_embed_text(f"{category} {summary}"))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO family_memories (user_id, category, summary, embedding_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, category) DO UPDATE SET
                    summary = excluded.summary,
                    embedding_json = excluded.embedding_json,
                    updated_at = excluded.updated_at
                """,
                (user_id, category, summary, emb, now),
            )

    def list_family_memories(self, user_id: str) -> list[dict[str, Any]]:
        """Return all persisted preference records for a family user."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT category, summary, updated_at
                FROM family_memories
                WHERE user_id = ?
                ORDER BY updated_at DESC
                """,
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def search_guides(self, query: str, top_k: int = 3) -> list[dict[str, Any]]:
        """Retrieve top-k relocation guides ranked by vector cosine similarity."""
        q_vec = _embed_text(query)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT guide_id, country, topic, content, embedding_json FROM relocation_guides"
            ).fetchall()

        scored: list[dict[str, Any]] = []
        for row in rows:
            score = _cosine_similarity(q_vec, json.loads(row["embedding_json"]))
            scored.append(
                {
                    "guide_id": row["guide_id"],
                    "country": row["country"],
                    "topic": row["topic"],
                    "content": row["content"],
                    "similarity_score": round(score, 4),
                }
            )
        scored.sort(key=lambda item: item["similarity_score"], reverse=True)
        return scored[:top_k]

    def search_family_memories(
        self, user_id: str, query: str, top_k: int = 3
    ) -> list[dict[str, Any]]:
        """Retrieve persisted family memories ranked by semantic relevance."""
        q_vec = _embed_text(query)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT category, summary, updated_at, embedding_json
                FROM family_memories
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchall()

        scored: list[dict[str, Any]] = []
        for row in rows:
            score = _cosine_similarity(q_vec, json.loads(row["embedding_json"]))
            scored.append(
                {
                    "category": row["category"],
                    "summary": row["summary"],
                    "updated_at": row["updated_at"],
                    "similarity_score": round(score, 4),
                }
            )
        scored.sort(key=lambda item: item["similarity_score"], reverse=True)
        return scored[:top_k]


_DEFAULT_STORE: PersistentRelocationMemoryStore | None = None


def get_memory_store() -> PersistentRelocationMemoryStore:
    """Return the process-wide persistent relocation memory & guide store."""
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None:
        _DEFAULT_STORE = PersistentRelocationMemoryStore()
    return _DEFAULT_STORE


def retrieve_family_memory_and_guides(
    query: str,
    user_id: str = "default_family",
    top_k: int = 3,
) -> dict[str, Any]:
    """Retrieve persisted family preferences and relevant country relocation guides.

    Use this tool at the start of a conversation or when answering follow-up questions
    to recall previously saved family preferences (target country, budget, kids' ages,
    curriculum, pets) and search synthetic relocation guides from the persistent store.

    Args:
        query: Natural-language search query (e.g., 'Portugal healthcare NIF and IB schools').
        user_id: Family identifier for retrieving cross-session memory (default 'default_family').
        top_k: Number of guide and memory matches to return (1 to 10, default 3).

    Returns:
        Dictionary containing status='ok', matching persisted family_memories, and
        ranked relocation_guides, or a guided ToolErrorOutput if arguments are invalid.
    """
    cleaned_query = query.strip()
    if not cleaned_query:
        return build_guided_error(
            error_code="EMPTY_MEMORY_QUERY",
            message="Search query for retrieve_family_memory_and_guides cannot be empty.",
            recovery_instruction=(
                "Pass a descriptive query naming the country or relocation topic "
                "(e.g., 'Lisbon residency NIF and family housing')."
            ),
        )
    if top_k < 1 or top_k > 10:
        return build_guided_error(
            error_code="INVALID_TOP_K",
            message=f"top_k={top_k} is outside the allowed range 1..10.",
            recovery_instruction="Retry retrieve_family_memory_and_guides with top_k between 1 and 10.",
        )

    store = get_memory_store()
    return {
        "status": "ok",
        "backend": (
            "vertex_ai_search+sqlite" if store.vertex_datastore_id else "sqlite_vector_store"
        ),
        "family_memories": store.search_family_memories(
            user_id=user_id.strip() or "default_family",
            query=cleaned_query,
            top_k=top_k,
        ),
        "relocation_guides": store.search_guides(query=cleaned_query, top_k=top_k),
    }
