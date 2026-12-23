"""Secure secret injection via Google Cloud Secret Manager with local env fallback."""

from __future__ import annotations

import os
from typing import Any


class SecretManagerConfig:
    """Retrieves sensitive runtime configuration from GCP Secret Manager."""

    def __init__(
        self,
        *,
        gcp_project_id: str | None = None,
        use_secret_manager: bool | None = None,
        client: Any = None,
    ) -> None:
        self.gcp_project_id = gcp_project_id or os.getenv("GOOGLE_CLOUD_PROJECT")
        if use_secret_manager is None:
            use_secret_manager = os.getenv("USE_SECRET_MANAGER", "false").lower() == "true"
        self.use_secret_manager = bool(use_secret_manager and self.gcp_project_id)
        self._client = client
        self._cache: dict[str, str] = {}

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import secretmanager

            self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def get_secret(
        self,
        secret_id: str,
        *,
        env_var: str,
        default: str | None = None,
        version: str = "latest",
    ) -> str | None:
        """Resolve a secret from Secret Manager when enabled, else from environment."""
        cache_key = f"{secret_id}:{version}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        if self.use_secret_manager and self.gcp_project_id:
            try:
                client = self._get_client()
                name = (
                    f"projects/{self.gcp_project_id}/secrets/{secret_id}/versions/{version}"
                )
                response = client.access_secret_version(request={"name": name})
                value = response.payload.data.decode("utf-8").strip()
                if value:
                    self._cache[cache_key] = value
                    return value
            except Exception:
                # Fall back cleanly to environment variable if secret is not yet provisioned
                pass

        return os.getenv(env_var, default)


_DEFAULT_SECRET_MANAGER: SecretManagerConfig | None = None


def get_secret_manager() -> SecretManagerConfig:
    """Return the shared process-wide SecretManagerConfig loader."""
    global _DEFAULT_SECRET_MANAGER
    if _DEFAULT_SECRET_MANAGER is None:
        _DEFAULT_SECRET_MANAGER = SecretManagerConfig()
    return _DEFAULT_SECRET_MANAGER
