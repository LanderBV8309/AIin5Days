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

"""Curated synthetic catalog of Mexico-available lower-carb meals, snacks, and MXN prices.

All ingredients are readily found in Mexican markets (mercados / verdulerias),
supermarkets (Walmart, Soriana, Chedraui), and warehouse clubs (Costco, Sam's Club).
No personal or Google-internal data is included.
"""

from __future__ import annotations

from app.schemas import (
    IngredientItem,
    MealCatalogEntry,
    MealSlot,
    MetricUnit,
    ProteinCategory,
    ShoppingChannelMX,
)

# Ingredients uncommon or expensive in standard Mexican grocery channels;
# used by the deterministic validator to catch non-local substitutions.
HARD_TO_FIND_IN_MEXICO: frozenset[str] = frozenset(
    {
        "rutabaga",
        "parsnip",
        "rhubarb",
        "caviar",
        "truffle oil",
        "saffron threads",
        "elk",
        "venison",
        "gooseberry",
        "huckleberry",
        "clotted cream",
        "marmite",
        "vegemite",
        "fresh lingonberry",
        "kohlrabi",
    }
)

# Channel display metadata tailored to Mexico grocery shopping habits.
CHANNEL_METADATA: dict[ShoppingChannelMX, tuple[str, str]] = {
    ShoppingChannelMX.MERCADO_VERDULERIA: (
        "Mercado / Verduleria",
        "Local mercado, tianguis, or neighborhood verduleria (fresh produce, herbs, tortillas)",
    ),
    ShoppingChannelMX.SUPERMERCADO: (
        "Supermercado",
        "Walmart, Soriana, Chedraui, or HEB (fresh meat, fish, dairy, pantry staples)",
    ),
    ShoppingChannelMX.CLUB_DE_PRECIOS: (
        "Club de Precios",
        "Costco or Sam's Club (bulk olive oil, nuts, crackers, Greek yogurt, multi-packs)",
    ),
}

# Synthetic 2026 Mexico reference prices: (mxn_per_base_unit, base_unit)
# Base units are 'g', 'ml', or 'pza' so conversion is deterministic and metric.
MXN_PRICE_CATALOG: dict[str, tuple[float, MetricUnit]] = {
    # Mercado / Verduleria (fresh produce & local basics)
    "avocado": (0.09, MetricUnit.GRAMS),  # ~90 MXN/kg
    "tomato": (0.042, MetricUnit.GRAMS),  # ~42 MXN/kg
    "cherry tomato": (0.08, MetricUnit.GRAMS),
    "onion": (0.036, MetricUnit.GRAMS),  # ~36 MXN/kg
    "red onion": (0.042, MetricUnit.GRAMS),
    "garlic": (0.14, MetricUnit.GRAMS),
    "spinach": (0.09, MetricUnit.GRAMS),
    "broccoli": (0.055, MetricUnit.GRAMS),
    "zucchini": (0.04, MetricUnit.GRAMS),  # calabacita
    "bell pepper": (0.075, MetricUnit.GRAMS),
    "nopales": (0.045, MetricUnit.GRAMS),
    "green beans": (0.06, MetricUnit.GRAMS),  # ejotes
    "cauliflower": (0.048, MetricUnit.GRAMS),
    "cucumber": (0.032, MetricUnit.GRAMS),
    "jicama": (0.035, MetricUnit.GRAMS),
    "carrot": (0.028, MetricUnit.GRAMS),
    "mushrooms": (0.11, MetricUnit.GRAMS),
    "lettuce": (0.04, MetricUnit.GRAMS),
    "cilantro": (0.15, MetricUnit.GRAMS),
    "lime": (0.045, MetricUnit.GRAMS),
    "serrano chile": (0.08, MetricUnit.GRAMS),
    "poblano pepper": (0.065, MetricUnit.GRAMS),
    "tomatillo": (0.048, MetricUnit.GRAMS),
    "cabbage": (0.025, MetricUnit.GRAMS),
    "celery": (0.04, MetricUnit.GRAMS),
    "apple": (0.058, MetricUnit.GRAMS),
    "banana": (0.032, MetricUnit.GRAMS),
    "papaya": (0.038, MetricUnit.GRAMS),
    "watermelon": (0.022, MetricUnit.GRAMS),
    "pineapple": (0.035, MetricUnit.GRAMS),
    "grapes": (0.095, MetricUnit.GRAMS),
    "orange": (0.034, MetricUnit.GRAMS),
    "corn tortilla": (0.026, MetricUnit.GRAMS),  # ~26 MXN/kg
    # Supermercado (fresh proteins, eggs, dairy, condiments)
    "chicken breast": (0.175, MetricUnit.GRAMS),  # ~175 MXN/kg
    "chicken thigh": (0.125, MetricUnit.GRAMS),
    "lean beef steak": (0.245, MetricUnit.GRAMS),  # bistec / arrachera / sirloin
    "lean ground beef": (0.215, MetricUnit.GRAMS),
    "pork loin": (0.155, MetricUnit.GRAMS),  # lomo de cerdo
    "pork tenderloin": (0.165, MetricUnit.GRAMS),
    "tilapia fillet": (0.165, MetricUnit.GRAMS),
    "white fish fillet": (0.195, MetricUnit.GRAMS),  # robalo / huachinango / basa
    "salmon fillet": (0.36, MetricUnit.GRAMS),
    "canned tuna in water": (0.19, MetricUnit.GRAMS),
    "eggs": (4.5, MetricUnit.PIECES),  # ~54 MXN/dozen
    "panela cheese": (0.185, MetricUnit.GRAMS),
    "oaxaca cheese": (0.21, MetricUnit.GRAMS),
    "cottage cheese": (0.145, MetricUnit.GRAMS),
    "turkey ham": (0.21, MetricUnit.GRAMS),
    "black beans": (0.052, MetricUnit.GRAMS),
    "low-sodium soy sauce": (0.12, MetricUnit.MILLILITERS),
    "tomato puree": (0.055, MetricUnit.MILLILITERS),
    "chicken broth": (0.035, MetricUnit.MILLILITERS),
    "whole wheat pita": (6.0, MetricUnit.PIECES),
    "chia seeds": (0.19, MetricUnit.GRAMS),
    "tajin seasoning": (0.22, MetricUnit.GRAMS),
    "mustard": (0.08, MetricUnit.MILLILITERS),
    "sesame oil": (0.28, MetricUnit.MILLILITERS),
    # Club de Precios (bulk/multi-pack pantry, healthy fats, snacks)
    "extra virgin olive oil": (0.24, MetricUnit.MILLILITERS),
    "greek yogurt plain": (0.115, MetricUnit.GRAMS),
    "mixed almonds and walnuts": (0.29, MetricUnit.GRAMS),
    "peanut butter natural": (0.17, MetricUnit.GRAMS),
    "whole grain crackers": (0.14, MetricUnit.GRAMS),
    "dark chocolate 70 percent": (0.38, MetricUnit.GRAMS),
    "rolled oats": (0.055, MetricUnit.GRAMS),
    "almond milk unsweetened": (0.042, MetricUnit.MILLILITERS),
    "quinoa": (0.135, MetricUnit.GRAMS),
    "brown rice": (0.055, MetricUnit.GRAMS),
}

# Fallback MXN unit prices if the model introduces a valid Mexico ingredient
# outside the curated lookup table.
FALLBACK_UNIT_PRICES_MXN: dict[MetricUnit, float] = {
    MetricUnit.GRAMS: 0.085,
    MetricUnit.KILOGRAMS: 85.0,
    MetricUnit.MILLILITERS: 0.075,
    MetricUnit.LITERS: 75.0,
    MetricUnit.PIECES: 12.0,
}


def _ing(
    name: str,
    quantity: float,
    unit: MetricUnit,
    channel: ShoppingChannelMX,
    notes: str = "",
) -> IngredientItem:
    return IngredientItem(
        name=name,
        quantity=quantity,
        unit=unit,
        channel=channel,
        notes=notes,
    )


M = ShoppingChannelMX.MERCADO_VERDULERIA
S = ShoppingChannelMX.SUPERMERCADO
C = ShoppingChannelMX.CLUB_DE_PRECIOS


MEAL_CATALOG: list[MealCatalogEntry] = [
    # ============================
    # BREAKFASTS (all <= 30 min, quick & lower-carb)
    # ============================
    MealCatalogEntry(
        meal_id="bf_huevos_espinaca_panela",
        name="Scrambled Eggs with Spinach, Tomato, and Panela Cheese",
        slot=MealSlot.BREAKFAST,
        cuisine="Mexican",
        protein=ProteinCategory.EGGS,
        prep_minutes=15,
        estimated_carbs_g_per_serving=12,
        estimated_protein_g_per_serving=24,
        description=(
            "Fast Mexican weekday breakfast: fluffy scrambled eggs with fresh spinach, "
            "diced tomato, grilled panela cubes, avocado slices, and 1 warm corn tortilla."
        ),
        ingredients_per_serving=[
            _ing("eggs", 2, MetricUnit.PIECES, S),
            _ing("spinach", 45, MetricUnit.GRAMS, M),
            _ing("tomato", 60, MetricUnit.GRAMS, M),
            _ing("panela cheese", 45, MetricUnit.GRAMS, S),
            _ing("avocado", 45, MetricUnit.GRAMS, M),
            _ing("corn tortilla", 30, MetricUnit.GRAMS, M, "1 small tortilla"),
            _ing("extra virgin olive oil", 5, MetricUnit.MILLILITERS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="bf_yogurt_griego_fruta_nueces",
        name="Greek Yogurt Bowl with Papaya, Apple, Chia, and Almonds",
        slot=MealSlot.BREAKFAST,
        cuisine="International",
        protein=ProteinCategory.DAIRY_OR_PLANT,
        prep_minutes=10,
        estimated_carbs_g_per_serving=24,
        estimated_protein_g_per_serving=20,
        description=(
            "No-cook 10-minute breakfast: high-protein plain Greek yogurt topped with "
            "fresh Mexican papaya, diced apple, chia seeds, and crunchy almonds/walnuts."
        ),
        ingredients_per_serving=[
            _ing("greek yogurt plain", 180, MetricUnit.GRAMS, C),
            _ing("papaya", 100, MetricUnit.GRAMS, M),
            _ing("apple", 60, MetricUnit.GRAMS, M),
            _ing("mixed almonds and walnuts", 20, MetricUnit.GRAMS, C),
            _ing("chia seeds", 10, MetricUnit.GRAMS, S),
        ],
    ),
    MealCatalogEntry(
        meal_id="bf_omelette_champinones_jamon",
        name="Turkey Ham, Mushroom, and Oaxaca Cheese Omelette",
        slot=MealSlot.BREAKFAST,
        cuisine="Mexican-International",
        protein=ProteinCategory.EGGS,
        prep_minutes=18,
        estimated_carbs_g_per_serving=10,
        estimated_protein_g_per_serving=28,
        description=(
            "Protein-rich omelette stuffed with sauteed mushrooms, lean turkey ham, "
            "and light Oaxaca cheese, served with fresh cucumber and avocado."
        ),
        ingredients_per_serving=[
            _ing("eggs", 2, MetricUnit.PIECES, S),
            _ing("turkey ham", 50, MetricUnit.GRAMS, S),
            _ing("mushrooms", 60, MetricUnit.GRAMS, M),
            _ing("oaxaca cheese", 30, MetricUnit.GRAMS, S),
            _ing("avocado", 40, MetricUnit.GRAMS, M),
            _ing("cucumber", 60, MetricUnit.GRAMS, M),
            _ing("extra virgin olive oil", 5, MetricUnit.MILLILITERS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="bf_machaca_huevo_nopales",
        name="Quick Huevos a la Mexicana with Nopales and Side Orange",
        slot=MealSlot.BREAKFAST,
        cuisine="Mexican",
        protein=ProteinCategory.EGGS,
        prep_minutes=20,
        estimated_carbs_g_per_serving=18,
        estimated_protein_g_per_serving=21,
        description=(
            "Classic huevos a la mexicana with tender diced nopales, onion, tomato, "
            "mild cilantro, 1 corn tortilla, and fresh orange wedges."
        ),
        ingredients_per_serving=[
            _ing("eggs", 2, MetricUnit.PIECES, S),
            _ing("nopales", 70, MetricUnit.GRAMS, M),
            _ing("tomato", 60, MetricUnit.GRAMS, M),
            _ing("onion", 25, MetricUnit.GRAMS, M),
            _ing("cilantro", 5, MetricUnit.GRAMS, M),
            _ing("corn tortilla", 30, MetricUnit.GRAMS, M),
            _ing("orange", 100, MetricUnit.GRAMS, M),
            _ing("extra virgin olive oil", 5, MetricUnit.MILLILITERS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="bf_cottage_fruta_huevo_duro",
        name="Cottage Cheese, Hard-Boiled Eggs, and Pineapple Plate",
        slot=MealSlot.BREAKFAST,
        cuisine="International",
        protein=ProteinCategory.EGGS,
        prep_minutes=15,
        estimated_carbs_g_per_serving=20,
        estimated_protein_g_per_serving=25,
        description=(
            "Light and balanced plate pairing cottage cheese, two hard-boiled eggs, "
            "fresh pineapple chunks, and a spoonful of nuts."
        ),
        ingredients_per_serving=[
            _ing("eggs", 2, MetricUnit.PIECES, S),
            _ing("cottage cheese", 100, MetricUnit.GRAMS, S),
            _ing("pineapple", 100, MetricUnit.GRAMS, M),
            _ing("mixed almonds and walnuts", 15, MetricUnit.GRAMS, C),
        ],
    ),
    # ============================
    # LUNCHES / COMIDA (all <= 60 min, complete Mexican & global mains)
    # ============================
    MealCatalogEntry(
        meal_id="ln_pollo_salsa_verde_calabacita",
        name="Chicken Breast in Salsa Verde with Zucchini and Black Beans",
        slot=MealSlot.LUNCH,
        cuisine="Mexican",
        protein=ProteinCategory.CHICKEN,
        prep_minutes=40,
        estimated_carbs_g_per_serving=22,
        estimated_protein_g_per_serving=38,
        description=(
            "Complete Mexican comida: seared chicken breast simmered in fresh tomatillo "
            "salsa verde with calabacitas, a light side of black beans, and avocado."
        ),
        ingredients_per_serving=[
            _ing("chicken breast", 160, MetricUnit.GRAMS, S),
            _ing("tomatillo", 120, MetricUnit.GRAMS, M),
            _ing("zucchini", 110, MetricUnit.GRAMS, M),
            _ing("onion", 30, MetricUnit.GRAMS, M),
            _ing("garlic", 5, MetricUnit.GRAMS, M),
            _ing("cilantro", 8, MetricUnit.GRAMS, M),
            _ing("black beans", 50, MetricUnit.GRAMS, S, "cooked portion"),
            _ing("avocado", 45, MetricUnit.GRAMS, M),
            _ing("extra virgin olive oil", 8, MetricUnit.MILLILITERS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="ln_bistec_brocoli_wok",
        name="Beef and Broccoli Ginger-Soy Stir-Fry over Cauliflower Rice",
        slot=MealSlot.LUNCH,
        cuisine="Asian-Fusion",
        protein=ProteinCategory.BEEF,
        prep_minutes=35,
        estimated_carbs_g_per_serving=16,
        estimated_protein_g_per_serving=36,
        description=(
            "Fast skillet stir-fry with tender lean beef strips, crisp broccoli, bell "
            "pepper, carrots, and low-sodium soy sauce over seasoned cauliflower rice."
        ),
        ingredients_per_serving=[
            _ing("lean beef steak", 160, MetricUnit.GRAMS, S),
            _ing("broccoli", 120, MetricUnit.GRAMS, M),
            _ing("bell pepper", 70, MetricUnit.GRAMS, M),
            _ing("cauliflower", 130, MetricUnit.GRAMS, M),
            _ing("carrot", 40, MetricUnit.GRAMS, M),
            _ing("garlic", 5, MetricUnit.GRAMS, M),
            _ing("low-sodium soy sauce", 15, MetricUnit.MILLILITERS, S),
            _ing("sesame oil", 5, MetricUnit.MILLILITERS, S),
        ],
    ),
    MealCatalogEntry(
        meal_id="ln_lomo_cerdo_ejotes_ensalada",
        name="Garlic-Herb Pork Loin Medallions with Green Beans and Quinoa",
        slot=MealSlot.LUNCH,
        cuisine="Mediterranean",
        protein=ProteinCategory.PORK,
        prep_minutes=45,
        estimated_carbs_g_per_serving=24,
        estimated_protein_g_per_serving=36,
        description=(
            "Juicy pan-seared pork loin medallions served with sauteed ejotes, cherry "
            "tomatoes, fresh lime, and a controlled portion of fluffy quinoa."
        ),
        ingredients_per_serving=[
            _ing("pork loin", 160, MetricUnit.GRAMS, S),
            _ing("green beans", 110, MetricUnit.GRAMS, M),
            _ing("cherry tomato", 70, MetricUnit.GRAMS, M),
            _ing("quinoa", 35, MetricUnit.GRAMS, C, "dry weight"),
            _ing("garlic", 5, MetricUnit.GRAMS, M),
            _ing("lime", 25, MetricUnit.GRAMS, M),
            _ing("extra virgin olive oil", 10, MetricUnit.MILLILITERS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="ln_pescado_veracruzana_ligero",
        name="Veracruz-Style White Fish Fillet with Roasted Vegetables",
        slot=MealSlot.LUNCH,
        cuisine="Mexican",
        protein=ProteinCategory.FISH,
        prep_minutes=40,
        estimated_carbs_g_per_serving=18,
        estimated_protein_g_per_serving=34,
        description=(
            "Flaky white fish baked in a bright tomato, onion, bell pepper, and lime "
            "sauce alongside roasted zucchini and a crisp green salad."
        ),
        ingredients_per_serving=[
            _ing("white fish fillet", 170, MetricUnit.GRAMS, S),
            _ing("tomato", 120, MetricUnit.GRAMS, M),
            _ing("bell pepper", 70, MetricUnit.GRAMS, M),
            _ing("onion", 35, MetricUnit.GRAMS, M),
            _ing("zucchini", 100, MetricUnit.GRAMS, M),
            _ing("lettuce", 60, MetricUnit.GRAMS, M),
            _ing("lime", 30, MetricUnit.GRAMS, M),
            _ing("extra virgin olive oil", 10, MetricUnit.MILLILITERS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="ln_albondigas_caldo_verduras",
        name="Lean Beef Albondigas Soup with Zucchini and Carrots",
        slot=MealSlot.LUNCH,
        cuisine="Mexican",
        protein=ProteinCategory.BEEF,
        prep_minutes=50,
        estimated_carbs_g_per_serving=20,
        estimated_protein_g_per_serving=34,
        description=(
            "Comforting family-favorite Mexican albondigas simmered in light tomato "
            "broth loaded with calabacita, carrots, and celery—kid-friendly and low-carb."
        ),
        ingredients_per_serving=[
            _ing("lean ground beef", 150, MetricUnit.GRAMS, S),
            _ing("tomato puree", 100, MetricUnit.MILLILITERS, S),
            _ing("chicken broth", 200, MetricUnit.MILLILITERS, S),
            _ing("zucchini", 100, MetricUnit.GRAMS, M),
            _ing("carrot", 60, MetricUnit.GRAMS, M),
            _ing("celery", 40, MetricUnit.GRAMS, M),
            _ing("onion", 30, MetricUnit.GRAMS, M),
            _ing("cilantro", 6, MetricUnit.GRAMS, M),
            _ing("brown rice", 15, MetricUnit.GRAMS, C, "binder inside meatballs"),
        ],
    ),
    MealCatalogEntry(
        meal_id="ln_fajitas_pollo_pimientos",
        name="Sizzling Chicken Fajitas with Bell Peppers and Avocado",
        slot=MealSlot.LUNCH,
        cuisine="Mexican",
        protein=ProteinCategory.CHICKEN,
        prep_minutes=35,
        estimated_carbs_g_per_serving=22,
        estimated_protein_g_per_serving=37,
        description=(
            "Colorful chicken strips seared with bell peppers, red onion, and lime, "
            "served with avocado slices and 2 corn tortillas."
        ),
        ingredients_per_serving=[
            _ing("chicken breast", 160, MetricUnit.GRAMS, S),
            _ing("bell pepper", 100, MetricUnit.GRAMS, M),
            _ing("red onion", 45, MetricUnit.GRAMS, M),
            _ing("avocado", 50, MetricUnit.GRAMS, M),
            _ing("corn tortilla", 60, MetricUnit.GRAMS, M, "2 tortillas"),
            _ing("lime", 30, MetricUnit.GRAMS, M),
            _ing("extra virgin olive oil", 8, MetricUnit.MILLILITERS, C),
        ],
    ),
    # ============================
    # DINNERS / CENA (all <= 30 min, structured & fresh — NEVER leftovers!)
    # ============================
    MealCatalogEntry(
        meal_id="dn_tacos_lechuga_atun_aguacate",
        name="Fresh Tuna, Avocado, and Cucumber Lettuce Wraps",
        slot=MealSlot.DINNER,
        cuisine="Mexican-Light",
        protein=ProteinCategory.FISH,
        prep_minutes=15,
        estimated_carbs_g_per_serving=11,
        estimated_protein_g_per_serving=28,
        description=(
            "Crisp, structured 15-minute dinner: lime-dressed tuna salad with diced "
            "tomato, avocado, red onion, and Greek yogurt tucked into crisp lettuce cups."
        ),
        ingredients_per_serving=[
            _ing("canned tuna in water", 120, MetricUnit.GRAMS, S),
            _ing("lettuce", 90, MetricUnit.GRAMS, M),
            _ing("avocado", 50, MetricUnit.GRAMS, M),
            _ing("tomato", 60, MetricUnit.GRAMS, M),
            _ing("cucumber", 60, MetricUnit.GRAMS, M),
            _ing("red onion", 20, MetricUnit.GRAMS, M),
            _ing("greek yogurt plain", 30, MetricUnit.GRAMS, C, "creamy dressing"),
            _ing("lime", 25, MetricUnit.GRAMS, M),
        ],
    ),
    MealCatalogEntry(
        meal_id="dn_quesadillas_panela_pollo_nopales",
        name="Grilled Chicken, Panela Cheese, and Nopales Soft Tacos",
        slot=MealSlot.DINNER,
        cuisine="Mexican",
        protein=ProteinCategory.CHICKEN,
        prep_minutes=25,
        estimated_carbs_g_per_serving=20,
        estimated_protein_g_per_serving=33,
        description=(
            "Structured warm dinner: quick pan-grilled chicken strips with melted "
            "panela, seared nopales, pico de gallo, and 2 light corn tortillas."
        ),
        ingredients_per_serving=[
            _ing("chicken breast", 130, MetricUnit.GRAMS, S),
            _ing("panela cheese", 45, MetricUnit.GRAMS, S),
            _ing("nopales", 80, MetricUnit.GRAMS, M),
            _ing("tomato", 60, MetricUnit.GRAMS, M),
            _ing("corn tortilla", 60, MetricUnit.GRAMS, M, "2 tortillas"),
            _ing("cilantro", 6, MetricUnit.GRAMS, M),
            _ing("extra virgin olive oil", 5, MetricUnit.MILLILITERS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="dn_tilapia_plancha_ensalada_col",
        name="Pan-Seared Tilapia with Crunchy Lime Cabbage Slaw",
        slot=MealSlot.DINNER,
        cuisine="Coastal Mexican",
        protein=ProteinCategory.FISH,
        prep_minutes=20,
        estimated_carbs_g_per_serving=12,
        estimated_protein_g_per_serving=31,
        description=(
            "Light 20-minute dinner: garlic-lime tilapia fillet seared in a skillet "
            "paired with crunchy shredded cabbage, carrot, avocado, and cilantro slaw."
        ),
        ingredients_per_serving=[
            _ing("tilapia fillet", 150, MetricUnit.GRAMS, S),
            _ing("cabbage", 90, MetricUnit.GRAMS, M),
            _ing("carrot", 40, MetricUnit.GRAMS, M),
            _ing("avocado", 45, MetricUnit.GRAMS, M),
            _ing("cilantro", 6, MetricUnit.GRAMS, M),
            _ing("lime", 30, MetricUnit.GRAMS, M),
            _ing("garlic", 4, MetricUnit.GRAMS, M),
            _ing("extra virgin olive oil", 8, MetricUnit.MILLILITERS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="dn_cerdo_salteado_calabacita_champinones",
        name="Quick Pork Tenderloin Skillet with Mushrooms and Zucchini",
        slot=MealSlot.DINNER,
        cuisine="International",
        protein=ProteinCategory.PORK,
        prep_minutes=25,
        estimated_carbs_g_per_serving=10,
        estimated_protein_g_per_serving=32,
        description=(
            "Fast one-pan dinner: thinly sliced pork tenderloin flash-seared with "
            "mushrooms, calabacitas, garlic, and mustard-lime glaze."
        ),
        ingredients_per_serving=[
            _ing("pork tenderloin", 140, MetricUnit.GRAMS, S),
            _ing("mushrooms", 80, MetricUnit.GRAMS, M),
            _ing("zucchini", 100, MetricUnit.GRAMS, M),
            _ing("garlic", 4, MetricUnit.GRAMS, M),
            _ing("mustard", 10, MetricUnit.MILLILITERS, S),
            _ing("lime", 20, MetricUnit.GRAMS, M),
            _ing("extra virgin olive oil", 8, MetricUnit.MILLILITERS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="dn_alambre_res_ligero",
        name="Quick Lean Beef Alambre with Bell Peppers and Oaxaca Cheese",
        slot=MealSlot.DINNER,
        cuisine="Mexican",
        protein=ProteinCategory.BEEF,
        prep_minutes=25,
        estimated_carbs_g_per_serving=14,
        estimated_protein_g_per_serving=34,
        description=(
            "Family-favorite structured dinner ready in 25 minutes: diced lean beef "
            "seared with bell pepper, onion, light melted Oaxaca cheese, and side salad."
        ),
        ingredients_per_serving=[
            _ing("lean beef steak", 140, MetricUnit.GRAMS, S),
            _ing("bell pepper", 80, MetricUnit.GRAMS, M),
            _ing("onion", 35, MetricUnit.GRAMS, M),
            _ing("oaxaca cheese", 35, MetricUnit.GRAMS, S),
            _ing("lettuce", 60, MetricUnit.GRAMS, M),
            _ing("extra virgin olive oil", 6, MetricUnit.MILLILITERS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="dn_pita_mediterranea_pollo",
        name="Warm Whole-Wheat Pita Pocket with Grilled Chicken and Cucumber",
        slot=MealSlot.DINNER,
        cuisine="Mediterranean",
        protein=ProteinCategory.CHICKEN,
        prep_minutes=20,
        estimated_carbs_g_per_serving=26,
        estimated_protein_g_per_serving=32,
        description=(
            "Kid-approved 20-minute dinner: seared chicken strips with Greek yogurt "
            "herb sauce, crisp cucumber, spinach, and cherry tomatoes in whole-wheat pita."
        ),
        ingredients_per_serving=[
            _ing("chicken breast", 130, MetricUnit.GRAMS, S),
            _ing("whole wheat pita", 1, MetricUnit.PIECES, S),
            _ing("cucumber", 60, MetricUnit.GRAMS, M),
            _ing("spinach", 35, MetricUnit.GRAMS, M),
            _ing("cherry tomato", 50, MetricUnit.GRAMS, M),
            _ing("greek yogurt plain", 35, MetricUnit.GRAMS, C),
            _ing("extra virgin olive oil", 5, MetricUnit.MILLILITERS, C),
        ],
    ),
    # ============================
    # BETWEEN-MEAL SNACKS (healthy + light treats, Mexico-friendly)
    # ============================
    MealCatalogEntry(
        meal_id="sn_jicama_pepino_tajin",
        name="Jicama and Cucumber Sticks with Lime and Tajin",
        slot=MealSlot.SNACK,
        cuisine="Mexican",
        protein=ProteinCategory.DAIRY_OR_PLANT,
        prep_minutes=5,
        estimated_carbs_g_per_serving=10,
        estimated_protein_g_per_serving=2,
        description="Classic refreshing Mexican afternoon snack with lime and Tajin.",
        ingredients_per_serving=[
            _ing("jicama", 80, MetricUnit.GRAMS, M),
            _ing("cucumber", 80, MetricUnit.GRAMS, M),
            _ing("lime", 20, MetricUnit.GRAMS, M),
            _ing("tajin seasoning", 3, MetricUnit.GRAMS, S),
        ],
    ),
    MealCatalogEntry(
        meal_id="sn_manzana_crema_cacahuate",
        name="Apple Slices with Natural Peanut Butter",
        slot=MealSlot.SNACK,
        cuisine="International",
        protein=ProteinCategory.DAIRY_OR_PLANT,
        prep_minutes=5,
        estimated_carbs_g_per_serving=18,
        estimated_protein_g_per_serving=5,
        description="Crunchy sweet-savory snack loved by both adults and 12-year-olds.",
        ingredients_per_serving=[
            _ing("apple", 120, MetricUnit.GRAMS, M),
            _ing("peanut butter natural", 20, MetricUnit.GRAMS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="sn_galletas_panela_uvas",
        name="Whole-Grain Crackers with Panela Cheese and Grapes",
        slot=MealSlot.SNACK,
        cuisine="Mexican-International",
        protein=ProteinCategory.DAIRY_OR_PLANT,
        prep_minutes=5,
        estimated_carbs_g_per_serving=20,
        estimated_protein_g_per_serving=8,
        description="Balanced between-meal snack combining whole-grain crackers, panela, and grapes.",
        ingredients_per_serving=[
            _ing("whole grain crackers", 25, MetricUnit.GRAMS, C),
            _ing("panela cheese", 35, MetricUnit.GRAMS, S),
            _ing("grapes", 70, MetricUnit.GRAMS, M),
        ],
    ),
    MealCatalogEntry(
        meal_id="sn_sandia_nueces_chocolate",
        name="Fresh Watermelon Cubes with Mixed Nuts and Dark Chocolate Square",
        slot=MealSlot.SNACK,
        cuisine="Mexican-International",
        protein=ProteinCategory.DAIRY_OR_PLANT,
        prep_minutes=5,
        estimated_carbs_g_per_serving=16,
        estimated_protein_g_per_serving=4,
        description="Light sweet treat pairing refreshing Mexican watermelon, nuts, and 70% dark chocolate.",
        ingredients_per_serving=[
            _ing("watermelon", 130, MetricUnit.GRAMS, M),
            _ing("mixed almonds and walnuts", 15, MetricUnit.GRAMS, C),
            _ing("dark chocolate 70 percent", 12, MetricUnit.GRAMS, C),
        ],
    ),
    MealCatalogEntry(
        meal_id="sn_platano_yogurt_galletas",
        name="Half Banana with Greek Yogurt Dip and Whole-Grain Crackers",
        slot=MealSlot.SNACK,
        cuisine="International",
        protein=ProteinCategory.DAIRY_OR_PLANT,
        prep_minutes=5,
        estimated_carbs_g_per_serving=22,
        estimated_protein_g_per_serving=8,
        description="Quick school/work energy snack with natural sweetness and protein.",
        ingredients_per_serving=[
            _ing("banana", 70, MetricUnit.GRAMS, M),
            _ing("greek yogurt plain", 70, MetricUnit.GRAMS, C),
            _ing("whole grain crackers", 20, MetricUnit.GRAMS, C),
        ],
    ),
]

MEAL_BY_ID: dict[str, MealCatalogEntry] = {entry.meal_id: entry for entry in MEAL_CATALOG}


def estimate_ingredient_cost_mxn(
    ingredient_name: str,
    quantity: float,
    unit: MetricUnit,
) -> tuple[float, str]:
    """Estimate ingredient cost in MXN from normalized metric units.

    Returns:
        Tuple of (estimated_cost_mxn, price_confidence) where price_confidence
        is 'catalog_mxn' or 'estimated_fallback'.
    """
    key = ingredient_name.strip().lower()

    # Convert kg->g and L->ml to match catalog base units cleanly.
    normalized_qty = quantity
    normalized_unit = unit
    if unit == MetricUnit.KILOGRAMS:
        normalized_qty = quantity * 1000.0
        normalized_unit = MetricUnit.GRAMS
    elif unit == MetricUnit.LITERS:
        normalized_qty = quantity * 1000.0
        normalized_unit = MetricUnit.MILLILITERS

    if key in MXN_PRICE_CATALOG:
        unit_price, catalog_unit = MXN_PRICE_CATALOG[key]
        if catalog_unit == normalized_unit:
            return round(normalized_qty * unit_price, 2), "catalog_mxn"

    # Safe category fallback so unknown items never crash the shopping tool.
    fallback_price = FALLBACK_UNIT_PRICES_MXN[unit]
    return round(quantity * fallback_price, 2), "estimated_fallback"
