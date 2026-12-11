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

"""Deterministic self-evaluation validator for Monday-Thursday weekly meal plans.

Enforces every household rule in pure Python before a plan can reach the
Human-in-the-Loop approval gate or shopping list consolidation.
"""

from __future__ import annotations

from app.catalog_mexico import HARD_TO_FIND_IN_MEXICO, MEAL_BY_ID
from app.schemas import (
    DayOfWeek,
    HouseholdProfileResponse,
    MealSlot,
    PlannedMeal,
    PlanValidationReport,
    ValidationViolation,
    WeeklyMealPlan,
)

REQUIRED_DAYS: tuple[DayOfWeek, ...] = (
    DayOfWeek.MONDAY,
    DayOfWeek.TUESDAY,
    DayOfWeek.WEDNESDAY,
    DayOfWeek.THURSDAY,
)

LEFTOVER_KEYWORDS: tuple[str, ...] = (
    "leftover",
    "reheated",
    "sobras",
    "recalentado",
    "same as lunch",
)


def _hydrate_ingredients(meal: PlannedMeal) -> list[str]:
    """Return lowercase ingredient names from the meal or its catalog entry."""
    if meal.ingredients_per_serving:
        return [item.name.strip().lower() for item in meal.ingredients_per_serving]
    catalog_entry = MEAL_BY_ID.get(meal.meal_id)
    if catalog_entry:
        return [item.name.strip().lower() for item in catalog_entry.ingredients_per_serving]
    return []


def evaluate_weekly_meal_plan(
    plan: WeeklyMealPlan,
    profile: HouseholdProfileResponse,
) -> PlanValidationReport:
    """Deterministically validate a Mon-Thu weekly plan and compute a 0-100 score.

    Checks:
      1. Coverage of all 4 required days (Monday-Thursday) with no duplicates.
      2. Prep-time caps: breakfast <= 30m, lunch <= 60m, dinner <= 30m.
      3. Structured fresh dinners: zero leftover flags, keywords, or lunch repeats.
      4. Mexico ingredient availability (no hard-to-find specialty items).
      5. Household allergies & disliked ingredients.
      6. Healthy carb balance (lower-carb focus while staying safe for a 12yo).
      7. Daily between-meal snacks included.
    """
    violations: list[ValidationViolation] = []
    caps = profile.prep_time_caps
    allergies = {a.strip().lower() for a in profile.allergies if a.strip()}
    dislikes = {d.strip().lower() for d in profile.disliked_ingredients if d.strip()}

    seen_days: set[DayOfWeek] = set()
    all_main_meals: list[PlannedMeal] = []
    total_snacks = 0
    proteins_used: set[str] = set()

    for day_plan in plan.days:
        day_name = day_plan.day.value
        if day_plan.day in seen_days:
            violations.append(
                ValidationViolation(
                    rule_code="DUPLICATE_DAY",
                    severity="error",
                    day=day_name,
                    detail=f"Day '{day_name}' appears more than once in the weekly plan.",
                    suggested_fix=f"Keep exactly one DayMealPlan entry for {day_name}.",
                )
            )
        seen_days.add(day_plan.day)

        slot_pairs: list[tuple[MealSlot, PlannedMeal, int]] = [
            (MealSlot.BREAKFAST, day_plan.breakfast, caps.breakfast_max_minutes),
            (MealSlot.LUNCH, day_plan.lunch, caps.lunch_max_minutes),
            (MealSlot.DINNER, day_plan.dinner, caps.dinner_max_minutes),
        ]

        # Check dinner is not a repeat of lunch on the same day.
        if (
            day_plan.dinner.meal_id == day_plan.lunch.meal_id
            or day_plan.dinner.name.strip().lower() == day_plan.lunch.name.strip().lower()
        ):
            violations.append(
                ValidationViolation(
                    rule_code="DINNER_REPEATS_LUNCH",
                    severity="error",
                    day=day_name,
                    meal_slot=MealSlot.DINNER.value,
                    detail=(
                        f"Dinner '{day_plan.dinner.name}' repeats lunch on {day_name}. "
                        "Household requires structured fresh dinners, never leftovers."
                    ),
                    suggested_fix=(
                        f"Replace {day_name} dinner with a distinct fresh dinner "
                        f"taking <= {caps.dinner_max_minutes} minutes."
                    ),
                )
            )

        # Check explicit leftover flag or wording on dinner.
        dinner_lower = day_plan.dinner.name.lower()
        if not profile.allow_dinner_leftovers and (
            day_plan.dinner.is_leftover
            or any(kw in dinner_lower for kw in LEFTOVER_KEYWORDS)
        ):
            violations.append(
                ValidationViolation(
                    rule_code="DINNER_LEFTOVERS_FORBIDDEN",
                    severity="error",
                    day=day_name,
                    meal_slot=MealSlot.DINNER.value,
                    detail=(
                        f"Dinner '{day_plan.dinner.name}' on {day_name} is marked or "
                        "named as leftovers."
                    ),
                    suggested_fix=(
                        "Select a fresh structured dinner from search_mexico_meal_catalog "
                        "with meal_slot='dinner' and max_prep_minutes=30."
                    ),
                )
            )

        for expected_slot, meal, max_prep in slot_pairs:
            all_main_meals.append(meal)
            proteins_used.add(meal.protein.value)

            if meal.slot != expected_slot:
                violations.append(
                    ValidationViolation(
                        rule_code="SLOT_MISMATCH",
                        severity="error",
                        day=day_name,
                        meal_slot=expected_slot.value,
                        detail=(
                            f"Meal '{meal.name}' has slot '{meal.slot.value}' but was "
                            f"placed in '{expected_slot.value}'."
                        ),
                        suggested_fix=(
                            f"Place a valid {expected_slot.value} meal in {day_name} "
                            f"{expected_slot.value}."
                        ),
                    )
                )

            if meal.prep_minutes > max_prep:
                violations.append(
                    ValidationViolation(
                        rule_code="PREP_TIME_EXCEEDED",
                        severity="error",
                        day=day_name,
                        meal_slot=expected_slot.value,
                        detail=(
                            f"'{meal.name}' takes {meal.prep_minutes} min, exceeding "
                            f"the {expected_slot.value} cap of {max_prep} min."
                        ),
                        suggested_fix=(
                            f"Swap '{meal.name}' for a {expected_slot.value} option "
                            f"taking <= {max_prep} minutes."
                        ),
                    )
                )

            # Check carb-conscious range (lower-carb <= 45g/meal, never extreme 0g crash diet).
            if meal.estimated_carbs_g_per_serving > 45:
                violations.append(
                    ValidationViolation(
                        rule_code="HIGH_CARB_MEAL",
                        severity="warning",
                        day=day_name,
                        meal_slot=expected_slot.value,
                        detail=(
                            f"'{meal.name}' has {meal.estimated_carbs_g_per_serving}g "
                            "carbs/serving, above the household lower-carb target (<=45g)."
                        ),
                        suggested_fix=(
                            "Reduce refined starch portions or swap for a lower-carb option."
                        ),
                    )
                )

            ingredients = _hydrate_ingredients(meal)
            for ing_name in ingredients:
                if any(hard in ing_name for hard in HARD_TO_FIND_IN_MEXICO):
                    violations.append(
                        ValidationViolation(
                            rule_code="HARD_TO_FIND_IN_MEXICO",
                            severity="error",
                            day=day_name,
                            meal_slot=expected_slot.value,
                            detail=(
                                f"Ingredient '{ing_name}' in '{meal.name}' is hard to "
                                "find in regular Mexican markets or supermarkets."
                            ),
                            suggested_fix=(
                                "Replace with a common Mexican ingredient available at "
                                "verdulerias or supermarkets."
                            ),
                        )
                    )
                if any(allergy in ing_name for allergy in allergies):
                    violations.append(
                        ValidationViolation(
                            rule_code="ALLERGEN_DETECTED",
                            severity="error",
                            day=day_name,
                            meal_slot=expected_slot.value,
                            detail=(
                                f"Ingredient '{ing_name}' in '{meal.name}' violates a "
                                "household allergy restriction."
                            ),
                            suggested_fix=(
                                f"Remove '{meal.name}' immediately and search the catalog "
                                "with the allergen in excluded_ingredients."
                            ),
                        )
                    )
                if any(dislike in ing_name for dislike in dislikes):
                    violations.append(
                        ValidationViolation(
                            rule_code="DISLIKED_INGREDIENT",
                            severity="warning",
                            day=day_name,
                            meal_slot=expected_slot.value,
                            detail=(
                                f"Ingredient '{ing_name}' in '{meal.name}' is on the "
                                "household's disliked list."
                            ),
                            suggested_fix=(
                                f"Swap '{meal.name}' for a meal excluding '{ing_name}'."
                            ),
                        )
                    )

        # Check between-meal snacks for each day.
        if not day_plan.snacks:
            violations.append(
                ValidationViolation(
                    rule_code="MISSING_DAILY_SNACK",
                    severity="warning",
                    day=day_name,
                    meal_slot=MealSlot.SNACK.value,
                    detail=f"No between-meal snack scheduled for {day_name}.",
                    suggested_fix=(
                        "Add at least one healthy snack (fruit, jicama, crackers, "
                        "yogurt, or light treat) from search_mexico_meal_catalog."
                    ),
                )
            )
        else:
            total_snacks += len(day_plan.snacks)
            for snack in day_plan.snacks:
                for ing_name in _hydrate_ingredients(snack):
                    if any(allergy in ing_name for allergy in allergies):
                        violations.append(
                            ValidationViolation(
                                rule_code="ALLERGEN_DETECTED",
                                severity="error",
                                day=day_name,
                                meal_slot=MealSlot.SNACK.value,
                                detail=(
                                    f"Snack '{snack.name}' contains allergen '{ing_name}'."
                                ),
                                suggested_fix="Replace snack with an allergen-free option.",
                            )
                        )

    # Verify all 4 required days (Monday-Thursday) exist.
    missing_days = [d.value for d in REQUIRED_DAYS if d not in seen_days]
    if missing_days:
        violations.append(
            ValidationViolation(
                rule_code="INCOMPLETE_WEEK_DAYS",
                severity="error",
                detail=f"Weekly plan is missing required days: {', '.join(missing_days)}.",
                suggested_fix=(
                    "Add DayMealPlan entries for every missing day (Monday through "
                    "Thursday) with breakfast, lunch, dinner, and snacks."
                ),
            )
        )

    # Encourage protein variety across the 4 days.
    if len(all_main_meals) >= 12 and len(proteins_used) < 3:
        violations.append(
            ValidationViolation(
                rule_code="LOW_PROTEIN_VARIETY",
                severity="warning",
                detail=(
                    f"Only {len(proteins_used)} protein categories used across 12 meals."
                ),
                suggested_fix=(
                    "Mix across chicken, beef, pork, fish, and eggs for better variety."
                ),
            )
        )

    avg_carbs = (
        round(
            sum(m.estimated_carbs_g_per_serving for m in all_main_meals)
            / len(all_main_meals),
            1,
        )
        if all_main_meals
        else 0.0
    )

    error_count = sum(1 for v in violations if v.severity == "error")
    warning_count = sum(1 for v in violations if v.severity == "warning")
    score = max(0, 100 - (error_count * 20) - (warning_count * 5))
    is_valid = error_count == 0

    summary = (
        f"Plan '{plan.plan_id}' passed all mandatory household rules "
        f"(self-eval score: {score}/100, {len(all_main_meals)} main meals, "
        f"{total_snacks} snacks, avg {avg_carbs}g carbs/meal)."
        if is_valid
        else (
            f"Plan '{plan.plan_id}' failed {error_count} mandatory rule(s) and "
            f"{warning_count} warning(s) (self-eval score: {score}/100). "
            "Fix every error violation and re-run validate_weekly_meal_plan before "
            "requesting human approval."
        )
    )

    return PlanValidationReport(
        status="valid" if is_valid else "invalid",
        is_valid=is_valid,
        plan_id=plan.plan_id,
        self_eval_score=score,
        total_meals_checked=len(all_main_meals),
        total_snacks_checked=total_snacks,
        avg_carbs_g_per_meal=avg_carbs,
        violations=violations,
        summary=summary,
    )
