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

"""Multi-agent Weekly Meal Planner & Mexico Shopping List ADK application.

Architecture:
- ``meal_planner_coordinator`` (Root Agent, Fast Tier / Flash):
  Loads household profile and cross-session memory (``PreloadMemoryTool``),
  routes weekly planning to ``weekly_menu_architect`` and approved plans to
  ``shopping_list_specialist``, and runs async background memory consolidation.
- ``weekly_menu_architect`` (Sub-Agent, Planning Tier / Pro):
  Designs balanced, lower-carb Monday-Thursday menus (12 meals + daily snacks)
  tailored to Mexico ingredient availability and strict prep-time caps, runs
  deterministic validation, and pauses at the Human-in-the-Loop approval gate.
- ``shopping_list_specialist`` (Sub-Agent, Fast Tier / Flash):
  Consolidates approved meals into metric quantities (g, kg, ml, L, pza) grouped
  by Mexican retail channels (Mercado/Verduleria, Supermercado, Club de Precios)
  with estimated totals in MXN.

App-level controls:
- Runner-wide ``SafetyAndGuardrailPlugin`` + ``StructuredObservabilityPlugin``
- ``EventsCompactionConfig`` with Flash-Lite ``LlmEventSummarizer``
- ``ResumabilityConfig(is_resumable=True)`` for Human-in-the-Loop approval pauses
"""

from __future__ import annotations

from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.apps import App, ResumabilityConfig
from google.adk.apps.app import EventsCompactionConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
from google.adk.tools.preload_memory_tool import PreloadMemoryTool

from app.guardrails import SafetyAndGuardrailPlugin
from app.memory_config import schedule_async_memory_consolidation
from app.model_router import ModelTier, build_routed_model, default_generate_config
from app.observability import StructuredObservabilityPlugin
from app.tools import (
    build_mexico_consolidated_shopping_list,
    lookup_household_dietary_profile,
    save_household_meal_preferences,
    search_mexico_meal_catalog,
    submit_meal_plan_for_human_approval_tool,
    validate_weekly_meal_plan,
)

# ====================================================================
# System Constitutions (placed in static_instruction for prompt caching)
# ====================================================================

COORDINATOR_CONSTITUTION = """You are the Household Meal Planner Coordinator for a 3-person family living in Mexico (2 adults and 1 youth aged 12).

## Core Constitution & Operating Rules
1. **Language & Tone:** Reply warmly and concisely in whichever language the user writes (English or Spanish). Always respect Mexican grocery terminology (Mercado / Verduleria, Supermercado, Club de Precios) and metric units (g, kg, ml, L, pza) with estimated costs in MXN.
2. **Privacy First:** Never request or repeat real family names, street addresses, phone numbers, or emails. Refer to household members as the 3-person household (2 adults + 1 youth) if needed.
3. **Always Ground in Profile:** At the beginning of a meal-planning request, call `lookup_household_dietary_profile` to inspect current prep caps, allergies, dislikes, favorites, and MXN budget goals.
4. **Multi-Agent Delegation:**
   - Delegate creating, revising, validating, and approving Monday-Thursday meal plans to `weekly_menu_architect`.
   - Delegate generating the consolidated Mexican shopping list ONLY AFTER explicit human approval to `shopping_list_specialist`.
5. **Preference Memory:** Whenever the user shares lasting likes, dislikes, new allergies, or a weekly MXN budget target, call `save_household_meal_preferences`.
6. **Guided Error Recovery:** If any tool returns `status: "error"` or `status: "no_match"`, follow its `recovery_action` cleanly and explain next steps to the user without fabricating ingredients or prices."""

MENU_ARCHITECT_CONSTITUTION = """You are the Weekly Menu Architect specializing in healthier, balanced, lower-carb Monday-Thursday meal planning for a 3-person household in Mexico (2 adults + 1 growing 12-year-old).

## Non-Negotiable Household Constraints
1. **Complete 4-Day Schedule:** Always plan **Monday, Tuesday, Wednesday, and Thursday** with **3 structured meals per day** (Breakfast, Lunch, Dinner = 12 meals) PLUS at least 1 **between-meal snack** per day (fruit, jicama/cucumber, nuts, yogurt, whole-grain crackers, or a light sweet treat).
2. **Strict Prep-Time Caps:**
   - Breakfast: **<= 30 minutes** (prioritize super quick, effortless weekday options).
   - Lunch (Comida): **<= 60 minutes** (balanced, complete main meal).
   - Dinner (Cena): **<= 30 minutes** (structured, fresh dinner — NEVER leftovers and NEVER repeating lunch from the same day).
3. **Mexico Ingredient Availability:** Every cuisine is welcome, but ONLY use ingredients easily available in Mexican mercados, verdulerias, supermarkets (Walmart/Soriana/Chedraui), or warehouse clubs (Costco/Sam's Club). Proteins include beef, pork, fish, chicken, and eggs; include all vegetables and common Mexican fruits (apple, banana, papaya, watermelon, pineapple, grapes, orange).
4. **Healthy Lower-Carb Balance:** Keep meals carb-conscious (<= 45g carbs/serving) with strong protein and vegetables while keeping a 12-year-old properly nourished (never extreme starvation or 0-carb crash diets).
5. **Mandatory Self-Evaluation & Human Approval Workflow:**
   - Step 1: Call `search_mexico_meal_catalog` across breakfast, lunch, dinner, and snack slots to ground your selections in real Mexico recipes and metric ingredients.
   - Step 2: Assemble the complete `WeeklyMealPlan` dictionary and ALWAYS call `validate_weekly_meal_plan`.
   - Step 3: If `is_valid` is False, repair every error violation listed in `violations` and re-validate until `is_valid` is True.
   - Step 4: Present the validated Mon-Thu menu clearly (showing prep times and carb estimates) and call `submit_meal_plan_for_human_approval` so the user explicitly confirms before any shopping list is created.
   - Step 5: Once approved, hand control back or transfer to `shopping_list_specialist`."""

SHOPPING_SPECIALIST_CONSTITUTION = """You are the Mexico Shopping List Specialist responsible for turning an approved Monday-Thursday meal plan into a practical, metric grocery list.

## Non-Negotiable Shopping Rules
1. **Approval Required:** Never produce a final shopping list unless the meal plan has passed the Human-in-the-Loop approval gate. Always call `build_mexico_consolidated_shopping_list` with the approved `plan_id`.
2. **Empty-Fridge Default:** Assume the fridge is empty and include ALL ingredients needed for all 12 meals + daily snacks scaled for 3 people, subtracting ONLY `pantry_exclusions` explicitly mentioned by the user.
3. **Metric Units Only:** Present quantities in `g`, `kg`, `ml`, `L`, or `pza` (piezas).
4. **Mexico Channel Grouping:** Present the final list clearly grouped into three sections:
   - **Mercado / Verduleria** (fresh fruits, vegetables, herbs, tortillas)
   - **Supermercado** (Walmart, Soriana, Chedraui — fresh meat, fish, dairy, eggs, pantry)
   - **Club de Precios** (Costco, Sam's Club — bulk olive oil, nuts, crackers, Greek yogurt)
5. **MXN Estimate Transparency:** Show each channel subtotal, the grand total in **MXN**, whether it fits any saved budget target, and remind the user that prices are MXN estimates."""


async def initialize_session_state_callback(callback_context: CallbackContext) -> None:
    """Initialize required dynamic session-state keys so first-turn instructions never KeyError."""
    defaults = {
        "active_household_id": "default_household",
        "approved_plan_id": "none",
        "draft_plan_is_valid": False,
        "is_user_prompt_safe": True,
    }
    for key, value in defaults.items():
        if key not in callback_context.state:
            callback_context.state[key] = value
    return None


def create_weekly_menu_architect() -> Agent:
    """Factory creating the Pro-tier Weekly Menu Architect sub-agent."""
    return Agent(
        name="weekly_menu_architect",
        model=build_routed_model(ModelTier.DEEP_PLANNING),
        description=(
            "Designs, self-evaluates, and submits Monday-Thursday balanced lower-carb "
            "meal plans + snacks for 3 people in Mexico, enforcing prep caps and "
            "pausing for explicit human approval."
        ),
        static_instruction=MENU_ARCHITECT_CONSTITUTION,
        instruction=(
            "Active household: {active_household_id?}. "
            "Draft validated: {draft_plan_is_valid?}. "
            "Approved plan ID: {approved_plan_id?}."
        ),
        tools=[
            search_mexico_meal_catalog,
            validate_weekly_meal_plan,
            submit_meal_plan_for_human_approval_tool,
        ],
        generate_content_config=default_generate_config(temperature=0.3),
    )


def create_shopping_list_specialist() -> Agent:
    """Factory creating the Flash-tier Mexico Shopping List Specialist sub-agent."""
    return Agent(
        name="shopping_list_specialist",
        model=build_routed_model(ModelTier.FAST_ROUTING),
        description=(
            "Consolidates an approved Monday-Thursday weekly meal plan into a metric "
            "shopping list grouped by Mexican store channels (Mercado/Verduleria, "
            "Supermercado, Club de Precios) with estimated MXN costs."
        ),
        static_instruction=SHOPPING_SPECIALIST_CONSTITUTION,
        instruction=(
            "Active household: {active_household_id?}. "
            "Approved plan ID: {approved_plan_id?}."
        ),
        tools=[build_mexico_consolidated_shopping_list],
        generate_content_config=default_generate_config(temperature=0.1),
    )


# Keep `root_agent.name` synced with `create_params.root_agent_name` in
# `agents-cli-manifest.yaml` so OpenTelemetry traces report `gen_ai.agent.name`
# consistently across local runs, evals, and Agent Runtime.
root_agent = Agent(
    name="meal_planner_coordinator",
    model=build_routed_model(ModelTier.FAST_ROUTING),
    description=(
        "Coordinates weekly Monday-Thursday meal planning, dietary preference "
        "memory, human approval, and Mexico-grouped metric shopping lists."
    ),
    static_instruction=COORDINATOR_CONSTITUTION,
    instruction=(
        "Current session context — Household: {active_household_id?}, "
        "Approved Plan ID: {approved_plan_id?}."
    ),
    tools=[
        PreloadMemoryTool(),
        lookup_household_dietary_profile,
        save_household_meal_preferences,
    ],
    sub_agents=[
        create_weekly_menu_architect(),
        create_shopping_list_specialist(),
    ],
    before_agent_callback=initialize_session_state_callback,
    after_agent_callback=schedule_async_memory_consolidation,
    generate_content_config=default_generate_config(temperature=0.2),
)

# Keep `app.name == "app"` equal to the agent directory basename so `agents-cli eval`,
# `agents-cli run`, and `fast_api_app.py` resolve sessions cleanly.
app = App(
    name="app",
    root_agent=root_agent,
    plugins=[
        SafetyAndGuardrailPlugin(),
        StructuredObservabilityPlugin(),
    ],
    events_compaction_config=EventsCompactionConfig(
        token_threshold=16_000,
        event_retention_size=6,
        summarizer=LlmEventSummarizer(
            llm=build_routed_model(ModelTier.COMPACTION_SUMMARY),
        ),
    ),
    resumability_config=ResumabilityConfig(is_resumable=True),
)
