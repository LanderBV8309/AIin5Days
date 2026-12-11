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

"""Unit tests for deterministic plan validation, multi-agent wiring, routing, and secrets."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from google.adk.tools.preload_memory_tool import PreloadMemoryTool

from app.agent import app as adk_app
from app.agent import root_agent
from app.catalog_mexico import MEAL_BY_ID
from app.guardrails import SafetyAndGuardrailPlugin
from app.memory_config import schedule_async_memory_consolidation
from app.model_router import ModelTier, resolve_model_name
from app.observability import StructuredObservabilityPlugin
from app.persistence import default_household_profile
from app.schemas import (
    DayMealPlan,
    DayOfWeek,
    IngredientItem,
    MealSlot,
    MetricUnit,
    PlannedMeal,
    ShoppingChannelMX,
    WeeklyMealPlan,
)
from app.secrets import (
    EnvSecretStore,
    SecretManagerStore,
    resolve_runtime_secret,
    set_secret_store,
)
from app.tools import submit_meal_plan_for_human_approval_tool
from app.validators import evaluate_weekly_meal_plan


def _planned(meal_id: str) -> PlannedMeal:
    e = MEAL_BY_ID[meal_id]
    return PlannedMeal(
        meal_id=e.meal_id,
        name=e.name,
        slot=e.slot,
        prep_minutes=e.prep_minutes,
        protein=e.protein,
        estimated_carbs_g_per_serving=e.estimated_carbs_g_per_serving,
        is_leftover=False,
        ingredients_per_serving=list(e.ingredients_per_serving),
    )


def _baseline_days() -> list[DayMealPlan]:
    return [
        DayMealPlan(
            day=DayOfWeek.MONDAY,
            breakfast=_planned("bf_huevos_espinaca_panela"),
            lunch=_planned("ln_pollo_salsa_verde_calabacita"),
            dinner=_planned("dn_tacos_lechuga_atun_aguacate"),
            snacks=[_planned("sn_jicama_pepino_tajin")],
        ),
        DayMealPlan(
            day=DayOfWeek.TUESDAY,
            breakfast=_planned("bf_yogurt_griego_fruta_nueces"),
            lunch=_planned("ln_bistec_brocoli_wok"),
            dinner=_planned("dn_quesadillas_panela_pollo_nopales"),
            snacks=[_planned("sn_manzana_crema_cacahuate")],
        ),
        DayMealPlan(
            day=DayOfWeek.WEDNESDAY,
            breakfast=_planned("bf_omelette_champinones_jamon"),
            lunch=_planned("ln_lomo_cerdo_ejotes_ensalada"),
            dinner=_planned("dn_tilapia_plancha_ensalada_col"),
            snacks=[_planned("sn_galletas_panela_uvas")],
        ),
        DayMealPlan(
            day=DayOfWeek.THURSDAY,
            breakfast=_planned("bf_machaca_huevo_nopales"),
            lunch=_planned("ln_pescado_veracruzana_ligero"),
            dinner=_planned("dn_alambre_res_ligero"),
            snacks=[_planned("sn_sandia_nueces_chocolate")],
        ),
    ]


def test_validator_catches_prep_cap_leftovers_non_mexico_and_allergens() -> None:
    profile = default_household_profile()
    profile.allergies = ["peanut"]
    days = _baseline_days()

    # Inject multiple policy violations:
    # 1. Monday breakfast takes 45 min (> 30 min cap).
    days[0].breakfast.prep_minutes = 45
    # 2. Tuesday dinner is marked as leftover.
    days[1].dinner.is_leftover = True
    # 3. Wednesday dinner repeats Wednesday lunch.
    days[2].dinner = days[2].lunch.model_copy(update={"slot": MealSlot.DINNER})
    # 4. Thursday dinner includes a hard-to-find non-Mexico ingredient.
    days[3].dinner.ingredients_per_serving.append(
        IngredientItem(
            name="truffle oil",
            quantity=10,
            unit=MetricUnit.MILLILITERS,
            channel=ShoppingChannelMX.SUPERMERCADO,
        )
    )
    # 5. Tuesday snack contains peanut butter -> allergen violation!

    report = evaluate_weekly_meal_plan(
        WeeklyMealPlan(plan_id="bad_week", days=days), profile
    )
    assert report.is_valid is False
    codes = {v.rule_code for v in report.violations}
    assert "PREP_TIME_EXCEEDED" in codes
    assert "DINNER_LEFTOVERS_FORBIDDEN" in codes
    assert "DINNER_REPEATS_LUNCH" in codes
    assert "HARD_TO_FIND_IN_MEXICO" in codes
    assert "ALLERGEN_DETECTED" in codes
    assert report.self_eval_score < 50


def test_validator_catches_incomplete_days() -> None:
    profile = default_household_profile()
    only_two_days = _baseline_days()[:2]
    report = evaluate_weekly_meal_plan(
        WeeklyMealPlan(plan_id="short_week", days=only_two_days), profile
    )
    assert report.is_valid is False
    codes = {v.rule_code for v in report.violations}
    assert "INCOMPLETE_WEEK_DAYS" in codes


def test_multi_agent_architecture_routing_compaction_and_hitl_wiring() -> None:
    # App & root agent names stay synced with manifest/eval conventions.
    assert adk_app.name == "app"
    assert root_agent.name == "meal_planner_coordinator"

    # Multi-agent pattern: Coordinator + 2 specialists.
    sub_by_name = {sub.name: sub for sub in root_agent.sub_agents}
    assert set(sub_by_name.keys()) == {
        "weekly_menu_architect",
        "shopping_list_specialist",
    }

    # Strategic model routing: Pro for Menu Architect, Flash for Coordinator & Shopping.
    assert root_agent.model.model == resolve_model_name(ModelTier.FAST_ROUTING)
    assert sub_by_name["weekly_menu_architect"].model.model == resolve_model_name(
        ModelTier.DEEP_PLANNING
    )
    assert sub_by_name["shopping_list_specialist"].model.model == resolve_model_name(
        ModelTier.FAST_ROUTING
    )
    assert root_agent.model.model != sub_by_name["weekly_menu_architect"].model.model

    # Context & memory wiring: PreloadMemoryTool + async after_agent_callback + compaction.
    assert any(isinstance(t, PreloadMemoryTool) for t in root_agent.tools)
    assert root_agent.after_agent_callback is schedule_async_memory_consolidation
    assert adk_app.events_compaction_config is not None
    assert adk_app.events_compaction_config.token_threshold == 16_000

    # Human-in-the-Loop wiring: resumable App + require_confirmation=True tool.
    assert adk_app.resumability_config is not None
    assert adk_app.resumability_config.is_resumable is True
    assert submit_meal_plan_for_human_approval_tool._require_confirmation is True

    # Runner-wide plugins attached on App.
    plugin_types = {type(p) for p in adk_app.plugins}
    assert SafetyAndGuardrailPlugin in plugin_types
    assert StructuredObservabilityPlugin in plugin_types


def test_secret_manager_store_and_env_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    # Mock Secret Manager RPC response and verify caching.
    calls = 0

    class _FakeSecretClient:
        def access_secret_version(self, request: dict):
            nonlocal calls
            calls += 1
            assert request["name"].endswith("/secrets/GEMINI_API_KEY/versions/latest")
            return SimpleNamespace(
                payload=SimpleNamespace(data=b"synthetic-secret-value-123")
            )

    sm_store = SecretManagerStore(
        project_id="demo-project", ttl_seconds=60, client=_FakeSecretClient()
    )
    set_secret_store(sm_store)
    try:
        assert resolve_runtime_secret("GEMINI_API_KEY") == "synthetic-secret-value-123"
        assert resolve_runtime_secret("GEMINI_API_KEY") == "synthetic-secret-value-123"
        assert calls == 1  # served from TTL cache on second lookup
    finally:
        set_secret_store(None)

    # Local env fallback works cleanly without GCP.
    monkeypatch.setenv("TEST_LOCAL_SECRET", "local-dev-token")
    assert EnvSecretStore().get_secret("TEST_LOCAL_SECRET") == "local-dev-token"
