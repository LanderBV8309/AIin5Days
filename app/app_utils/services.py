# Copyright 2026 Google LLC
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

"""Process-wide ADK session, memory, and artifact services shared by every surface.

Registered under ``shared://`` so ADK Web routes, A2A, and the reasoning_engine
adapter share one instance:
- Local development: persists sessions & cross-session memories to gitignored
  SQLite databases (``SqliteSessionService`` + ``SqliteMemoryService`` with FTS).
- Agent Runtime (cloud): uses ``VertexAiSessionService`` + ``VertexAiMemoryBankService``.
- Isolated tests (``USE_IN_MEMORY_SESSION=true``): uses in-memory services.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from google.adk.artifacts import GcsArtifactService, InMemoryArtifactService
from google.adk.cli.service_registry import get_service_registry
from google.adk.cli.utils.service_factory import create_session_service_from_options
from google.adk.memory import (
    InMemoryMemoryService,
    SqliteMemoryService,
    VertexAiMemoryBankService,
)
from google.adk.sessions.in_memory_session_service import InMemorySessionService
from google.adk.sessions.sqlite_session_service import SqliteSessionService

SESSION_SERVICE_URI = "shared://session"
MEMORY_SERVICE_URI = "shared://memory"
ARTIFACT_SERVICE_URI = "shared://artifact"

_AGENT_DIR = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
_DATA_DIR = Path(_AGENT_DIR) / ".data"


def _use_in_memory() -> bool:
    return os.environ.get("USE_IN_MEMORY_SESSION", "").strip().lower() in ("true", "1")


@functools.cache
def get_session_service():
    """Process-wide session service shared across every serving surface."""
    if _use_in_memory():
        return InMemorySessionService()
    if uri := os.environ.get("SESSION_SERVICE_URI"):
        return create_session_service_from_options(
            base_dir=_AGENT_DIR, session_service_uri=uri
        )
    if agent_engine_id := os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID"):
        from google.adk.sessions.vertex_ai_session_service import VertexAiSessionService

        return VertexAiSessionService(
            project=os.environ.get("GOOGLE_CLOUD_PROJECT"),
            location=os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION")
            or os.environ.get("GOOGLE_CLOUD_LOCATION"),
            agent_engine_id=agent_engine_id,
        )
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    return SqliteSessionService(db_path=str(_DATA_DIR / "adk_sessions.db"))


@functools.cache
def get_memory_service():
    """Process-wide cross-session memory service (Memory Bank on GCP, SQLite locally)."""
    if _use_in_memory():
        return InMemoryMemoryService()
    if agent_engine_id := os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID"):
        return VertexAiMemoryBankService(
            project=os.environ.get("GOOGLE_CLOUD_PROJECT"),
            location=os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION")
            or os.environ.get("GOOGLE_CLOUD_LOCATION"),
            agent_engine_id=agent_engine_id,
        )
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    return SqliteMemoryService(db_path=_DATA_DIR / "adk_memory.db", fts="auto")


@functools.cache
def get_artifact_service():
    """Process-wide artifact service: GCS when a bucket is set, else in-memory."""
    if bucket := os.environ.get("LOGS_BUCKET_NAME"):
        return GcsArtifactService(bucket_name=bucket)
    return InMemoryArtifactService()


_registry = get_service_registry()
_registry.register_session_service("shared", lambda uri, **kw: get_session_service())
_registry.register_memory_service("shared", lambda uri, **kw: get_memory_service())
_registry.register_artifact_service("shared", lambda uri, **kw: get_artifact_service())
