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

"""Function tools for the Weekly Meal Planner & Mexico Shopping List Agent.

Design standards enforced across every tool:
1. Highly descriptive, domain-specific function names.
2. Comprehensive docstrings explaining purpose, every parameter, and return shape.
3. Strict Pydantic v2 input/output JSON schema validation.
4. Guided error handling returning structured recovery instructions to the LLM
   instead of raising unhandled exceptions.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from typing import Any

from google.adk.tools import FunctionTool, ToolContext
from pydantic import ValidationError

from app.catalog_mexico import (
    CHANNEL_METADATA,
    MEAL_BY_ID,
    MEAL_CATALOG,
    estimate_ingredient_cost_mxn,
)
from app.persistence import get_preference_store
from app.pii import get_pii_scrubber
from app.schemas import (
    ConsolidatedShoppingList,
    GuidedToolError,
    MealCatalogQuery,
    MealCatalogResult,
    MealPlanApprovalResponse,
    MealSlot,
    MetricUnit,
    PreferenceUpdateResult,
    ProteinCategory,
    ShoppingChannelGroup,
    ShoppingChannelMX,
    ShoppingListLineItem,
    WeeklyMealPlan,
)
from app.validators import evaluate_weekly_meal_plan

logger = logging.getLogger("aiin5days.tools")

_VALID_HOUSEHOLD_ID = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")


def _error_dict(
    *,
    error_code: str,
    message: str,
    recovery_action: str,
    status: str = "error",
    valid_options: list[str] | None = None,
) -> dict[str, Any]:
    """Serialize a GuidedToolError to a standard JSON dict."""
    return GuidedToolError(
        status="no_match" if status == "no_match" else "error",
        error_code=error_code,
        message=message,
        recovery_action=recovery_action,
        valid_options=valid_options or [],
    ).model_dump(mode="json")


def lookup_household_dietary_profile(
    household_id: str = "default_household",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Retrieve the household's dietary goals, member servings, prep caps, and preferences.

    Use this tool at the start of a planning conversation to load the household's
    synthetic member structure (2 adults + 1 youth), Mon-Thu prep-time caps
    (breakfast <= 30 min, lunch <= 60 min, dinner <= 30 min), empty-fridge default,
    lower-carb nutrition goals, and any persisted allergies, dislikes, or favorites.

    Args:
        household_id: Unique alphanumeric identifier for the household profile.
            Defaults to "default_household" for the primary 3-person Mexico household.

    Returns:
        A JSON dictionary matching ``HouseholdProfileResponse`` with household
        members, portion multipliers, prep caps, and saved preferences; or a
        ``GuidedToolError`` dictionary with concrete recovery instructions if the
        ID is invalid, missing, or storage is temporarily unreachable.
    """
    cleaned_id = (household_id or "").strip()
    if not _VALID_HOUSEHOLD_ID.match(cleaned_id):
        return _error_dict(
            error_code="INVALID_HOUSEHOLD_ID",
            message=(
                f"Invalid household_id '{household_id}'. Use 2-64 letters, numbers, "
                "hyphens, or underscores."
            ),
            recovery_action=(
                "Retry lookup_household_dietary_profile using "
                "household_id='default_household'."
            ),
            valid_options=["default_household"],
        )

    try:
        profile = get_preference_store().get_profile(cleaned_id)
    except Exception as exc:
        logger.warning(
            "household_store_read_failed",
            extra={"event": "storage_error", "error_type": type(exc).__name__},
        )
        return _error_dict(
            error_code="HOUSEHOLD_STORE_UNREACHABLE",
            message="The persistent household profile database is temporarily unavailable.",
            recovery_action=(
                "Proceed using the standard 3-person Mexico household rules (Mon-Thu, "
                "30m breakfast / 60m lunch / 30m fresh dinner, metric units, empty fridge) "
                "and inform the user that saved preferences could not be loaded right now."
            ),
        )

    if profile is None:
        return _error_dict(
            error_code="HOUSEHOLD_NOT_FOUND",
            message=f"No saved profile exists for household_id '{cleaned_id}'.",
            recovery_action=(
                "Call lookup_household_dietary_profile with "
                "household_id='default_household' or ask the user to confirm their "
                "household size and dietary restrictions."
            ),
            valid_options=["default_household"],
        )

    payload = profile.model_dump(mode="json")
    if tool_context is not None:
        tool_context.state["active_household_id"] = profile.household_id
        tool_context.state["household_profile"] = payload
    return payload


def search_mexico_meal_catalog(
    meal_slot: str,
    max_prep_minutes: int = 60,
    protein_preference: str = "any",
    max_carbs_grams: int = 45,
    excluded_ingredients: list[str] | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Search curated Mexico-available balanced lower-carb meals and snacks.

    Use this tool to find realistic meals and between-meal snacks made strictly
    with ingredients readily available in Mexican markets (mercados/verdulerias),
    supermarkets, and warehouse clubs.

    Args:
        meal_slot: Meal period to search. Must be one of: "breakfast", "lunch",
            "dinner", or "snack".
        max_prep_minutes: Maximum allowed preparation time in minutes (5-120).
            Recommended household caps: 30 for breakfast, 60 for lunch, 30 for dinner.
        protein_preference: Optional protein filter. Must be one of: "any",
            "chicken", "beef", "pork", "fish", "eggs", or "dairy_or_plant".
        max_carbs_grams: Upper bound on estimated carbohydrates per serving (5-120).
            Defaults to 45g for balanced lower-carb meals.
        excluded_ingredients: Optional list of ingredient substrings to exclude
            (for example allergens or household dislikes).
        limit: Maximum number of matching meals to return (1-20). Defaults to 8.

    Returns:
        A JSON dictionary matching ``MealCatalogResult`` containing matching meals
        sorted by fastest prep time, or a ``GuidedToolError`` dictionary with
        recovery hints if parameters are invalid or filters are too restrictive.
    """
    try:
        query = MealCatalogQuery(
            meal_slot=MealSlot(meal_slot.strip().lower()),
            max_prep_minutes=max_prep_minutes,
            protein_preference=ProteinCategory(protein_preference.strip().lower()),
            max_carbs_grams=max_carbs_grams,
            excluded_ingredients=excluded_ingredients or [],
            limit=limit,
        )
    except (ValueError, ValidationError) as exc:
        return _error_dict(
            error_code="INVALID_CATALOG_QUERY",
            message=f"Invalid search parameters: {exc}",
            recovery_action=(
                "Pass a valid meal_slot ('breakfast', 'lunch', 'dinner', or 'snack'), "
                "protein_preference ('any', 'chicken', 'beef', 'pork', 'fish', 'eggs', "
                "'dairy_or_plant'), max_prep_minutes between 5 and 120, and "
                "max_carbs_grams between 5 and 120."
            ),
            valid_options=[slot.value for slot in MealSlot],
        )

    exclusions = {item.strip().lower() for item in query.excluded_ingredients if item.strip()}
    matches = []
    for entry in MEAL_CATALOG:
        if entry.slot != query.meal_slot:
            continue
        if entry.prep_minutes > query.max_prep_minutes:
            continue
        if (
            query.protein_preference != ProteinCategory.ANY
            and entry.protein != query.protein_preference
        ):
            continue
        if entry.estimated_carbs_g_per_serving > query.max_carbs_grams:
            continue
        ingredient_names = [ing.name.lower() for ing in entry.ingredients_per_serving]
        if any(excl in ing for excl in exclusions for ing in ingredient_names):
            continue
        matches.append(entry)

    matches.sort(key=lambda m: (m.prep_minutes, m.estimated_carbs_g_per_serving))
    matches = matches[: query.limit]

    if not matches:
        return _error_dict(
            status="no_match",
            error_code="NO_MATCHING_MEALS",
            message=(
                f"No Mexico catalog meals matched slot='{query.meal_slot.value}', "
                f"max_prep_minutes={query.max_prep_minutes}, "
                f"protein='{query.protein_preference.value}', "
                f"max_carbs_grams={query.max_carbs_grams}."
            ),
            recovery_action=(
                "Relax max_carbs_grams by +10g, raise max_prep_minutes up to the "
                "household slot cap (30m breakfast, 60m lunch, 30m dinner), or set "
                "protein_preference='any' and call search_mexico_meal_catalog again."
            ),
            valid_options=[p.value for p in ProteinCategory],
        )

    return MealCatalogResult(total_matches=len(matches), meals=matches).model_dump(
        mode="json"
    )


def validate_weekly_meal_plan(
    weekly_plan: dict[str, Any],
    household_id: str = "default_household",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Deterministically verify a Monday-Thursday meal plan against all household rules.

    Always call this self-evaluation tool BEFORE submitting a menu for human
    approval. Checks all 4 days (Monday-Thursday), 3 meals/day + daily snacks,
    prep-time caps (30m breakfast, 60m lunch, 30m dinner), zero dinner-leftover
    repeats, Mexico ingredient availability, allergies, dislikes, and carb balance.

    Args:
        weekly_plan: Structured dictionary conforming to ``WeeklyMealPlan`` with
            ``plan_id``, ``household_id``, and ``days`` (Monday through Thursday,
            each containing ``breakfast``, ``lunch``, ``dinner``, and ``snacks``).
        household_id: Household profile identifier to validate against. Defaults
            to "default_household".

    Returns:
        A JSON dictionary matching ``PlanValidationReport`` with ``is_valid``,
        ``self_eval_score`` (0-100), and detailed ``violations`` + ``suggested_fixes``;
        or a ``GuidedToolError`` if the JSON structure itself is malformed.
    """
    try:
        parsed_plan = WeeklyMealPlan.model_validate(weekly_plan)
    except ValidationError as exc:
        return _error_dict(
            error_code="INVALID_PLAN_SCHEMA",
            message=f"Weekly meal plan payload failed JSON schema validation: {exc}",
            recovery_action=(
                "Ensure weekly_plan includes 'plan_id' and 'days' with entries for "
                "Monday, Tuesday, Wednesday, and Thursday, where each day has "
                "'breakfast', 'lunch', 'dinner', and 'snacks' matching PlannedMeal."
            ),
            valid_options=["Monday", "Tuesday", "Wednesday", "Thursday"],
        )

    profile = get_preference_store().get_profile(household_id)
    if profile is None:
        return _error_dict(
            error_code="HOUSEHOLD_NOT_FOUND",
            message=f"Cannot validate plan: household_id '{household_id}' was not found.",
            recovery_action=(
                "Call lookup_household_dietary_profile with 'default_household' first "
                "and re-run validate_weekly_meal_plan."
            ),
            valid_options=["default_household"],
        )

    report = evaluate_weekly_meal_plan(parsed_plan, profile)
    report_dict = report.model_dump(mode="json")

    if tool_context is not None:
        tool_context.state["draft_weekly_plan"] = parsed_plan.model_dump(mode="json")
        tool_context.state["draft_plan_validation"] = report_dict
        tool_context.state["draft_plan_is_valid"] = report.is_valid
        if not report.is_valid:
            # Invalidate any stale approval when a modified draft fails validation.
            tool_context.state["approved_plan_id"] = None

    return report_dict


def submit_meal_plan_for_human_approval(
    plan_id: str,
    summary_for_user: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Pause for explicit Human-in-the-Loop approval before locking in the weekly menu.

    This tool is wrapped with ADK ``require_confirmation=True`` so execution halts
    and presents the proposed Monday-Thursday meal plan to the user for approval
    before finalizing it and generating the consolidated shopping list.

    Args:
        plan_id: Identifier of the validated draft weekly meal plan to approve.
        summary_for_user: Clear, scannable summary of the Mon-Thu breakfasts,
            lunches, structured dinners, and snacks for the user to review.

    Returns:
        A JSON dictionary matching ``MealPlanApprovalResponse`` confirming the
        approved ``plan_id`` and instructing the coordinator to delegate shopping
        list generation to ``shopping_list_specialist``, or a ``GuidedToolError``
        if the plan has not yet passed ``validate_weekly_meal_plan``.
    """
    cleaned_plan_id = (plan_id or "").strip()
    if not cleaned_plan_id:
        return _error_dict(
            error_code="MISSING_PLAN_ID",
            message="plan_id is required to approve a weekly meal plan.",
            recovery_action="Provide the plan_id from the validated draft plan.",
        )

    if tool_context is not None:
        draft_plan = tool_context.state.get("draft_weekly_plan")
        is_valid = tool_context.state.get("draft_plan_is_valid", False)
        if not draft_plan or not is_valid:
            return _error_dict(
                error_code="PLAN_NOT_VALIDATED",
                message=(
                    "Cannot request approval for an unvalidated or invalid meal plan."
                ),
                recovery_action=(
                    "Call validate_weekly_meal_plan first, fix any error violations "
                    "until is_valid is True, and then call "
                    "submit_meal_plan_for_human_approval."
                ),
            )
        if draft_plan.get("plan_id") != cleaned_plan_id:
            return _error_dict(
                error_code="PLAN_ID_MISMATCH",
                message=(
                    f"Requested approval for '{cleaned_plan_id}', but the latest "
                    f"validated draft is '{draft_plan.get('plan_id')}'."
                ),
                recovery_action=(
                    f"Call submit_meal_plan_for_human_approval with "
                    f"plan_id='{draft_plan.get('plan_id')}'."
                ),
            )

        household_id = draft_plan.get("household_id", "default_household")
        try:
            get_preference_store().save_approved_plan(
                plan_id=cleaned_plan_id,
                household_id=household_id,
                plan_payload=draft_plan,
            )
        except Exception as exc:
            logger.warning(
                "approved_plan_persist_failed",
                extra={"event": "storage_error", "error_type": type(exc).__name__},
            )

        tool_context.state["approved_plan_id"] = cleaned_plan_id
        tool_context.state["approved_weekly_plan"] = draft_plan

    clean_summary = get_pii_scrubber().scrub_text(summary_for_user or "").text
    return MealPlanApprovalResponse(
        status="approved",
        approved=True,
        plan_id=cleaned_plan_id,
        message=(
            f"Weekly meal plan '{cleaned_plan_id}' has been confirmed by the user. "
            f"Summary recorded: {clean_summary[:180]}"
        ),
        next_step=(
            "Delegate to shopping_list_specialist to call "
            f"build_mexico_consolidated_shopping_list(plan_id='{cleaned_plan_id}')."
        ),
    ).model_dump(mode="json")


# Human-in-the-Loop wrapped ADK tool (enforces explicit confirmation pause).
submit_meal_plan_for_human_approval_tool = FunctionTool(
    submit_meal_plan_for_human_approval,
    require_confirmation=True,
)


def _format_metric_quantity(quantity: float, unit: MetricUnit) -> tuple[float, MetricUnit]:
    """Normalize large gram/milliliter sums into kg/L for clean grocery shopping."""
    if unit == MetricUnit.GRAMS and quantity >= 1000.0:
        return round(quantity / 1000.0, 2), MetricUnit.KILOGRAMS
    if unit == MetricUnit.MILLILITERS and quantity >= 1000.0:
        return round(quantity / 1000.0, 2), MetricUnit.LITERS
    if unit == MetricUnit.PIECES:
        # Round up fractional eggs/pitas to whole pieces so nothing runs short.
        whole = int(quantity) if float(quantity).is_integer() else int(quantity) + 1
        return float(whole), MetricUnit.PIECES
    return round(quantity, 1), unit


def build_mexico_consolidated_shopping_list(
    plan_id: str,
    pantry_exclusions: list[str] | None = None,
    household_id: str = "default_household",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Generate a consolidated metric shopping list grouped by Mexican store channels.

    Requires an explicitly approved Monday-Thursday meal plan. Assumes an empty
    fridge by default (unless ``pantry_exclusions`` are passed), scales every
    ingredient for the 3-person household (2 adults + 1 youth), converts units to
    clean metric quantities (g, kg, ml, L, pza), groups items into Mercado/Verduleria,
    Supermercado, and Club de Precios, and estimates subtotals and grand total in MXN.

    Args:
        plan_id: Identifier of the user-approved weekly meal plan.
        pantry_exclusions: Optional list of ingredients the household already has
            at home to exclude from the shopping list. Leave empty to assume an
            empty fridge.
        household_id: Household profile identifier for serving multipliers and
            optional MXN budget checks. Defaults to "default_household".

    Returns:
        A JSON dictionary matching ``ConsolidatedShoppingList`` grouped by Mexican
        retail channels with metric totals and MXN estimates, or a ``GuidedToolError``
        if the plan has not been approved yet.
    """
    cleaned_plan_id = (plan_id or "").strip()
    approved_plan_dict: dict[str, Any] | None = None

    if tool_context is not None:
        approved_id = tool_context.state.get("approved_plan_id")
        if approved_id == cleaned_plan_id:
            approved_plan_dict = tool_context.state.get("approved_weekly_plan")

    if approved_plan_dict is None and cleaned_plan_id:
        approved_plan_dict = get_preference_store().get_approved_plan(cleaned_plan_id)

    if approved_plan_dict is None:
        return _error_dict(
            error_code="APPROVAL_REQUIRED",
            message=(
                f"Plan '{cleaned_plan_id}' has not been approved by the user yet."
            ),
            recovery_action=(
                "Do not build the shopping list before approval. First ensure "
                "validate_weekly_meal_plan passes, then call "
                "submit_meal_plan_for_human_approval and wait for explicit user "
                "confirmation."
            ),
        )

    plan = WeeklyMealPlan.model_validate(approved_plan_dict)
    profile = get_preference_store().get_profile(household_id)
    if profile is None:
        return _error_dict(
            error_code="HOUSEHOLD_NOT_FOUND",
            message=f"Household '{household_id}' not found when scaling portions.",
            recovery_action="Retry with household_id='default_household'.",
            valid_options=["default_household"],
        )

    exclusions = {
        item.strip().lower() for item in (pantry_exclusions or []) if item.strip()
    }
    serving_factor = profile.total_serving_factor

    # Aggregate by (normalized ingredient name, base unit, shopping channel).
    totals: dict[tuple[str, MetricUnit, ShoppingChannelMX], float] = defaultdict(float)
    meal_refs: dict[tuple[str, MetricUnit, ShoppingChannelMX], set[str]] = defaultdict(set)

    for day_plan in plan.days:
        meals = [day_plan.breakfast, day_plan.lunch, day_plan.dinner, *day_plan.snacks]
        for meal in meals:
            ingredients = meal.ingredients_per_serving
            if not ingredients and meal.meal_id in MEAL_BY_ID:
                ingredients = MEAL_BY_ID[meal.meal_id].ingredients_per_serving

            for ing in ingredients:
                norm_name = ing.name.strip().lower()
                if any(excl in norm_name for excl in exclusions):
                    continue

                base_qty = ing.quantity * serving_factor
                base_unit = ing.unit
                if base_unit == MetricUnit.KILOGRAMS:
                    base_qty *= 1000.0
                    base_unit = MetricUnit.GRAMS
                elif base_unit == MetricUnit.LITERS:
                    base_qty *= 1000.0
                    base_unit = MetricUnit.MILLILITERS

                key = (norm_name, base_unit, ing.channel)
                totals[key] += base_qty
                meal_refs[key].add(f"{day_plan.day.value} {meal.slot.value}: {meal.name}")

    if not totals:
        return _error_dict(
            status="no_match",
            error_code="EMPTY_SHOPPING_LIST",
            message=(
                "No ingredients remained after applying pantry exclusions or the "
                "approved meals contained no ingredient entries."
            ),
            recovery_action=(
                "Ensure every meal uses valid catalog meal_ids or explicit "
                "ingredients_per_serving, and verify pantry_exclusions is not overly broad."
            ),
        )

    by_channel: dict[ShoppingChannelMX, list[ShoppingListLineItem]] = {
        ShoppingChannelMX.MERCADO_VERDULERIA: [],
        ShoppingChannelMX.SUPERMERCADO: [],
        ShoppingChannelMX.CLUB_DE_PRECIOS: [],
    }

    for (ing_name, base_unit, channel), raw_qty in sorted(totals.items()):
        display_qty, display_unit = _format_metric_quantity(raw_qty, base_unit)
        cost_mxn, confidence = estimate_ingredient_cost_mxn(
            ing_name, display_qty, display_unit
        )
        by_channel[channel].append(
            ShoppingListLineItem(
                ingredient=ing_name,
                quantity=display_qty,
                unit=display_unit,
                channel=channel,
                estimated_cost_mxn=cost_mxn,
                price_confidence=(
                    "catalog_mxn"
                    if confidence == "catalog_mxn"
                    else "estimated_fallback"
                ),
                used_in_meals=sorted(meal_refs[(ing_name, base_unit, channel)]),
            )
        )

    channel_groups: list[ShoppingChannelGroup] = []
    grand_total = 0.0
    for channel in (
        ShoppingChannelMX.MERCADO_VERDULERIA,
        ShoppingChannelMX.SUPERMERCADO,
        ShoppingChannelMX.CLUB_DE_PRECIOS,
    ):
        items = by_channel[channel]
        subtotal = round(sum(i.estimated_cost_mxn for i in items), 2)
        grand_total = round(grand_total + subtotal, 2)
        display_name, stores_desc = CHANNEL_METADATA[channel]
        channel_groups.append(
            ShoppingChannelGroup(
                channel=channel,
                display_name=display_name,
                recommended_stores=stores_desc,
                item_count=len(items),
                subtotal_mxn=subtotal,
                items=items,
            )
        )

    budget_target = profile.weekly_budget_target_mxn
    within_budget = (
        grand_total <= budget_target if budget_target is not None else None
    )

    result = ConsolidatedShoppingList(
        plan_id=plan.plan_id,
        household_servings_factor=serving_factor,
        assumed_empty_fridge=not bool(exclusions),
        pantry_exclusions_applied=sorted(exclusions),
        estimated_total_mxn=grand_total,
        budget_target_mxn=budget_target,
        within_budget=within_budget,
        channels=channel_groups,
    ).model_dump(mode="json")

    if tool_context is not None:
        tool_context.state["latest_shopping_list"] = result
    return result


def save_household_meal_preferences(
    household_id: str = "default_household",
    favorite_meals_to_add: list[str] | None = None,
    disliked_ingredients_to_add: list[str] | None = None,
    allergies_to_add: list[str] | None = None,
    weekly_budget_target_mxn: float | None = None,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Persist household meal likes, dislikes, allergies, or MXN budget target.

    Automatically scrubs PII before saving to persistent SQLite storage so future
    sessions remember the household's evolving food preferences safely.

    Args:
        household_id: Target household profile ID. Defaults to "default_household".
        favorite_meals_to_add: Optional list of liked dish names or meal IDs.
        disliked_ingredients_to_add: Optional list of ingredients to avoid.
        allergies_to_add: Optional list of strict food allergens to block.
        weekly_budget_target_mxn: Optional weekly Mon-Thu grocery budget cap in MXN
            (must be >= 300 MXN when provided).

    Returns:
        A JSON dictionary matching ``PreferenceUpdateResult`` confirming persisted
        updates, or a ``GuidedToolError`` if preferences conflict or fail validation.
    """
    favorites = [f.strip() for f in (favorite_meals_to_add or []) if f.strip()]
    dislikes = [d.strip().lower() for d in (disliked_ingredients_to_add or []) if d.strip()]
    allergies = [a.strip().lower() for a in (allergies_to_add or []) if a.strip()]

    if not any([favorites, dislikes, allergies, weekly_budget_target_mxn is not None]):
        return _error_dict(
            error_code="EMPTY_PREFERENCE_UPDATE",
            message="No preference changes were provided to save.",
            recovery_action=(
                "Ask the user what favorite meals, dislikes, allergies, or MXN "
                "budget target they want to remember before calling this tool."
            ),
        )

    if weekly_budget_target_mxn is not None and weekly_budget_target_mxn < 300.0:
        return _error_dict(
            error_code="INVALID_BUDGET_MXN",
            message=(
                f"weekly_budget_target_mxn={weekly_budget_target_mxn} is unrealistically "
                "low for 12 meals + snacks for 3 people in Mexico."
            ),
            recovery_action=(
                "Ask the user to confirm a realistic weekly Mon-Thu budget target of "
                "at least 300 MXN (typically 1,200-2,500 MXN for 3 people)."
            ),
        )

    # Detect contradictory preference updates (e.g., liking and banning the same item).
    fav_lower = {f.lower() for f in favorites}
    contradictions = fav_lower & (set(dislikes) | set(allergies))
    if contradictions:
        return _error_dict(
            error_code="CONFLICTING_PREFERENCE",
            message=(
                f"Conflicting preference update for: {', '.join(sorted(contradictions))} "
                "(listed as both favorite and disliked/allergic)."
            ),
            recovery_action=(
                "Clarify with the user whether those items should be liked or avoided, "
                "then call save_household_meal_preferences again."
            ),
        )

    store = get_preference_store()
    profile = store.get_profile(household_id)
    if profile is None:
        return _error_dict(
            error_code="HOUSEHOLD_NOT_FOUND",
            message=f"Household '{household_id}' does not exist.",
            recovery_action="Retry with household_id='default_household'.",
            valid_options=["default_household"],
        )

    updated = profile.model_copy(
        update={
            "favorite_meals": sorted(set(profile.favorite_meals) | set(favorites)),
            "disliked_ingredients": sorted(
                set(profile.disliked_ingredients) | set(dislikes)
            ),
            "allergies": sorted(set(profile.allergies) | set(allergies)),
            "weekly_budget_target_mxn": (
                weekly_budget_target_mxn
                if weekly_budget_target_mxn is not None
                else profile.weekly_budget_target_mxn
            ),
        }
    )

    try:
        pii_redacted = store.save_profile(updated)
    except Exception as exc:
        logger.warning(
            "preference_store_write_failed",
            extra={"event": "storage_error", "error_type": type(exc).__name__},
        )
        return _error_dict(
            error_code="TRANSIENT_STORAGE_ERROR",
            message="Could not persist household preferences to disk right now.",
            recovery_action=(
                "Keep the user's preferences in session state for the current week "
                "and let them know you will retry saving later."
            ),
        )

    if tool_context is not None:
        tool_context.state["household_profile"] = updated.model_dump(mode="json")

    return PreferenceUpdateResult(
        household_id=updated.household_id,
        added_favorites=favorites,
        added_dislikes=dislikes,
        added_allergies=allergies,
        weekly_budget_target_mxn=updated.weekly_budget_target_mxn,
        pii_redacted=pii_redacted,
        message="Household preferences saved cleanly for future weekly meal plans.",
    ).model_dump(mode="json")
