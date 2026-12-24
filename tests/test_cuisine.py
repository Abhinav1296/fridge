"""Tests for the cuisine guesser (pure-Python inference over the exported model) and the
endpoints that expose it."""

from __future__ import annotations

import pytest

import app as app_module
import cuisine
import recommender


@pytest.fixture()
def client():
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as c:
        yield c


def _require_model():
    if not cuisine.available():
        pytest.skip("cuisine model file not present")


@pytest.mark.parametrize("ingredients,expected", [
    (["paneer", "garam masala", "cream", "tomato", "onion"], "indian"),
    (["pasta", "basil", "parmesan cheese", "olive oil", "tomatoes"], "italian"),
    (["flour tortillas", "black beans", "cumin", "avocado", "salsa"], "mexican"),
    (["soy sauce", "ginger", "garlic", "rice", "green onions", "sesame oil"], "chinese"),
    (["fish sauce", "lemongrass", "coconut milk", "thai basil", "chicken"], "thai"),
])
def test_predicts_obvious_cuisines(ingredients, expected):
    _require_model()
    assert cuisine.predict(ingredients, top=1)[0]["cuisine"] == expected


def test_probabilities_are_a_distribution():
    _require_model()
    guesses = cuisine.predict(["rice", "dal", "ghee", "cumin seeds"], top=20)
    assert len(guesses) == 20
    assert abs(sum(g["probability"] for g in guesses) - 1.0) < 0.01
    assert guesses == sorted(guesses, key=lambda g: -g["probability"])


def test_unknown_or_empty_input_returns_nothing():
    _require_model()
    assert cuisine.predict([]) == []
    assert cuisine.predict(["zzqx", "   "]) == []


def test_normalization_ignores_case_underscores_and_descriptors():
    _require_model()
    a = cuisine.predict(["Garam_Masala", "Fresh Paneer"], top=1)
    b = cuisine.predict(["garam masala", "paneer"], top=1)
    assert a == b


def test_stats_report_cross_validated_accuracy():
    _require_model()
    stats = cuisine.stats()
    assert stats["folds"] == 5
    assert 0.75 <= stats["top1"] <= 0.85
    assert stats["top3"] > stats["top1"]


def test_missing_model_degrades_gracefully(monkeypatch, tmp_path):
    monkeypatch.setenv("CUISINE_MODEL_PATH", str(tmp_path / "nope.json"))
    cuisine.reset_cache()
    try:
        assert not cuisine.available()
        assert cuisine.predict(["paneer"]) == []
        assert cuisine.stats() is None
        assert cuisine.for_recipe({"ingredients": ["paneer"]}) is None
    finally:
        monkeypatch.delenv("CUISINE_MODEL_PATH")
        cuisine.reset_cache()


def test_every_recipe_gets_a_cuisine_tag():
    _require_model()
    recipes = recommender.all_recipes()
    tagged = [r for r in recipes if r.get("cuisine")]
    untagged = [r for r in recipes if not r.get("cuisine")]
    # Only everyday curated dishes marked "none" (smoothie, sandwich…) stay unlabelled.
    assert all(r.get("cuisine_hint") == "none" for r in untagged)
    assert len(tagged) >= len(recipes) - 10
    indian = sum(1 for r in recipes if r.get("cuisine") == "indian")
    assert indian / len(recipes) > 0.6
    for r in tagged:
        assert r["cuisine_label"] and r["cuisine_confidence"] in {"source", "high", "medium", "low"}


def test_recommendations_carry_cuisine_and_why():
    out = recommender.recommend([{"name": n} for n in ("paneer", "onion", "tomato", "capsicum")])
    assert out["recipes"]
    row = out["recipes"][0]
    assert "cuisine_label" in row and row["why"]


# --- Endpoints ----------------------------------------------------------------------------


def test_api_cuisine_guess(client):
    _require_model()
    res = client.post("/api/cuisine", json={"ingredients": ["paneer", "garam masala", "ghee"]})
    assert res.status_code == 200
    data = res.get_json()
    assert data["guesses"][0]["cuisine"] == "indian"
    assert data["confidence"] in {"high", "medium", "low"}
    assert data["model"]["top1"] > 0.7


@pytest.mark.parametrize("body", [{}, {"ingredients": []}, {"ingredients": "paneer"}, None])
def test_api_cuisine_rejects_bad_body(client, body):
    res = client.post("/api/cuisine", json=body) if body is not None else client.post(
        "/api/cuisine", data="not json", content_type="text/plain")
    assert res.status_code == 400


def test_api_cuisine_caps_input(client):
    _require_model()
    res = client.post("/api/cuisine", json={"ingredients": ["x" * 500] * 100})
    assert res.status_code == 200
    data = res.get_json()
    assert len(data["ingredients"]) == 40 and all(len(i) <= 60 for i in data["ingredients"])


def test_api_about_has_no_secrets(client, monkeypatch):
    monkeypatch.setenv("VISION_API_KEY", "sk-test-SECRET-value-123")
    monkeypatch.setenv("VISION_BASE_URL", "https://example-provider.test/v1")
    monkeypatch.setenv("VISION_MODEL", "some/model")
    res = client.get("/api/about")
    assert res.status_code == 200
    data = res.get_json()
    text = res.get_data(as_text=True)
    assert "SECRET" not in text and "sk-test" not in text
    assert data["recipes"]["total"] >= 1000
    assert data["embeddings"]["dim"] == 900
    assert data["embeddings"]["cuisine_cv_accuracy"]["nested_cv"] > 0.78
    assert isinstance(data["team"], list)
    assert data["status"]["vision_configured"] is True
    assert data["status"]["vision_models"][0] == {"provider": "example-provider.test", "model": "some/model"}


def test_curated_recipes_use_hand_set_cuisines():
    import recommender
    by_id = {r["id"]: r for r in recommender.all_recipes()}
    assert by_id["masala_omelette"]["cuisine"] == "indian"
    assert by_id["chicken_curry"]["cuisine"] == "indian"
    assert by_id["veg_hakka_noodles"]["cuisine"] == "chinese"
    assert by_id["chicken_curry"]["cuisine_confidence"] == "source"
    assert not by_id["banana_smoothie"].get("cuisine")  # "none": no guess for everyday dishes
