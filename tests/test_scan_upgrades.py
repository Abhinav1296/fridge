"""Tests for multi-photo scanning, deep freshness mode, and learned scan corrections.

The vision provider is never called: ``vision_service.analyze_image`` is replaced with a
fake that returns canned inventories per photo.
"""

from __future__ import annotations

import io

import pytest
from PIL import Image

import app as app_module
import scanmerge
import storage
import vision_service


def _png(color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color).save(buf, format="PNG")
    return buf.getvalue()


def _item(name, count=1, freshness="fresh", conf="high", notes=""):
    return {"name": name, "count": count, "category": "vegetable", "freshness": freshness,
            "freshness_confidence": conf, "notes": notes}


@pytest.fixture()
def client():
    app_module.app.config.update(TESTING=True)
    storage.set_state(app_module._CORRECTIONS_KEY, {})
    with app_module.app.test_client() as c:
        yield c
    storage.set_state(app_module._CORRECTIONS_KEY, {})


# --- scanmerge -----------------------------------------------------------------------------


def test_merge_keeps_max_count_and_worst_freshness():
    a = {"items": [_item("Tomatoes", 3), _item("Milk", 1, "unknown", "low")], "unidentified": []}
    b = {"items": [_item("tomato", 2, "spoiled", "medium", "mould on one"), _item("Paneer", 1)],
         "unidentified": [{"description": "Foil parcel", "reason": "wrapped"}]}
    merged = scanmerge.merge_scans([a, b], normalize=lambda s: s.rstrip("es") if s.startswith("tomato") else s)
    names = [i["name"] for i in merged["items"]]
    assert names == ["Tomatoes", "Milk", "Paneer"]
    tomato = merged["items"][0]
    assert tomato["count"] == 3
    assert tomato["freshness"] == "spoiled" and tomato["notes"] == "mould on one"
    assert tomato["seen_in"] == 2
    assert merged["unidentified"] == [{"description": "Foil parcel", "reason": "wrapped"}]


def test_merge_single_photo_is_unchanged_shape():
    a = {"items": [_item("Egg", 6)], "unidentified": []}
    merged = scanmerge.merge_scans([a])
    assert merged == {"items": [_item("Egg", 6)], "unidentified": []}


def test_merge_unknown_never_hides_a_real_observation():
    a = {"items": [_item("Spinach", 1, "use_soon", "medium")]}
    b = {"items": [_item("spinach", 1, "unknown", "low")]}
    assert scanmerge.merge_scans([a, b])["items"][0]["freshness"] == "use_soon"


def test_merge_dedupes_unidentified_case_insensitively():
    a = {"items": [], "unidentified": [{"description": "Blue tub", "reason": "lid on"}]}
    b = {"items": [], "unidentified": [{"description": "blue  tub", "reason": "opaque"}]}
    assert len(scanmerge.merge_scans([a, b])["unidentified"]) == 1


def test_corrections_learn_apply_and_cap():
    learned = scanmerge.learn_corrections({}, [("Red Bell Pepper", "capsicum"), ("x", "x")])
    assert learned == {"red bell pepper": "capsicum"}
    result, n = scanmerge.apply_corrections({"items": [_item("red bell pepper"), _item("Egg")]}, learned)
    assert n == 1
    assert result["items"][0]["name"] == "capsicum"
    assert result["items"][0]["corrected_from"] == "red bell pepper"
    many = scanmerge.learn_corrections({}, [(f"a{i}", f"b{i}") for i in range(scanmerge.MAX_CORRECTIONS + 20)])
    assert len(many) == scanmerge.MAX_CORRECTIONS
    assert "a0" not in many  # oldest dropped first


# --- deep prompt ------------------------------------------------------------------------------


def test_deep_mode_adds_inspection_prompt(monkeypatch):
    sent = {}

    def fake_call(base_url, api_key, payload, **_kw):
        sent["text"] = payload["messages"][1]["content"][0]["text"]
        return '{"items": [], "unidentified": []}'

    monkeypatch.setattr(vision_service, "_call_chat_completions", fake_call)
    vision_service.analyze_image(_png(), deep=True)
    assert "DEEP FRESHNESS CHECK" in sent["text"]
    vision_service.analyze_image(_png())
    assert "DEEP FRESHNESS CHECK" not in sent["text"]


def test_configured_models_never_exposes_keys(monkeypatch):
    monkeypatch.setenv("VISION_API_KEY", "sk-very-secret")
    monkeypatch.setenv("VISION_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
    monkeypatch.setenv("VISION_MODEL", "gemini-flash-latest")
    models = vision_service.configured_models()
    assert models[0] == {"provider": "generativelanguage.googleapis.com", "model": "gemini-flash-latest"}
    assert "sk-very-secret" not in repr(models)


# --- /analyze with several photos ----------------------------------------------------------------


def _fake_vision(per_call, seen):
    calls = iter(per_call)

    def fake(img, deep=False, **_kw):
        seen.append(deep)
        out = next(calls)
        if isinstance(out, Exception):
            raise out
        return out
    return fake


def test_analyze_merges_multiple_photos(client, monkeypatch):
    seen = []
    monkeypatch.setattr(app_module.vision_service, "analyze_image", _fake_vision([
        {"items": [_item("Tomato", 2)], "unidentified": []},
        {"items": [_item("tomato", 4), _item("Paneer", 1)], "unidentified": []},
    ], seen))
    data = {"image": [(io.BytesIO(_png()), "a.png"), (io.BytesIO(_png((0, 200, 0))), "b.png")],
            "deep": "1"}
    res = client.post("/analyze", data=data, content_type="multipart/form-data")
    assert res.status_code == 200, res.get_json()
    body = res.get_json()
    assert body["photos"] == 2 and body["deep"] is True
    assert {i["name"]: i["count"] for i in body["items"]} == {"Tomato": 4, "Paneer": 1}
    assert seen == [True, True]
    current = client.get("/api/current").get_json()["scan"]
    assert {i["name"] for i in current["items"]} >= {"Tomato", "Paneer"}


def test_analyze_partial_failure_returns_warning(client, monkeypatch):
    monkeypatch.setattr(app_module.vision_service, "analyze_image", _fake_vision([
        {"items": [_item("Egg", 6)], "unidentified": []},
        vision_service.VisionAPIError("provider down"),
    ], []))
    data = {"image": [(io.BytesIO(_png()), "a.png"), (io.BytesIO(_png()), "b.png")]}
    res = client.post("/analyze", data=data, content_type="multipart/form-data")
    assert res.status_code == 200
    assert res.get_json()["warnings"]


def test_analyze_all_photos_fail_maps_error(client, monkeypatch):
    monkeypatch.setattr(app_module.vision_service, "analyze_image", _fake_vision([
        vision_service.VisionAPIError("down"), vision_service.VisionAPIError("down"),
    ], []))
    data = {"image": [(io.BytesIO(_png()), "a.png"), (io.BytesIO(_png()), "b.png")]}
    assert client.post("/analyze", data=data, content_type="multipart/form-data").status_code == 502


def test_analyze_rejects_more_than_four_photos(client):
    data = {"image": [(io.BytesIO(_png()), f"{i}.png") for i in range(5)]}
    res = client.post("/analyze", data=data, content_type="multipart/form-data")
    assert res.status_code == 400
    assert "at most 4" in res.get_json()["error"]


def test_analyze_json_list_of_images(client, monkeypatch):
    import base64
    monkeypatch.setattr(app_module.vision_service, "analyze_image", _fake_vision([
        {"items": [_item("Milk")], "unidentified": []},
        {"items": [_item("Curd")], "unidentified": []},
    ], []))
    b64 = base64.b64encode(_png()).decode()
    res = client.post("/analyze", json={"images_base64": [b64, "data:image/png;base64," + b64]})
    assert res.status_code == 200
    assert res.get_json()["photos"] == 2


def test_analyze_bad_image_in_batch_is_400_before_any_api_call(client, monkeypatch):
    called = []
    monkeypatch.setattr(app_module.vision_service, "analyze_image", lambda *a, **k: called.append(1))
    data = {"image": [(io.BytesIO(_png()), "a.png"), (io.BytesIO(b"not an image"), "b.png")]}
    res = client.post("/analyze", data=data, content_type="multipart/form-data")
    assert res.status_code == 400 and not called


# --- edit + learn -----------------------------------------------------------------------------------


def test_edit_saves_snapshot_and_learns_rename(client, monkeypatch):
    res = client.post("/api/scan/edit", json={"items": [
        {"name": "Capsicum", "count": 2, "freshness": "fresh", "original_name": "Red bell pepper",
         "edited": True},
        {"name": "Milk", "count": 1, "freshness": "bogus"},
        {"name": "   ", "count": 1},
    ]})
    assert res.status_code == 200
    body = res.get_json()
    assert body["learned"] == 1
    assert [i["name"] for i in body["items"]] == ["Capsicum", "Milk"]
    assert body["items"][1]["freshness"] == "unknown"
    current = client.get("/api/current").get_json()["scan"]
    assert {i["name"] for i in current["items"]} == {"Capsicum", "Milk"}
    assert client.get("/api/scan/corrections").get_json()["corrections"] == {"red bell pepper": "Capsicum"}

    # The next scan that says "red bell pepper" is fixed automatically.
    monkeypatch.setattr(app_module.vision_service, "analyze_image", _fake_vision([
        {"items": [_item("Red bell pepper", 3)], "unidentified": []},
    ], []))
    out = client.post("/analyze", data={"image": (io.BytesIO(_png()), "a.png")},
                      content_type="multipart/form-data").get_json()
    assert out["items"][0]["name"] == "Capsicum" and out["auto_corrected"] == 1

    assert client.delete("/api/scan/corrections").get_json()["count"] == 0


@pytest.mark.parametrize("body", [{}, {"items": "x"}, {"items": ["str"]}, {"items": [{}] * 201}])
def test_edit_rejects_bad_bodies(client, body):
    assert client.post("/api/scan/edit", json=body).status_code == 400


def test_edit_clamps_counts(client):
    res = client.post("/api/scan/edit", json={"items": [{"name": "Egg", "count": 5000},
                                                       {"name": "Lime", "count": "abc"}]})
    counts = [i["count"] for i in res.get_json()["items"]]
    assert counts == [99, 1]


def test_single_photo_keeps_items_the_model_listed_separately():
    import recommender
    import scanmerge
    one = {"items": [{"name": "Red onion", "count": 3}, {"name": "Spring onion", "count": 1}],
           "unidentified": []}
    merged = scanmerge.merge_scans([one], recommender.normalize_ingredient)
    assert [(i["name"], i["count"]) for i in merged["items"]] == [("Red onion", 3), ("Spring onion", 1)]


def test_multi_photo_adds_counts_within_a_photo_and_maxes_across():
    import scanmerge
    a = {"items": [{"name": "tomato", "count": 3}, {"name": "tomato", "count": 2}]}
    b = {"items": [{"name": "tomato", "count": 4}]}
    merged = scanmerge.merge_scans([a, b])
    assert merged["items"][0]["count"] == 5


def test_edit_keeps_unidentified_entries(client):
    res = client.post("/api/scan/edit", json={
        "items": [{"name": "Milk", "count": 1}],
        "unidentified": [{"description": "Foil parcel", "question": "What is inside?"}, "junk"],
    })
    assert res.status_code == 200
    current = client.get("/api/current").get_json()["scan"]
    assert [u["description"] for u in current["unidentified"]] == ["Foil parcel"]


def test_proxy_headers_ignored_when_not_trusted(client, monkeypatch):
    monkeypatch.setitem(app_module.app.config, "RATE_LIMIT_IN_TESTS", True)
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "0")
    app_module._limiter.reset()
    limit, _ = app_module.security.LIMITS["cuisine"]
    codes = [client.post("/api/cuisine", json={"ingredients": ["rice"]},
                         headers={"X-Real-IP": f"10.0.0.{i}"}).status_code
             for i in range(limit + 1)]
    app_module._limiter.reset()
    assert codes[-1] == 429
