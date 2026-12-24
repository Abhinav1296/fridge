"""Tests for the shopping-list share, the eat-by calendar, the meal log and Chef's
repeat-avoidance / leftovers-first behaviour."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

import app as app_module
import expiry
import kitchen
import recommender
import shoplist
import storage


@pytest.fixture()
def client():
    app_module.app.config.update(TESTING=True)
    storage.clear_shopping()
    storage.clear_perishables()
    storage.set_state(kitchen.MEAL_LOG_KEY, [])
    with app_module.app.test_client() as c:
        yield c
    storage.clear_shopping()
    storage.clear_perishables()
    storage.set_state(kitchen.MEAL_LOG_KEY, [])


# --- shoplist ----------------------------------------------------------------------------


@pytest.mark.parametrize("name,category", [
    ("Tomatoes", "Vegetables"), ("tamatar", "Vegetables"), ("Paneer", "Dairy & eggs"),
    ("eggs", "Dairy & eggs"), ("toor dal", "Grains, dals & flours"), ("Basmati rice", "Grains, dals & flours"),
    ("chicken", "Meat & fish"), ("bananas", "Fruits"), ("garam masala", "Spices & pantry"),
    ("dish soap", "Other"),
])
def test_categorize(name, category):
    assert shoplist.categorize(name, recommender.normalize_ingredient) == category


def test_group_and_text_skip_bought_and_keep_store_order():
    items = [
        {"name": "Milk", "qty": "1L"}, {"name": "Onion"}, {"name": "Rice", "done": True},
        {"name": "Coriander"}, {"name": "  "},
    ]
    groups = shoplist.group(items, recommender.normalize_ingredient)
    assert [g["category"] for g in groups] == ["Vegetables", "Dairy & eggs"]
    assert groups[0]["items"] == ["Coriander", "Onion"]
    text = shoplist.as_text(groups)
    assert text.startswith("*Shopping list*")
    assert "• Milk (1L)" in text and "Rice" not in text
    assert shoplist.as_text([]).endswith("(nothing to buy)")


def test_share_endpoint(client):
    storage.add_shopping_items([{"name": "Paneer"}, {"name": "Spinach"}])
    data = client.get("/api/shopping/share").get_json()
    assert data["count"] == 2
    assert {g["category"] for g in data["groups"]} == {"Vegetables", "Dairy & eggs"}
    assert "Paneer" in data["text"]


# --- expiry ------------------------------------------------------------------------------


def test_estimate_days_rules():
    assert expiry.estimate_days("spinach", "vegetable", "fresh") == 3
    assert expiry.estimate_days("potato", "vegetable", "use_soon") == 1
    assert expiry.estimate_days("tomato", "vegetable", "spoiled") == 0
    assert expiry.estimate_days("juice", "beverage", "unknown") is None
    assert expiry.estimate_days("mystery", "other", "unknown") is None
    assert expiry.estimate_days("mystery", "vegetable", "fresh") == 5


def test_calendar_places_tracked_and_estimated_items():
    today = date(2026, 12, 24)
    scan = {"created_at": "2026-12-24T08:00:00Z", "items": [
        {"name": "Spinach", "category": "vegetable", "freshness": "fresh"},
        {"name": "Tomato", "category": "vegetable", "freshness": "spoiled"},
        {"name": "Cola", "category": "beverage", "freshness": "unknown"},
        {"name": "Milk", "category": "dairy", "freshness": "unknown"},  # tracked below wins
    ]}
    perishables = [
        {"id": 1, "name": "Milk", "use_by": "2026-12-25"},
        {"id": 2, "name": "Leftover dal", "use_by": "2026-12-22"},
        {"id": 3, "name": "Cheese", "use_by": "2027-01-20"},
    ]
    cal = expiry.build(scan, perishables, today, normalize=recommender.normalize_ingredient)
    by_day = {d["date"]: [i["name"] for i in d["items"]] for d in cal["days"]}
    assert by_day["2026-12-24"] == ["Tomato"]
    assert by_day["2026-12-25"] == ["Milk"]
    assert by_day["2026-12-27"] == ["Spinach"]
    assert [o["name"] for o in cal["overdue"]] == ["Leftover dal"]
    assert cal["later_count"] == 1
    assert cal["days"][0]["label"] == "Today" and cal["days"][1]["label"] == "Tomorrow"
    spinach = next(i for d in cal["days"] for i in d["items"] if i["name"] == "Spinach")
    assert spinach["estimated"] is True
    milk = next(i for d in cal["days"] for i in d["items"] if i["name"] == "Milk")
    assert milk["estimated"] is False


def test_expiry_endpoint(client):
    storage.add_perishable("Curd", (date.today() + timedelta(days=1)).isoformat())
    res = client.get("/api/expiry?days=5")
    assert res.status_code == 200
    data = res.get_json()
    assert len(data["days"]) == 5
    assert any(i["name"] == "Curd" for d in data["days"] for i in d["items"])


# --- meal log + smarter suggestions ------------------------------------------------------


def test_cooking_logs_the_meal(client):
    res = client.post("/api/cook", json={"uses": ["Paneer", "Tomato"], "title": "Paneer Butter Masala"})
    assert res.status_code == 201
    meals = client.get("/api/meals").get_json()
    assert meals["meals"][0]["title"] == "Paneer Butter Masala"
    assert meals["meals"][0]["recipe_id"] == "paneer_butter_masala"
    assert meals["week"]["meals"] == 1


def test_recently_cooked_window():
    now = datetime(2026, 12, 24, 12, tzinfo=UTC)
    kitchen.log_meal("Palak Paneer", now=now - timedelta(days=1))
    kitchen.log_meal("Aloo Gobi", now=now - timedelta(days=5))
    recent = kitchen.recently_cooked(now=now)
    assert "palak paneer" in recent and "aloo gobi" not in recent
    storage.set_state(kitchen.MEAL_LOG_KEY, [])


def test_meal_log_is_capped():
    storage.set_state(kitchen.MEAL_LOG_KEY, [])
    for i in range(kitchen.MAX_MEAL_LOG + 5):
        kitchen.log_meal(f"Meal {i}")
    log = kitchen.meal_log()
    assert len(log) == kitchen.MAX_MEAL_LOG and log[0]["title"] == f"Meal {kitchen.MAX_MEAL_LOG + 4}"
    storage.set_state(kitchen.MEAL_LOG_KEY, [])


def test_smarter_sinks_repeats_and_lists_leftovers(monkeypatch):
    monkeypatch.setattr(app_module.kitchen, "recently_cooked", lambda: {"a"})
    result = {"recipes": [{"id": "a", "title": "A", "why": "You have everything."},
                          {"id": "b", "title": "B", "why": "x."}]}
    soon = (recommender.local_today() + timedelta(days=1)).isoformat()
    out = app_module._smarter(result, [{"id": 9, "name": "Leftover rajma", "use_by": soon},
                                       {"id": 8, "name": "Milk", "use_by": soon}])
    assert [r["id"] for r in out["recipes"]] == ["b", "a"]
    assert out["recipes"][1]["cooked_recently"] is True
    assert "cooked this recently" in out["recipes"][1]["why"]
    assert out["leftovers"] == [{"id": 9, "name": "Leftover rajma", "days_left": 1}]


def test_recommendations_endpoint_includes_leftovers(client):
    client.post("/api/leftovers", json={"name": "chole"})
    data = client.get("/api/recommendations").get_json()
    assert data["leftovers"] and data["leftovers"][0]["name"] == "Leftover chole"
    assert data["leftovers"][0]["days_left"] == kitchen.DEFAULT_LEFTOVER_DAYS


def test_plan_reports_calories_per_meal_and_average():
    import optimizer
    items = [{"name": n} for n in ("paneer", "onion", "tomato", "rice", "potato", "spinach",
                                   "egg", "milk", "capsicum", "peas")]
    plan = optimizer.plan_meals(items, [], days=3, meals_per_day=2)
    with_kcal = [m for m in plan["plan"] if "calories" in m]
    if not with_kcal:
        pytest.skip("no planned dish states calories")
    cal = plan["metrics"]["calories"]
    assert cal["known_meals"] == len(with_kcal)
    assert cal["total_per_serving"] == sum(m["calories"] for m in with_kcal)


def test_single_ingredient_allergy_blocks_its_group():
    import preferences
    recipe = {"ingredients": ["rice"], "pantry": ["vanilla"], "contains": ["nuts"]}
    assert preferences.violations(recipe, {"allergies": ["almonds"]})
    allowed = preferences.build_filter({"allergies": ["prawns"]})
    assert not allowed({"ingredients": ["rice"], "contains": ["shellfish"]})
    assert allowed({"ingredients": ["rice"], "contains": []})
