"""Scan accuracy test scoring, and the scan-name matching fixes it uncovered."""

import json
import os

import pytest

import recommender
import scaneval

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("name,token", [
    ("Red tomatoes", "tomato"),        # used to fuzzy-snap to crushed_tomatoes
    ("spinach bunch", "spinach"),
    ("amul milk pouch", "milk"),
    ("steel bowl of curd", "yogurt"),
    ("paneer block", "paneer"),
    ("loaf of bread", "bread"),
    ("panner", "paneer"),              # typo snapping still works
    ("tomatoe paste", "tomato_paste"), # a misspelt first word is not a brand to drop
    ("chedar cheese", "cheddar_cheese"),
    ("cherry tomatos", "cherry_tomatoes"),
    ("meat loaf", "meatloaf"),
    ("chicken drumstick", "chicken"),  # an ingredient word is never dropped
    ("Mixed Fruit Jam", "jam"),        # packaged names the scan test turned up
    ("Amul Masti", "yogurt"),
    ("Amul Taaza", "milk"),
    ("green chili pepper", "green_chili"),
    ("Pickled Vegetables", "pickle"),
])
def test_scan_names_resolve(name, token):
    assert recommender.normalize_ingredient(name) == token


def test_score_photo_counts_found_correct_and_spoilage():
    key = {"items": [
        {"name": "tomato", "count": 3, "freshness": "spoiled"},
        {"name": "curd", "count": 1, "freshness": "fresh"},
        {"name": "mango pickle", "count": 1, "freshness": "fresh"},
        {"name": "spinach", "count": 1, "freshness": "use_soon"},
    ]}
    scan = {"items": [
        {"name": "Red tomatoes", "count": 3, "freshness": "use_soon"},  # caught
        {"name": "Dahi", "count": 2, "freshness": "spoiled"},           # false alarm, wrong count
        {"name": "Pickle", "count": 1, "freshness": "fresh"},           # loose word match
        {"name": "Ketchup", "count": 1, "freshness": "fresh"},          # extra
    ]}
    s = scaneval.score_photo(key, scan, recommender.normalize_ingredient)
    assert (s["found"], s["correct"], s["count_right"]) == (3, 3, 2)
    assert (s["going_off"], s["caught"], s["false_alarms"]) == (2, 1, 1)
    assert s["missed"] == ["spinach"] and s["extra"] == ["Ketchup"]


def test_loose_matching_handles_plurals_but_not_lookalikes():
    assert scaneval._names_match("strawberry", "strawberries")
    assert not scaneval._names_match("egg", "eggplant")
    assert not scaneval._names_match("pea", "peanut")


def test_exact_matches_win_over_loose_ones():
    key = {"items": [{"name": "pickle"}, {"name": "mango pickle"}]}
    scan = {"items": [{"name": "mango pickle"}, {"name": "pickle"}]}
    pairs = scaneval.match_items(key["items"], scan["items"])
    assert pairs == [(0, 1), (1, 0)]


def test_summarize_percentages_and_empty_denominators():
    out = scaneval.summarize([
        {"key_items": 4, "scanned_items": 5, "found": 3, "correct": 3, "count_right": 2,
         "going_off": 0, "caught": 0, "fresh_found": 3, "false_alarms": 0},
    ])
    assert out["found"] == 0.75 and out["correct"] == 0.6
    assert out["spoilage_caught"] is None and out["false_alarm_rate"] == 0.0


def test_answer_key_is_well_formed():
    with open(os.path.join(ROOT, "data", "scan_eval", "answer_key.json"), encoding="utf-8") as f:
        photos = json.load(f)["photos"]
    assert photos
    for name, photo in photos.items():
        assert name.endswith((".jpg", ".jpeg", ".png"))
        assert photo["status"] in {"draft", "checked"}
        for item in photo["items"]:
            assert item["name"] and int(item["count"]) >= 1
            assert item["freshness"] in {"fresh", "use_soon", "spoiled"}
