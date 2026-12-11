# Copyright 2026 LanderBV8309
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Secure secret management backed by Google Cloud Secret Manager.

Adapted from the ADK ``long-horizon-harness`` SecretStore protocol pattern:
- Never hardcodes API keys or credentials anywhere in source code.
- Fetches secrets on demand from Google Cloud Secret Manager when running on
  GCP (with in-memory TTL caching), and falls back cleanly to local environment
  variables during offline/local development.
"""

from __future__ import annotations

import os
import time
from typing import Protocol, runtime_checkable


@runtime_checkable
class SecretStore(Protocol):
    """Protocol implemented by cloud and local secret backends."""

    def get_secret(self, secret_name: str, *, version: str = "latest") -> str | None:
        """Return a secret value by logical name, or None when unset."""


class EnvSecretStore:
    """Local development secret store backed by environment variables (.env)."""

    def get_secret(self, secret_name: str, *, version: str = "latest") -> str | None:
        del version
        value = os.environ.get(secret_name, "").strip()
        return value or None


class SecretManagerStore:
    """Google Cloud Secret Manager backend with TTL caching and env fallback."""

    def __init__(
        self,
        project_id: str,
        *,
        ttl_seconds: int = 300,
        client: object | None = None,
    ) -> None:
        self._project_id = project_id
        self._ttl_seconds = ttl_seconds
        self._client = client
        self._cache: dict[tuple[str, str], tuple[str, float]] = {}

    def _get_client(self):
        if self._client is None:
            from google.cloud import secretmanager

            self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def get_secret(self, secret_name: str, *, version: str = "latest") -> str | None:
        cache_key = (secret_name, version)
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and cached[1] > now:
            return cached[0]

        resource_name = (
            f"projects/{self._project_id}/secrets/{secret_name}/versions/{version}"
        )
        try:
            client = self._get_client()
            response = client.access_secret_version(request={"name": resource_name})
            payload = response.payload.data.decode("utf-8").strip()
            if payload:
                self._cache[cache_key] = (payload, now + self._ttl_seconds)
                return payload
        except Exception:
            # Clean fallback to env var so local testing works without ADC.
            return EnvSecretStore().get_secret(secret_name, version=version)
        return None


_ACTIVE_STORE: SecretStore | None = None


def set_secret_store(store: SecretStore | None) -> None:
    """Override the active SecretStore (useful for unit tests)."""
    global _ACTIVE_STORE
    _ACTIVE_STORE = store


def get_secret_store() -> SecretStore:
    """Return SecretManagerStore when GCP Secret Manager is configured, else EnvSecretStore."""
    if _ACTIVE_STORE is not None:
        return _ACTIVE_STORE

    backend = os.environ.get("SECRET_BACKEND", "auto").strip().lower()
    project_id = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
    is_real_project = bool(project_id) and project_id != "your-gcp-project-id"

    if backend == "secret_manager" or (backend == "auto" and is_real_project):
        return SecretManagerStore(project_id=project_id)
    return EnvSecretStore()


def resolve_runtime_secret(
    secret_name: str,
    *,
    env_fallback: str | None = None,
) -> str | None:
    """Fetch a runtime secret via SecretStore without ever logging its value."""
    value = get_secret_store().get_secret(secret_name)
    if value:
        return value
    if env_fallback:
        return EnvSecretStore().get_secret(env_fallback)
    return None
