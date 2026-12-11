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

"""Unit tests for all 6 ADK tools, Pydantic schemas, and guided error recovery."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.catalog_mexico import MEAL_BY_ID
from app.persistence import HouseholdPreferenceStore, set_preference_store
from app.tools import (
    build_mexico_consolidated_shopping_list,
    lookup_household_dietary_profile,
    save_household_meal_preferences,
    search_mexico_meal_catalog,
    submit_meal_plan_for_human_approval,
    validate_weekly_meal_plan,
)


@pytest.fixture(autouse=True)
def isolated_store(tmp_path: Path):
    """Run every test against an isolated temporary SQLite database."""
    store = HouseholdPreferenceStore(db_path=tmp_path / "test_household.db")
    set_preference_store(store)
    yield store
    set_preference_store(None)


def _fake_tool_context(initial_state: dict[str, Any] | None = None) -> Any:
    return SimpleNamespace(state=dict(initial_state or {}))


def _meal_payload(meal_id: str) -> dict[str, Any]:
    entry = MEAL_BY_ID[meal_id]
    return {
        "meal_id": entry.meal_id,
        "name": entry.name,
        "slot": entry.slot.value,
        "prep_minutes": entry.prep_minutes,
        "protein": entry.protein.value,
        "estimated_carbs_g_per_serving": entry.estimated_carbs_g_per_serving,
        "is_leftover": False,
        "ingredients_per_serving": [
            i.model_dump(mode="json") for i in entry.ingredients_per_serving
        ],
    }


def _valid_mon_thu_plan(plan_id: str = "week_2026_w50") -> dict[str, Any]:
    return {
        "plan_id": plan_id,
        "household_id": "default_household",
        "days": [
            {
                "day": "Monday",
                "breakfast": _meal_payload("bf_huevos_espinaca_panela"),
                "lunch": _meal_payload("ln_pollo_salsa_verde_calabacita"),
                "dinner": _meal_payload("dn_tacos_lechuga_atun_aguacate"),
                "snacks": [_meal_payload("sn_jicama_pepino_tajin")],
            },
            {
                "day": "Tuesday",
                "breakfast": _meal_payload("bf_yogurt_griego_fruta_nueces"),
                "lunch": _meal_payload("ln_bistec_brocoli_wok"),
                "dinner": _meal_payload("dn_quesadillas_panela_pollo_nopales"),
                "snacks": [_meal_payload("sn_manzana_crema_cacahuate")],
            },
            {
                "day": "Wednesday",
                "breakfast": _meal_payload("bf_omelette_champinones_jamon"),
                "lunch": _meal_payload("ln_lomo_cerdo_ejotes_ensalada"),
                "dinner": _meal_payload("dn_tilapia_plancha_ensalada_col"),
                "snacks": [_meal_payload("sn_galletas_panela_uvas")],
            },
            {
                "day": "Thursday",
                "breakfast": _meal_payload("bf_machaca_huevo_nopales"),
                "lunch": _meal_payload("ln_pescado_veracruzana_ligero"),
                "dinner": _meal_payload("dn_alambre_res_ligero"),
                "snacks": [_meal_payload("sn_sandia_nueces_chocolate")],
            },
        ],
    }


def test_lookup_household_dietary_profile_default_and_errors() -> None:
    ctx = _fake_tool_context()
    profile = lookup_household_dietary_profile("default_household", tool_context=ctx)
    assert profile["status"] == "success"
    assert profile["location_country"] == "Mexico"
    assert profile["currency"] == "MXN"
    assert profile["unit_system"] == "metric"
    assert profile["assume_empty_fridge"] is True
    assert profile["allow_dinner_leftovers"] is False
    assert profile["prep_time_caps"] == {
        "breakfast_max_minutes": 30,
        "lunch_max_minutes": 60,
        "dinner_max_minutes": 30,
    }
    assert len(profile["members"]) == 3
    assert profile["total_serving_factor"] == pytest.approx(2.85)
    assert ctx.state["active_household_id"] == "default_household"

    # Guided error on invalid ID characters.
    bad = lookup_household_dietary_profile("bad id!@#")
    assert bad["status"] == "error"
    assert bad["error_code"] == "INVALID_HOUSEHOLD_ID"
    assert "default_household" in bad["recovery_action"]

    # Guided error on missing household.
    missing = lookup_household_dietary_profile("nonexistent_family_99")
    assert missing["status"] == "error"
    assert missing["error_code"] == "HOUSEHOLD_NOT_FOUND"
    assert "default_household" in missing["valid_options"]


def test_search_mexico_meal_catalog_filters_and_guided_errors() -> None:
    # Fast breakfasts (<= 20 min).
    bf = search_mexico_meal_catalog("breakfast", max_prep_minutes=20, max_carbs_grams=25)
    assert bf["status"] == "success"
    assert bf["total_matches"] >= 3
    assert all(m["prep_minutes"] <= 20 for m in bf["meals"])

    # Pork lunch lookup.
    pork = search_mexico_meal_catalog("lunch", max_prep_minutes=60, protein_preference="pork")
    assert pork["status"] == "success"
    assert all(m["protein"] == "pork" for m in pork["meals"])

    # Exclude spinach from breakfasts.
    no_spinach = search_mexico_meal_catalog(
        "breakfast", excluded_ingredients=["spinach"]
    )
    assert no_spinach["status"] == "success"
    for meal in no_spinach["meals"]:
        names = [i["name"].lower() for i in meal["ingredients_per_serving"]]
        assert not any("spinach" in n for n in names)

    # Guided error: invalid slot.
    bad_slot = search_mexico_meal_catalog("midnight_feast")
    assert bad_slot["status"] == "error"
    assert bad_slot["error_code"] == "INVALID_CATALOG_QUERY"
    assert "dinner" in bad_slot["valid_options"]

    # Guided error: impossible constraints return structured no_match.
    impossible = search_mexico_meal_catalog(
        "lunch", max_prep_minutes=5, max_carbs_grams=5
    )
    assert impossible["status"] == "no_match"
    assert impossible["error_code"] == "NO_MATCHING_MEALS"
    assert "Relax" in impossible["recovery_action"]


def test_full_validate_approve_and_consolidate_mexico_shopping_list() -> None:
    ctx = _fake_tool_context()
    plan = _valid_mon_thu_plan()

    # Step 1: Shopping list refuses before human approval.
    blocked = build_mexico_consolidated_shopping_list(
        plan_id=plan["plan_id"], tool_context=ctx
    )
    assert blocked["status"] == "error"
    assert blocked["error_code"] == "APPROVAL_REQUIRED"

    # Step 2: Approval refuses before validation.
    unvalidated = submit_meal_plan_for_human_approval(
        plan_id=plan["plan_id"],
        summary_for_user="Mon-Thu draft",
        tool_context=ctx,
    )
    assert unvalidated["status"] == "error"
    assert unvalidated["error_code"] == "PLAN_NOT_VALIDATED"

    # Step 3: Validate full Mon-Thu plan -> 100/100.
    report = validate_weekly_meal_plan(plan, tool_context=ctx)
    assert report["is_valid"] is True
    assert report["self_eval_score"] == 100
    assert report["total_meals_checked"] == 12
    assert report["total_snacks_checked"] == 4

    # Step 4: Approve after HITL confirmation.
    approval = submit_meal_plan_for_human_approval(
        plan_id=plan["plan_id"],
        summary_for_user="Mon-Thu lower-carb plan for 3",
        tool_context=ctx,
    )
    assert approval["approved"] is True
    assert approval["status"] == "approved"
    assert ctx.state["approved_plan_id"] == plan["plan_id"]

    # Step 5: Build consolidated metric shopping list grouped into Mexico channels.
    shopping = build_mexico_consolidated_shopping_list(
        plan_id=plan["plan_id"], tool_context=ctx
    )
    assert shopping["status"] == "success"
    assert shopping["assumed_empty_fridge"] is True
    assert shopping["currency"] == "MXN"
    assert shopping["estimated_total_mxn"] > 400.0

    channels_by_id = {c["channel"]: c for c in shopping["channels"]}
    assert set(channels_by_id.keys()) == {
        "mercado_verduleria",
        "supermercado",
        "club_de_precios",
    }
    assert channels_by_id["mercado_verduleria"]["item_count"] > 5
    assert channels_by_id["supermercado"]["item_count"] > 5
    assert channels_by_id["club_de_precios"]["item_count"] >= 3

    # Verify subtotals sum to grand total and all units are metric.
    subtotal_sum = round(sum(c["subtotal_mxn"] for c in shopping["channels"]), 2)
    assert subtotal_sum == pytest.approx(shopping["estimated_total_mxn"])
    valid_units = {"g", "kg", "ml", "L", "pza"}
    for channel in shopping["channels"]:
        for item in channel["items"]:
            assert item["unit"] in valid_units
            assert item["quantity"] > 0

    # Verify pantry exclusion works cleanly when user already has an ingredient.
    shopping_excl = build_mexico_consolidated_shopping_list(
        plan_id=plan["plan_id"],
        pantry_exclusions=["extra virgin olive oil"],
        tool_context=ctx,
    )
    assert shopping_excl["assumed_empty_fridge"] is False
    all_names = [
        item["ingredient"]
        for c in shopping_excl["channels"]
        for item in c["items"]
    ]
    assert "extra virgin olive oil" not in all_names
    assert shopping_excl["estimated_total_mxn"] < shopping["estimated_total_mxn"]


def test_save_household_meal_preferences_persistence_pii_and_conflicts() -> None:
    # Contradictory preferences produce guided error.
    conflict = save_household_meal_preferences(
        favorite_meals_to_add=["avocado"],
        disliked_ingredients_to_add=["avocado"],
    )
    assert conflict["status"] == "error"
    assert conflict["error_code"] == "CONFLICTING_PREFERENCE"

    # Unrealistic budget returns guided error.
    low_budget = save_household_meal_preferences(weekly_budget_target_mxn=50.0)
    assert low_budget["status"] == "error"
    assert low_budget["error_code"] == "INVALID_BUDGET_MXN"

    # Valid update with accidental PII gets scrubbed before SQLite write.
    saved = save_household_meal_preferences(
        favorite_meals_to_add=[
            "Alambre de res (contact user@example.com or +52 55 1234 5678)"
        ],
        disliked_ingredients_to_add=["liver"],
        weekly_budget_target_mxn=1800.0,
    )
    assert saved["status"] == "success"
    assert saved["pii_redacted"] is True
    assert saved["weekly_budget_target_mxn"] == 1800.0

    reloaded = lookup_household_dietary_profile("default_household")
    assert reloaded["weekly_budget_target_mxn"] == 1800.0
    assert "liver" in reloaded["disliked_ingredients"]
    joined_favs = " ".join(reloaded["favorite_meals"])
    assert "user@example.com" not in joined_favs
    assert "1234 5678" not in joined_favs
    assert "[REDACTED_EMAIL]" in joined_favs
