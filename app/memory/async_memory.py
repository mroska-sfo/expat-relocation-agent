"""Non-blocking background memory extraction and consolidation."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable

from google.adk.agents.callback_context import CallbackContext
from google.genai import types

from app.memory.knowledge_store import PersistentRelocationMemoryStore, get_memory_store

PiiScrubber = Callable[[str], str]

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PASSPORT_RE = re.compile(r"\b(?:passport\s*(?:#|no\.?|number)?\s*[:=]?\s*)([A-Z0-9]{6,12})\b", re.I)
_COUNTRY_RE = re.compile(r"\b(portugal|netherlands|spain|japan)\b", re.I)
_BUDGET_RE = re.compile(r"(?:€|eur\s*)(\d{3,5})\s*(?:/\s*mo|per\s*month|monthly|rent)?", re.I)
_CURRICULUM_RE = re.compile(r"\b(IB|British|American|Bilingual)\b", re.I)
_AGES_RE = re.compile(
    r"(?:kids?|children|aged?|ages?)\s*(?:are|of)?\s*(\d{1,2}(?:\s*(?:,|and)\s*\d{1,2})*)",
    re.I,
)


def _baseline_pii_scrub(text: str) -> str:
    """Baseline PII redactor (replaced by full Cloud DLP + regex redactor in Milestone 4)."""
    scrubbed = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    scrubbed = _PASSPORT_RE.sub("passport [REDACTED_PASSPORT]", scrubbed)
    return scrubbed


def extract_family_preferences(text: str) -> list[tuple[str, str]]:
    """Extract structured relocation preferences from a sanitized conversation turn."""
    facts: list[tuple[str, str]] = []

    country_match = _COUNTRY_RE.search(text)
    if country_match:
        facts.append(("destination_country", f"Interested in relocating to {country_match.group(1).title()}"))

    budget_match = _BUDGET_RE.search(text)
    if budget_match:
        facts.append(("housing_budget", f"Target monthly housing budget around €{budget_match.group(1)}"))

    curriculum_match = _CURRICULUM_RE.search(text)
    if curriculum_match:
        facts.append(("school_curriculum", f"Prefers {curriculum_match.group(1)} school curriculum"))

    ages_match = _AGES_RE.search(text)
    if ages_match:
        facts.append(("child_ages", f"Children ages mentioned: {ages_match.group(1)}"))

    if re.search(r"\b(dog|cat|pet|pets)\b", text, re.I):
        facts.append(("pets", "Family is relocating with pets and needs pet-friendly housing"))

    return facts


class AsyncMemoryConsolidator:
    """Dispatches memory consolidation into non-blocking background asyncio tasks."""

    def __init__(
        self,
        store: PersistentRelocationMemoryStore | None = None,
        pii_scrubber: PiiScrubber | None = None,
    ) -> None:
        self._store = store
        self._pii_scrubber: PiiScrubber = pii_scrubber or _baseline_pii_scrub
        self._pending_tasks: set[asyncio.Task[list[dict[str, str]]]] = set()

    def set_pii_scrubber(self, scrubber: PiiScrubber) -> None:
        """Register an upgraded PII redactor (e.g., Cloud DLP + regex) for all memory writes."""
        self._pii_scrubber = scrubber

    @property
    def pending_count(self) -> int:
        return len(self._pending_tasks)

    def schedule_consolidation(
        self,
        *,
        user_id: str,
        session_id: str,
        raw_text: str,
    ) -> asyncio.Task[list[dict[str, str]]] | None:
        """Fire-and-forget async memory consolidation so UI turns are never blocked."""
        if not raw_text.strip():
            return None

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None

        task = loop.create_task(
            self._consolidate_in_background(
                user_id=user_id,
                session_id=session_id,
                raw_text=raw_text,
            )
        )
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        return task

    async def _consolidate_in_background(
        self,
        *,
        user_id: str,
        session_id: str,
        raw_text: str,
    ) -> list[dict[str, str]]:
        """Scrub PII, extract preferences, and persist to SQLite off the event loop."""
        del session_id
        sanitized = self._pii_scrubber(raw_text)
        facts = extract_family_preferences(sanitized)
        if not facts:
            return []

        store = self._store or get_memory_store()
        saved: list[dict[str, str]] = []
        for category, summary in facts:
            redacted_summary = self._pii_scrubber(summary)
            await asyncio.to_thread(
                store.upsert_family_memory,
                user_id,
                category,
                redacted_summary,
            )
            saved.append({"category": category, "summary": redacted_summary})
        return saved

    async def flush(self) -> None:
        """Wait for all in-flight background memory tasks to complete (shutdown/tests)."""
        if self._pending_tasks:
            await asyncio.gather(*list(self._pending_tasks), return_exceptions=True)


memory_consolidator = AsyncMemoryConsolidator()


def _extract_turn_text(callback_context: CallbackContext) -> str:
    """Safely extract user prompt text from ADK CallbackContext."""
    parts_text: list[str] = []
    user_content = getattr(callback_context, "user_content", None)
    if user_content and getattr(user_content, "parts", None):
        for part in user_content.parts:
            text = getattr(part, "text", None)
            if text:
                parts_text.append(text)
    return "\n".join(parts_text)


async def after_agent_memory_callback(
    callback_context: CallbackContext,
) -> types.Content | None:
    """ADK after_agent_callback scheduling non-blocking family memory consolidation."""
    raw_text = _extract_turn_text(callback_context)
    if not raw_text:
        return None

    inv_ctx = getattr(callback_context, "_invocation_context", None)
    session = getattr(inv_ctx, "session", None)
    user_id = getattr(session, "user_id", None) or "default_family"
    session_id = getattr(session, "id", None) or getattr(
        callback_context, "invocation_id", "unknown_session"
    )

    memory_consolidator.schedule_consolidation(
        user_id=str(user_id),
        session_id=str(session_id),
        raw_text=raw_text,
    )
    return None
