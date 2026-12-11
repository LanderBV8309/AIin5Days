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

"""Strategic model routing for cost-efficient and high-quality ADK orchestration.

Routes each agent and background task to the right Gemini tier:
- FAST_ROUTING (Flash): coordinator chat, preference routing, shopping consolidation.
- DEEP_PLANNING (Pro): multi-constraint weekly menu design and nutrition balancing.
- COMPACTION_SUMMARY (Flash Lite): low-cost conversation history compaction.

Every tier can be overridden through environment variables without code changes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import StrEnum

from google.adk.models import Gemini
from google.genai import types


class ModelTier(StrEnum):
    """Logical model capability tiers for strategic routing."""

    FAST_ROUTING = "fast_routing"
    DEEP_PLANNING = "deep_planning"
    COMPACTION_SUMMARY = "compaction_summary"


@dataclass(frozen=True)
class ModelRouteSpec:
    """Metadata describing a routed model tier and why it is selected."""

    tier: ModelTier
    env_var: str
    default_model: str
    rationale: str


# Keep scaffold default model (gemini-3.8-flash) for fast routing, pair with
# Pro for complex weekly multi-constraint planning and Flash Lite for compaction.
MODEL_ROUTES: dict[ModelTier, ModelRouteSpec] = {
    ModelTier.FAST_ROUTING: ModelRouteSpec(
        tier=ModelTier.FAST_ROUTING,
        env_var="MEAL_PLANNER_FAST_MODEL",
        default_model="gemini-3.8-flash",
        rationale="Low-latency routing, memory lookup, and structured shopping list output.",
    ),
    ModelTier.DEEP_PLANNING: ModelRouteSpec(
        tier=ModelTier.DEEP_PLANNING,
        env_var="MEAL_PLANNER_PLANNING_MODEL",
        default_model="gemini-2.5-pro",
        rationale="Higher reasoning accuracy for 12-meal multi-constraint weekly planning.",
    ),
    ModelTier.COMPACTION_SUMMARY: ModelRouteSpec(
        tier=ModelTier.COMPACTION_SUMMARY,
        env_var="MEAL_PLANNER_COMPACTION_MODEL",
        default_model="gemini-3.5-flash-lite",
        rationale="Ultra-low-cost summarization for ADK EventsCompactionConfig.",
    ),
}


def resolve_model_name(tier: ModelTier) -> str:
    """Resolve the active model identifier for a given routing tier."""
    spec = MODEL_ROUTES[tier]
    override = os.environ.get(spec.env_var, "").strip()
    if override:
        return override
    # Allow a single global fallback override when testing with a specific model alias.
    global_override = os.environ.get("MEAL_PLANNER_DEFAULT_MODEL", "").strip()
    if global_override and tier == ModelTier.FAST_ROUTING:
        return global_override
    return spec.default_model


def build_routed_model(
    tier: ModelTier,
    *,
    retry_attempts: int = 3,
) -> Gemini:
    """Build an ADK Gemini model instance configured for the requested tier."""
    model_name = resolve_model_name(tier)
    return Gemini(
        model=model_name,
        retry_options=types.HttpRetryOptions(attempts=retry_attempts),
    )


def default_generate_config(
    *,
    temperature: float = 0.2,
    timeout_ms: int = 60_000,
) -> types.GenerateContentConfig:
    """Create bounded GenerateContentConfig to prevent hung LLM requests."""
    return types.GenerateContentConfig(
        temperature=temperature,
        http_options=types.HttpOptions(timeout=timeout_ms),
    )
