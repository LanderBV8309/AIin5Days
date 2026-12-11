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

"""Strict Pydantic v2 schemas for the Weekly Meal Planner & Mexico Shopping Agent.

All tool inputs, outputs, validation reports, approval payloads, and guided
error-recovery objects are validated through these explicit JSON schemas so
tool arguments are tightly constrained and failures always return actionable
recovery instructions to the LLM.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DayOfWeek(StrEnum):
    """Supported planning days (Monday through Thursday)."""

    MONDAY = "Monday"
    TUESDAY = "Tuesday"
    WEDNESDAY = "Wednesday"
    THURSDAY = "Thursday"


class MealSlot(StrEnum):
    """Meal and snack slots within each day."""

    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"
    SNACK = "snack"


class ProteinCategory(StrEnum):
    """Household-supported protein categories."""

    CHICKEN = "chicken"
    BEEF = "beef"
    PORK = "pork"
    FISH = "fish"
    EGGS = "eggs"
    DAIRY_OR_PLANT = "dairy_or_plant"
    ANY = "any"


class ShoppingChannelMX(StrEnum):
    """Mexican grocery retail channels for grouping the shopping list."""

    MERCADO_VERDULERIA = "mercado_verduleria"
    SUPERMERCADO = "supermercado"
    CLUB_DE_PRECIOS = "club_de_precios"


class MetricUnit(StrEnum):
    """Metric measurement units used across recipes and shopping lists."""

    GRAMS = "g"
    KILOGRAMS = "kg"
    MILLILITERS = "ml"
    LITERS = "L"
    PIECES = "pza"


class GuidedToolError(BaseModel):
    """Structured error response giving the LLM concrete recovery steps."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["error", "no_match"] = "error"
    error_code: str = Field(
        ...,
        description="Machine-readable error identifier (e.g. INVALID_MEAL_SLOT).",
    )
    message: str = Field(
        ...,
        description="Clear human- and LLM-readable explanation of what failed.",
    )
    recovery_action: str = Field(
        ...,
        description="Explicit next step the agent should take to recover gracefully.",
    )
    valid_options: list[str] = Field(
        default_factory=list,
        description="Allowed parameter values when the error is invalid input.",
    )


class HouseholdMember(BaseModel):
    """Privacy-safe synthetic household member profile."""

    model_config = ConfigDict(extra="forbid")

    member_id: str = Field(..., min_length=2, max_length=32)
    role: Literal["adult", "youth"]
    age_years: int = Field(..., ge=1, le=120)
    portion_multiplier: float = Field(
        ...,
        gt=0.25,
        le=2.0,
        description="Scaling factor relative to one standard adult serving.",
    )
    nutrition_note: str = Field(..., min_length=3, max_length=200)


class PrepTimeCaps(BaseModel):
    """Maximum allowed preparation time in minutes per meal slot."""

    model_config = ConfigDict(extra="forbid")

    breakfast_max_minutes: int = Field(default=30, ge=5, le=120)
    lunch_max_minutes: int = Field(default=60, ge=10, le=180)
    dinner_max_minutes: int = Field(default=30, ge=5, le=120)


class HouseholdProfileResponse(BaseModel):
    """Full household dietary, schedule, and shopping configuration."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    household_id: str
    location_country: str = "Mexico"
    currency: str = "MXN"
    unit_system: Literal["metric"] = "metric"
    planning_days: list[DayOfWeek] = Field(
        default_factory=lambda: [
            DayOfWeek.MONDAY,
            DayOfWeek.TUESDAY,
            DayOfWeek.WEDNESDAY,
            DayOfWeek.THURSDAY,
        ]
    )
    assume_empty_fridge: bool = True
    allow_dinner_leftovers: bool = False
    dietary_goals: list[str]
    allergies: list[str] = Field(default_factory=list)
    disliked_ingredients: list[str] = Field(default_factory=list)
    favorite_meals: list[str] = Field(default_factory=list)
    weekly_budget_target_mxn: float | None = Field(default=None, ge=300.0)
    prep_time_caps: PrepTimeCaps = Field(default_factory=PrepTimeCaps)
    members: list[HouseholdMember]
    total_serving_factor: float = Field(
        ...,
        description="Sum of portion multipliers across household members.",
    )


class IngredientItem(BaseModel):
    """Single ingredient entry for one standard serving or a recipe batch."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=100)
    quantity: float = Field(..., gt=0)
    unit: MetricUnit
    channel: ShoppingChannelMX
    notes: str = ""


class MealCatalogEntry(BaseModel):
    """Curated, Mexico-available meal or snack entry."""

    model_config = ConfigDict(extra="forbid")

    meal_id: str = Field(..., min_length=3, max_length=64)
    name: str = Field(..., min_length=3, max_length=120)
    slot: MealSlot
    cuisine: str
    protein: ProteinCategory
    prep_minutes: int = Field(..., ge=1, le=90)
    estimated_carbs_g_per_serving: int = Field(..., ge=0, le=120)
    estimated_protein_g_per_serving: int = Field(..., ge=0, le=100)
    kid_friendly: bool = True
    mexico_available: bool = True
    description: str
    ingredients_per_serving: list[IngredientItem] = Field(..., min_length=1)


class MealCatalogQuery(BaseModel):
    """Validated search parameters for querying the Mexico meal catalog."""

    model_config = ConfigDict(extra="forbid")

    meal_slot: MealSlot
    max_prep_minutes: int = Field(default=60, ge=5, le=120)
    protein_preference: ProteinCategory = ProteinCategory.ANY
    max_carbs_grams: int = Field(default=45, ge=5, le=120)
    excluded_ingredients: list[str] = Field(default_factory=list)
    limit: int = Field(default=8, ge=1, le=20)


class MealCatalogResult(BaseModel):
    """Result payload returned by search_mexico_meal_catalog."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    total_matches: int
    meals: list[MealCatalogEntry]


class PlannedMeal(BaseModel):
    """A concrete meal selected for a specific day and slot."""

    model_config = ConfigDict(extra="forbid")

    meal_id: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=3, max_length=120)
    slot: MealSlot
    prep_minutes: int = Field(..., ge=1, le=120)
    protein: ProteinCategory
    estimated_carbs_g_per_serving: int = Field(..., ge=0, le=150)
    is_leftover: bool = False
    ingredients_per_serving: list[IngredientItem] = Field(default_factory=list)


class DayMealPlan(BaseModel):
    """Complete single-day meal schedule (3 structured meals + snacks)."""

    model_config = ConfigDict(extra="forbid")

    day: DayOfWeek
    breakfast: PlannedMeal
    lunch: PlannedMeal
    dinner: PlannedMeal
    snacks: list[PlannedMeal] = Field(default_factory=list)


class WeeklyMealPlan(BaseModel):
    """Complete Monday-Thursday weekly meal plan for the household."""

    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(default="week_plan_mon_thu", min_length=3, max_length=64)
    household_id: str = Field(default="default_household", min_length=2, max_length=64)
    days: list[DayMealPlan] = Field(..., min_length=1, max_length=7)
    notes: str = ""

    @field_validator("plan_id")
    @classmethod
    def _strip_plan_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("plan_id must not be blank.")
        return cleaned


class ValidationViolation(BaseModel):
    """Specific constraint violation discovered during plan self-evaluation."""

    model_config = ConfigDict(extra="forbid")

    rule_code: str
    severity: Literal["error", "warning"]
    day: str | None = None
    meal_slot: str | None = None
    detail: str
    suggested_fix: str


class PlanValidationReport(BaseModel):
    """Deterministic self-evaluation scorecard for a proposed weekly plan."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["valid", "invalid"]
    is_valid: bool
    plan_id: str
    self_eval_score: int = Field(..., ge=0, le=100)
    total_meals_checked: int
    total_snacks_checked: int
    avg_carbs_g_per_meal: float
    violations: list[ValidationViolation] = Field(default_factory=list)
    summary: str


class MealPlanApprovalResponse(BaseModel):
    """Result returned after the Human-in-the-Loop approval gate."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["approved", "rejected", "pending_confirmation"]
    approved: bool
    plan_id: str
    message: str
    next_step: str


class ShoppingListLineItem(BaseModel):
    """Consolidated metric shopping item with MXN estimate."""

    model_config = ConfigDict(extra="forbid")

    ingredient: str
    quantity: float = Field(..., gt=0)
    unit: MetricUnit
    channel: ShoppingChannelMX
    estimated_cost_mxn: float = Field(..., ge=0)
    price_confidence: Literal["catalog_mxn", "estimated_fallback"] = "catalog_mxn"
    used_in_meals: list[str] = Field(default_factory=list)


class ShoppingChannelGroup(BaseModel):
    """Shopping list items grouped under one Mexican retail channel."""

    model_config = ConfigDict(extra="forbid")

    channel: ShoppingChannelMX
    display_name: str
    recommended_stores: str
    item_count: int
    subtotal_mxn: float = Field(..., ge=0)
    items: list[ShoppingListLineItem]


class ConsolidatedShoppingList(BaseModel):
    """Complete metric shopping list grouped by Mexican store channels."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    plan_id: str
    household_servings_factor: float
    assumed_empty_fridge: bool
    pantry_exclusions_applied: list[str] = Field(default_factory=list)
    currency: Literal["MXN"] = "MXN"
    estimated_total_mxn: float = Field(..., ge=0)
    budget_target_mxn: float | None = None
    within_budget: bool | None = None
    channels: list[ShoppingChannelGroup]
    price_disclaimer: str = (
        "Estimated in MXN using 2026 average Mexican urban grocery reference prices "
        "(Mercado/Verduleria, Supermercado, and Club de Precios). Actual prices vary "
        "by city and season."
    )


class PreferenceUpdateResult(BaseModel):
    """Confirmation returned after persisting scrubbed household preferences."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    household_id: str
    added_favorites: list[str] = Field(default_factory=list)
    added_dislikes: list[str] = Field(default_factory=list)
    added_allergies: list[str] = Field(default_factory=list)
    weekly_budget_target_mxn: float | None = None
    pii_redacted: bool = False
    message: str
