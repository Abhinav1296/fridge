"""Tests for the imported recipe corpus, Indian ingredient names and the safety rules
that depend on them (diet / allergy groups, pantry staples, dal → lentil matching)."""

from __future__ import annotations

import pytest

import cookmode
import preferences
import recommender
import vectorstore
from training import import_recipes as ir


@pytest.fixture(scope="module")
def recipes():
    return recommender.all_recipes()


# --- Corpus shape -----------------------------------------------------------------


def test_corpus_has_curated_plus_1000_imports(recipes):
    curated = [r for r in recipes if r.get("source", "frost") == "frost"]
    imported = [r for r in recipes if r.get("source") == "food.com"]
    assert len(curated) == 39
    assert len(imported) >= 1000
    indian = sum(1 for r in imported if r.get("cuisine_hint") == "indian")
    assert indian / len(imported) >= 0.75  # "mostly Indian"


def test_recipe_ids_are_unique(recipes):
    ids = [r["id"] for r in recipes]
    assert len(ids) == len(set(ids))


def test_imported_recipes_are_complete_and_honest(recipes):
    for r in (x for x in recipes if x.get("source") == "food.com"):
        assert r["title"] and r["steps"] and len(r["ingredients"]) >= 2
        assert r["diet"] in {"veg", "egg", "non-veg"}
        assert r["diet_estimated"] is True
        assert isinstance(r["time_min"], int) and r["time_min"] > 0
        assert isinstance(r["time_estimated"], bool)
        assert isinstance(r["contains"], list)
        # Diet tags agree with the diet field, so the old tag-based filter stays safe.
        if r["diet"] == "non-veg":
            assert "non-veg" in r["tags"]


def test_no_beef_or_pork_dishes(recipes):
    for r in recipes:
        assert not {"beef", "pork"} & set(r["ingredients"])


def test_meat_dishes_expose_the_meat_token(recipes):
    meats = {"chicken", "mutton", "fish", "prawn"}
    for r in (x for x in recipes if x.get("source") == "food.com"):
        if "meat" in r["contains"]:
            assert meats & set(r["ingredients"]), r["title"]


def test_every_recipe_ingredient_has_a_vector(recipes):
    vectors = recommender._load_embeddings()["vectors"]
    missing = {t for r in recipes for t in r["ingredients"] if t not in vectors}
    assert not missing


# --- Importer helpers ---------------------------------------------------------------


@pytest.mark.parametrize("raw,expected", [
    ("boneless skinless chicken breasts", ("ingredient", "chicken")),
    ("coconut milk", ("ingredient", "coconut_milk")),
    ("natural yoghurt", ("ingredient", "yogurt")),
    ("split red lentils", ("ingredient", "masoor_dal")),
    ("toor dal", ("ingredient", "toor_dal")),
    ("garam masala", ("pantry", "garam_masala")),
    ("chicken stock", ("pantry", "chicken_stock")),
    ("fresh cilantro", ("ingredient", "coriander")),
    ("serrano chilies", ("ingredient", "green_chili")),
    ("warm water", ("pantry", "warm_water")),
])
def test_canonicalizer(raw, expected):
    canon = ir.Canonicalizer(vocab={"onion", "tomato"}, aliases={})
    assert canon(raw) == expected


def test_contains_groups_handle_false_friends():
    assert ir.contains_groups(["coconut milk", "eggplant", "butternut squash"]) == []
    assert ir.contains_groups(["almond flour"]) == ["gluten", "nuts"] or "nuts" in ir.contains_groups(["almond flour"])
    assert "dairy" in ir.contains_groups(["ghee"])
    assert "fish" in ir.contains_groups(["fish sauce"])
    assert "gluten" not in ir.contains_groups(["rice flour", "besan"])


def test_title_restores_apostrophes():
    assert ir._title("amit s amazing curry") == "Amit's Amazing Curry"


# --- Pantry / dal matching ------------------------------------------------------------


def test_multiword_pantry_staples_are_not_fridge_items():
    out = recommender.recommend([{"name": "garam masala"}, {"name": "curry leaves"}])
    assert out["ml"]["ingredients_on_hand"] == 0


def test_specific_dal_satisfies_generic_lentil_recipe():
    tokens = {recommender.normalize_ingredient("toor dal")}
    assert tokens == {"toor_dal"}
    have, _, _ = recommender._build_inventory_state([{"name": "toor dal"}], [], recommender.local_today(), 3)
    assert {"toor_dal", "lentil"} <= have


@pytest.mark.parametrize("name,token", [
    ("brinjal", "eggplant"), ("lady finger", "okra"), ("bhindi", "okra"), ("aloo", "potato"),
    ("tamatar", "tomato"), ("hari mirch", "green_chili"), ("dhaniya", "coriander"),
    ("palak", "spinach"), ("matar", "peas"), ("shimla mirch", "capsicum"), ("lauki", "bottle_gourd"),
    ("karela", "bitter_gourd"), ("dahi", "yogurt"), ("moong dal", "moong_dal"), ("urad dal", "urad_dal"),
    ("chana dal", "chana_dal"), ("kabuli chana", "chickpea"), ("nimbu", "lemon"), ("kaju", "cashew"),
])
def test_indian_names_resolve(name, token):
    assert recommender.normalize_ingredient(name) == token


# --- Ranking + explanations --------------------------------------------------------------


def test_recommendations_explain_why_and_prefer_expiring():
    items = [{"name": n} for n in ("paneer", "onion", "capsicum", "green chili", "spinach",
                                   "garlic", "ginger")]
    items.append({"name": "tomato", "freshness": "use_soon"})
    out = recommender.recommend(items)
    assert out["recipes"]
    top = out["recipes"][0]
    assert top["why"].endswith(".")
    assert "Tomato" in top["uses_expiring"]
    assert "tomato" in top["why"].lower()


def test_recommend_is_fast_with_big_corpus():
    import time
    items = [{"name": n} for n in ("paneer", "onion", "tomato", "rice", "egg", "potato", "milk")]
    recommender.recommend(items)  # warm caches
    start = time.perf_counter()
    recommender.recommend(items)
    assert time.perf_counter() - start < 2.0


# --- Household rules use contains + pantry ------------------------------------------------


def _fake(**kw):
    base = {"id": "x", "title": "X", "ingredients": ["rice"], "tags": [], "contains": [], "pantry": []}
    base.update(kw)
    return base


def test_nut_allergy_blocks_almond_flour_recipe():
    recipe = _fake(ingredients=["almond_flour", "sugar"], contains=["nuts", "gluten"])
    memory = {"allergies": ["nuts"]}
    assert preferences.has_allergen(recipe, memory)
    assert preferences.build_filter(memory)(recipe) is False


def test_vegan_blocks_pantry_ghee_and_dairy_group():
    memory = {"diet": "vegan"}
    assert preferences.build_filter(memory)(_fake(pantry=["ghee"])) is False
    assert preferences.build_filter(memory)(_fake(contains=["dairy"])) is False
    assert preferences.build_filter(memory)(_fake(contains=["gluten"])) is True


def test_vegetarian_blocks_non_veg_diet_field_and_egg():
    memory = {"diet": "vegetarian"}
    assert preferences.build_filter(memory)(_fake(diet="non-veg", contains=["meat"])) is False
    assert preferences.build_filter(memory)(_fake(contains=["egg"])) is False
    assert preferences.build_filter({"diet": "eggetarian"})(_fake(contains=["egg"])) is True


def test_vegetarian_recommendations_never_include_meat_or_fish():
    memory = {"diet": "vegetarian"}
    items = [{"name": n} for n in ("chicken", "onion", "tomato", "egg", "fish", "rice", "potato")]
    out = recommender.recommend(items, recipe_filter=preferences.build_filter(memory), max_recipes=50)
    by_id = {r["id"]: r for r in recommender.all_recipes()}
    for row in out["recipes"]:
        recipe = by_id[row["id"]]
        assert not {"meat", "fish", "shellfish", "egg"} & set(recipe.get("contains", []))
        assert not {"chicken", "fish", "egg", "mutton", "prawn"} & set(recipe["ingredients"])


# --- Search + cook mode ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def searcher(recipes):
    return vectorstore.RecipeSearcher(
        recipes, embed=recommender.embed_ingredients,
        normalize=recommender.normalize_ingredient, prettify=recommender._prettify,
    )


@pytest.mark.parametrize("query,word", [
    ("creamy paneer curry", "paneer"), ("chicken biryani", "biryani"), ("palak paneer", "palak"),
    ("egg curry", "egg"), ("tomato soup", "tomato"), ("rajma", "rajma"), ("dal", "dal"),
])
def test_search_puts_title_matches_first(searcher, query, word):
    top = searcher.search(query, 3)
    assert top and word in top[0]["title"].lower()


def test_cook_mode_uses_original_steps_with_timers():
    recipe = next(r for r in recommender.all_recipes()
                  if r.get("source") == "food.com" and any("minute" in s for s in r["steps"]))
    session = cookmode.build_cook_session(recipe)
    assert session["method"] == "original"
    assert len(session["steps"]) == len(recipe["steps"])
    assert any(s["seconds"] > 0 for s in session["steps"])
    assert "original recipe" in session["note"]


def test_step_timer_parsing():
    assert cookmode._seconds_in("Simmer for 10-15 minutes.") == 15 * 60
    assert cookmode._seconds_in("Bake 1 hour.") == 3600
    assert cookmode._seconds_in("Stir well.") == 0
