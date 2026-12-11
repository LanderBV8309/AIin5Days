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

"""Cross-session Memory Bank config and async non-blocking memory consolidation.

Adapted from the official ADK ``cross-session-memory`` recipe:
- Declares managed Vertex AI Memory Bank topics (intentionally focusing on
  ``USER_PREFERENCES`` and ``EXPLICIT_INSTRUCTIONS`` to minimize PII retention).
- Runs memory consolidation as an asynchronous background ``asyncio.Task`` inside
  ``after_agent_callback`` after scrubbing PII so user responses are never blocked.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from google.adk.agents.callback_context import CallbackContext

from app.pii import get_pii_scrubber

logger = logging.getLogger("aiin5days.memory")

# Track live background consolidation tasks so they aren't garbage-collected
# mid-flight and tests can await them deterministically.
_BACKGROUND_MEMORY_TASKS: set[asyncio.Task[Any]] = set()


def get_memory_bank_config() -> dict[str, Any]:
    """Build the Vertex AI Memory Bank topic customization config.

    Returns the typed ``ReasoningEngineContextSpecMemoryBankConfig`` when
    ``vertexai._genai.types`` is available, or a serializable dict specification
    for documentation/offline inspection.
    """
    try:
        from vertexai._genai.types import (
            ManagedTopicEnum,
            MemoryBankCustomizationConfig,
            MemoryBankCustomizationConfigMemoryTopic,
            MemoryBankCustomizationConfigMemoryTopicManagedMemoryTopic,
            ReasoningEngineContextSpecMemoryBankConfig,
        )

        return ReasoningEngineContextSpecMemoryBankConfig(
            customization_configs=[
                MemoryBankCustomizationConfig(
                    memory_topics=[
                        MemoryBankCustomizationConfigMemoryTopic(
                            managed_memory_topic=(
                                MemoryBankCustomizationConfigMemoryTopicManagedMemoryTopic(
                                    managed_topic_enum=ManagedTopicEnum.USER_PREFERENCES,
                                )
                            ),
                        ),
                        MemoryBankCustomizationConfigMemoryTopic(
                            managed_memory_topic=(
                                MemoryBankCustomizationConfigMemoryTopicManagedMemoryTopic(
                                    managed_topic_enum=ManagedTopicEnum.EXPLICIT_INSTRUCTIONS,
                                )
                            ),
                        ),
                    ],
                ),
            ],
        )
    except Exception:
        return {
            "managed_topics": ["USER_PREFERENCES", "EXPLICIT_INSTRUCTIONS"],
            "pii_policy": "USER_PERSONAL_INFO excluded; PII scrubbed before storage.",
        }


def _scrub_session_events_for_memory(callback_context: CallbackContext) -> int:
    """Scrub PII from recent session state strings before memory consolidation."""
    scrubber = get_pii_scrubber()
    redacted_keys = 0
    for key in list(callback_context.state.keys()):
        val = callback_context.state[key]
        if isinstance(val, str):
            res = scrubber.scrub_text(val)
            if res.redacted:
                callback_context.state[key] = res.text
                redacted_keys += 1
    return redacted_keys


async def _consolidate_session_memory_bg(callback_context: CallbackContext) -> None:
    """Background coroutine that persists the turn's memories without blocking chat."""
    try:
        redacted_count = _scrub_session_events_for_memory(callback_context)
        if hasattr(callback_context, "add_session_to_memory"):
            await callback_context.add_session_to_memory()
        logger.info(
            "async_memory_consolidation_completed",
            extra={
                "event": "async_memory_outcome",
                "status": "success",
                "agent_name": getattr(callback_context, "agent_name", "unknown"),
                "redacted_state_keys": redacted_count,
            },
        )
    except ValueError:
        # ADK raises ValueError when a test runner has no memory_service attached.
        logger.info(
            "async_memory_consolidation_skipped",
            extra={
                "event": "async_memory_outcome",
                "status": "skipped_no_memory_service",
                "agent_name": getattr(callback_context, "agent_name", "unknown"),
            },
        )
    except Exception as exc:
        logger.warning(
            "async_memory_consolidation_failed",
            extra={
                "event": "async_memory_outcome",
                "status": "error",
                "error_type": type(exc).__name__,
                "error_message": get_pii_scrubber().scrub_text(str(exc)).text,
            },
        )


async def schedule_async_memory_consolidation(
    callback_context: CallbackContext,
) -> None:
    """ADK ``after_agent_callback`` scheduling non-blocking memory consolidation.

    Spawns an ``asyncio.Task`` in the background so expensive Memory Bank or
    SQLite FTS indexing never adds latency to the user-facing response.
    """
    logger.info(
        "async_memory_consolidation_scheduled",
        extra={
            "event": "async_memory_intent",
            "agent_name": getattr(callback_context, "agent_name", "unknown"),
        },
    )
    task = asyncio.create_task(_consolidate_session_memory_bg(callback_context))
    _BACKGROUND_MEMORY_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_MEMORY_TASKS.discard)
    return None


async def flush_background_memory_tasks() -> None:
    """Await all pending background memory tasks (for graceful shutdown and tests)."""
    if not _BACKGROUND_MEMORY_TASKS:
        return
    await asyncio.gather(*list(_BACKGROUND_MEMORY_TASKS), return_exceptions=True)
