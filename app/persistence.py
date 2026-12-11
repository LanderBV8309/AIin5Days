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

"""Persistent SQLite storage for household dietary profiles and approved plans.

All persisted text passes through ``PiiScrubber`` before writing so personal
identifiers never land on disk. Uses synthetic member labels (``adult_1``,
``adult_2``, ``youth_1``) by default for public-repository safety.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from app.pii import get_pii_scrubber
from app.schemas import (
    DayOfWeek,
    HouseholdMember,
    HouseholdProfileResponse,
    PrepTimeCaps,
)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = _PROJECT_ROOT / ".data" / "household_state.db"


def default_household_profile(household_id: str = "default_household") -> HouseholdProfileResponse:
    """Build the default synthetic 3-person Mexico household profile."""
    members = [
        HouseholdMember(
            member_id="adult_1",
            role="adult",
            age_years=43,
            portion_multiplier=1.0,
            nutrition_note="Healthier complete meals with controlled lower carbs.",
        ),
        HouseholdMember(
            member_id="adult_2",
            role="adult",
            age_years=43,
            portion_multiplier=1.0,
            nutrition_note="Healthier complete meals with controlled lower carbs.",
        ),
        HouseholdMember(
            member_id="youth_1",
            role="youth",
            age_years=12,
            portion_multiplier=0.85,
            nutrition_note=(
                "Growing youth: balanced protein, vegetables, fruit, and healthy "
                "between-meal snacks (avoid extreme carb restriction)."
            ),
        ),
    ]
    return HouseholdProfileResponse(
        household_id=household_id,
        location_country="Mexico",
        currency="MXN",
        unit_system="metric",
        planning_days=[
            DayOfWeek.MONDAY,
            DayOfWeek.TUESDAY,
            DayOfWeek.WEDNESDAY,
            DayOfWeek.THURSDAY,
        ],
        assume_empty_fridge=True,
        allow_dinner_leftovers=False,
        dietary_goals=[
            "Eat healthier, balanced complete meals",
            "Control and reduce refined carbs where possible while keeping a 12-year-old well fueled",
            "Prioritize quick-to-prepare weekday meals (breakfast <=30m, lunch <=60m, dinner <=30m)",
            "Structured fresh dinners Monday-Thursday (never leftover repeats)",
            "Include healthy between-meal snacks and occasional light treats",
            "Use everyday Mexico-available ingredients across any cuisine",
        ],
        allergies=[],
        disliked_ingredients=[],
        favorite_meals=[],
        weekly_budget_target_mxn=None,
        prep_time_caps=PrepTimeCaps(
            breakfast_max_minutes=30,
            lunch_max_minutes=60,
            dinner_max_minutes=30,
        ),
        members=members,
        total_serving_factor=round(sum(m.portion_multiplier for m in members), 2),
    )


class HouseholdPreferenceStore:
    """SQLite-backed store persisting household profiles and approved meal plans."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        resolved = db_path or os.environ.get("HOUSEHOLD_DB_PATH") or DEFAULT_DB_PATH
        self._db_path = Path(resolved)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS household_profiles (
                    household_id TEXT PRIMARY KEY,
                    profile_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS approved_meal_plans (
                    plan_id TEXT PRIMARY KEY,
                    household_id TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    approved_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def get_profile(self, household_id: str) -> HouseholdProfileResponse | None:
        """Load a persisted profile or seed default_household on first read."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT profile_json FROM household_profiles WHERE household_id = ?",
                (household_id,),
            ).fetchone()

        if row is not None:
            return HouseholdProfileResponse.model_validate_json(row["profile_json"])

        if household_id == "default_household":
            profile = default_household_profile(household_id)
            self.save_profile(profile)
            return profile
        return None

    def save_profile(self, profile: HouseholdProfileResponse) -> bool:
        """Persist a household profile after scrubbing PII from free-text fields.

        Returns True if any PII was detected and redacted before storage.
        """
        scrubber = get_pii_scrubber()
        raw_dict = profile.model_dump(mode="json")
        scrubbed_dict = scrubber.scrub_object(raw_dict)
        pii_redacted = scrubbed_dict != raw_dict
        validated = HouseholdProfileResponse.model_validate(scrubbed_dict)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO household_profiles (household_id, profile_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(household_id) DO UPDATE SET
                    profile_json = excluded.profile_json,
                    updated_at = excluded.updated_at
                """,
                (
                    validated.household_id,
                    validated.model_dump_json(),
                    datetime.now(UTC).isoformat(),
                ),
            )
            conn.commit()
        return pii_redacted

    def save_approved_plan(
        self,
        *,
        plan_id: str,
        household_id: str,
        plan_payload: dict,
    ) -> None:
        """Persist an approved weekly plan (PII-scrubbed) for history and shopping."""
        scrubbed = get_pii_scrubber().scrub_object(plan_payload)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approved_meal_plans (plan_id, household_id, plan_json, approved_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(plan_id) DO UPDATE SET
                    plan_json = excluded.plan_json,
                    approved_at = excluded.approved_at
                """,
                (
                    plan_id,
                    household_id,
                    json.dumps(scrubbed, ensure_ascii=False),
                    datetime.now(UTC).isoformat(),
                ),
            )
            conn.commit()

    def get_approved_plan(self, plan_id: str) -> dict | None:
        """Retrieve a previously approved meal plan by ID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT plan_json FROM approved_meal_plans WHERE plan_id = ?",
                (plan_id,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["plan_json"])


_STORE_OVERRIDE: HouseholdPreferenceStore | None = None


def set_preference_store(store: HouseholdPreferenceStore | None) -> None:
    """Override the process-wide HouseholdPreferenceStore (used in tests)."""
    global _STORE_OVERRIDE
    _STORE_OVERRIDE = store


def get_preference_store() -> HouseholdPreferenceStore:
    """Return the active HouseholdPreferenceStore."""
    if _STORE_OVERRIDE is not None:
        return _STORE_OVERRIDE
    return HouseholdPreferenceStore()
