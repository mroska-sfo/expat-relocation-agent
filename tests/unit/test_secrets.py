"""Unit tests for Milestone 5: Secret Manager injection and zero hardcoded keys."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from app.config import load_runtime_config
from app.security import SecretManagerConfig


def test_secret_manager_fetches_and_caches_secret():
    calls: list[str] = []

    class FakeSecretClient:
        def access_secret_version(self, request: dict[str, str]):
            calls.append(request["name"])
            return SimpleNamespace(
                payload=SimpleNamespace(data=b"postgresql+asyncpg://user:pw@host/db")
            )

    sm = SecretManagerConfig(
        gcp_project_id="synthetic-demo-project",
        use_secret_manager=True,
        client=FakeSecretClient(),
    )
    first = sm.get_secret("expat-relocation-session-db-url", env_var="SESSION_DB_URL")
    second = sm.get_secret("expat-relocation-session-db-url", env_var="SESSION_DB_URL")

    assert first == "postgresql+asyncpg://user:pw@host/db"
    assert second == first
    assert len(calls) == 1  # Cached after first lookup

    cfg = load_runtime_config(secret_manager=sm)
    assert cfg.session_db_url == "postgresql+asyncpg://user:pw@host/db"


def test_secret_manager_falls_back_to_env_when_disabled(monkeypatch):
    monkeypatch.setenv("SESSION_DB_URL", "sqlite+aiosqlite:///./data/custom.db")
    sm = SecretManagerConfig(use_secret_manager=False)
    assert (
        sm.get_secret("expat-relocation-session-db-url", env_var="SESSION_DB_URL")
        == "sqlite+aiosqlite:///./data/custom.db"
    )


def test_no_hardcoded_google_api_keys_in_app_source():
    key_pattern = re.compile(r"AIza[0-9A-Za-z_-]{35}")
    app_dir = Path("app")
    for py_file in app_dir.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        assert not key_pattern.search(content), f"Hardcoded API key found in {py_file}"
