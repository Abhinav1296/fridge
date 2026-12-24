"""Scan checks: second look at unsure items, and scans that contradict the cooking log."""

from __future__ import annotations

import io

import pytest
from PIL import Image

import app as app_module
import kitchen
import recommender
import scancheck
import storage
import vision_service

norm = recommender.normalize_ingredient


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (90, 160, 60)).save(buf, format="PNG")
    return buf.getvalue()


def _item(name, count=1, freshness="fresh", conf="medium", category="vegetable"):
    return {"name": name, "count": count, "category": category, "freshness": freshness,
            "freshness_confidence": conf, "notes": ""}


# --- needs_second_look / merge_second_look ---------------------------------------------


def test_sure_scans_are_left_alone():
    scan = {"items": [_item("Tomato", 3), _item("Milk", 1, "spoiled", "high")],
            "unidentified": []}
    assert scancheck.needs_second_look(scan) == []


def test_unsure_scans_get_a_second_look():
    scan = {"items": [_item("herbs"), _item("Paneer", 1, "spoiled", "low")],
            "unidentified": [{"description": "foil parcel", "reason": "wrapped"}]}
    reasons = scancheck.needs_second_look(scan)
    assert len(reasons) == 3
    assert "couldn't name" in reasons[0] and "herbs" in reasons[1] and "Paneer" in reasons[2]


def test_merge_renames_confirms_flags_and_fills_in():
    first = {"items": [_item("leafy greens"), _item("Tomato", 3),
                       _item("Paneer", 1, "spoiled", "low", "dairy"),
                       _item("Banana", 2, "ripe")],
             "unidentified": [{"description": "small steel box", "reason": "lid on"}]}
    second = {"items": [_item("Spinach"), _item("tomatoes", 3),
                        _item("paneer", 1, "spoiled", "high", "dairy"),
                        _item("Banana", 2, "use_soon", "high"),
                        _item("Dal", 1, "fresh", "medium", "cooked")],
              "unidentified": []}
    merged, report = scancheck.merge_second_look(first, second, norm)
    names = [i["name"] for i in merged["items"]]
    assert names[:4] == ["Spinach", "Tomato", "Paneer", "Banana"]
    assert report["renamed"] == [{"from": "leafy greens", "to": "Spinach"}]
    paneer = merged["items"][2]
    assert paneer["freshness_confidence"] == "high" and "double-checked" in paneer["notes"]
    assert merged["items"][3]["freshness"] == "use_soon" and report["flagged"] == ["Banana"]
    assert names[4] == "Dal" and merged["unidentified"] == []
    assert report["resolved"] == [{"was": "small steel box", "now": "Dal"}]
    assert merged["items"][1]["count"] == 3          # first look's counts are kept
    lines = scancheck.report_text(report)
    assert "“leafy greens” is Spinach." in lines and any("Dal" in x for x in lines)


def test_disagreement_on_spoilage_asks_instead_of_guessing():
    first = {"items": [_item("Curd", 1, "spoiled", "low", "dairy")], "unidentified": []}
    second = {"items": [_item("curd", 1, "fresh", "high", "dairy")], "unidentified": []}
    merged, report = scancheck.merge_second_look(first, second, norm)
    curd = merged["items"][0]
    assert curd["freshness"] == "spoiled" and curd["freshness_confidence"] == "low"
    assert report["disagreed"] == ["Curd"]
    assert merged["unidentified"][0]["question"] == "Is the Curd still good?"


def test_second_look_never_adds_unasked_items_or_deletes():
    first = {"items": [_item("Tomato")], "unidentified": []}
    second = {"items": [_item("Tomato"), _item("Mango")], "unidentified": []}
    merged, _ = scancheck.merge_second_look(first, second, norm)
    assert [i["name"] for i in merged["items"]] == ["Tomato"]


# --- find_mismatches --------------------------------------------------------------------


def test_mismatch_when_scan_ignores_cooking_or_throwing_out():
    previous = {"items": [_item("Eggs", 12), _item("Butter", 1), _item("Milk", 2)]}
    consumed = [{"item": "egg", "name": "Eggs", "qty": 6, "note": "Cooked: Egg Bhurji"},
                {"item": "butter", "name": "Butter", "qty": 1, "note": "Thrown away"},
                {"item": "milk", "name": "Milk", "qty": 1, "note": "Cooked: Tea"}]
    new = {"items": [_item("eggs", 12), _item("Butter", 1), _item("Milk", 1)]}
    out = scancheck.find_mismatches(previous, consumed, new, norm)
    assert [(m["name"], m["expected"], m["scanned"], m["extra"], m["how"]) for m in out] == [
        ("Butter", 0, 1, 1, "threw out"), ("eggs", 6, 12, 6, "cooked with")]
    assert "still shows 1" in scancheck.mismatch_text(out[0])
    assert "about 6 should be left" in scancheck.mismatch_text(out[1])


def test_no_mismatch_without_a_log_or_after_a_fix():
    previous = {"items": [_item("Eggs", 12)]}
    new = {"items": [_item("Eggs", 12)]}
    assert scancheck.find_mismatches(previous, [], new, norm) == []
    fixed = [{"item": "egg", "name": "Eggs", "qty": 6, "note": scancheck.CORRECTION_NOTE}]
    assert scancheck.find_mismatches(previous, fixed, new, norm) == []
    assert scancheck.find_mismatches(None, fixed, new, norm) == []


# --- adjust_counts (the confirm-gated fix) ---------------------------------------------------


def test_adjust_counts_takes_units_off_without_logging_food(clean_db):
    scan_id = storage.save_scan({"items": [_item("Eggs", 12)], "unidentified": []}, "upload")
    result = kitchen.execute("adjust_counts", {"items": [{"name": "Eggs", "qty": 6}],
                                               "scan_id": scan_id})
    assert result["scopes"] == ["inventory"]
    current = storage.get_current_inventory(normalize=norm)
    assert current["items"][0]["count"] == 6
    assert storage.list_waste_events() == []
    storage.save_scan({"items": [_item("Eggs", 6)], "unidentified": []}, "upload")
    with pytest.raises(kitchen.KitchenError) as err:
        kitchen.execute("adjust_counts", {"items": [{"name": "Eggs", "qty": 1}],
                                          "scan_id": scan_id})
    assert err.value.status_code == 409


# --- /analyze wiring ------------------------------------------------------------------------


@pytest.fixture()
def client(monkeypatch):
    app_module.app.config.update(TESTING=True)
    storage.set_state(app_module._CORRECTIONS_KEY, {})
    with app_module.app.test_client() as c:
        yield c


def _scripted(responses, calls):
    queue = list(responses)

    def fake(img, deep=False, avoid_models=(), report=None, max_attempts=None, **kw):
        calls.append({"deep": deep, "avoid": set(avoid_models), "max": max_attempts, **kw})
        out = queue.pop(0)
        if isinstance(out, Exception):
            raise out
        if report is not None:
            report["model"] = "first-model" if len(calls) == 1 else "second-model"
        return out
    return fake


def test_analyze_runs_a_second_look_on_an_unsure_scan(client, clean_db, monkeypatch):
    monkeypatch.setenv("SCAN_DOUBLE_CHECK", "1")
    calls = []
    monkeypatch.setattr(app_module.vision_service, "analyze_image", _scripted([
        {"items": [_item("herbs"), _item("Tomato", 2)], "unidentified": []},
        {"items": [_item("Coriander"), _item("tomato", 2)], "unidentified": []},
    ], calls))
    res = client.post("/analyze", data={"image": (io.BytesIO(_png()), "a.png")},
                      content_type="multipart/form-data")
    body = res.get_json()
    assert res.status_code == 200, body
    assert [i["name"] for i in body["items"]] == ["Coriander", "Tomato"]
    look = body["second_look"]
    assert look["checked"] is True and look["model"] == "second-model"
    assert look["same_model"] is False and "“herbs” is Coriander." in look["lines"]
    assert calls[1] == {"deep": True, "avoid": {"first-model"}, "max": 2,
                        "read_timeout": scancheck.READ_TIMEOUT_S, "note_failures": False}
    saved = storage.get_latest_scan()
    assert [i["name"] for i in saved["items"]] == ["Coriander", "Tomato"]


def test_second_look_failure_keeps_the_first_scan(client, clean_db, monkeypatch):
    monkeypatch.setenv("SCAN_DOUBLE_CHECK", "1")
    monkeypatch.setattr(app_module.vision_service, "analyze_image", _scripted([
        {"items": [_item("herbs")], "unidentified": []},
        vision_service.VisionAPIError("down"),
    ], []))
    body = client.post("/analyze", data={"image": (io.BytesIO(_png()), "a.png")},
                       content_type="multipart/form-data").get_json()
    assert [i["name"] for i in body["items"]] == ["herbs"]
    assert body["second_look"] == {"checked": False, "reasons": ["vague name: herbs"],
                                   "skipped": "the second model was unavailable"}


def test_second_look_is_off_when_disabled_or_scan_is_sure(client, clean_db, monkeypatch):
    calls = []
    monkeypatch.setattr(app_module.vision_service, "analyze_image", _scripted([
        {"items": [_item("herbs")], "unidentified": []},
    ], calls))
    body = client.post("/analyze", data={"image": (io.BytesIO(_png()), "a.png")},
                       content_type="multipart/form-data").get_json()
    assert len(calls) == 1 and "second_look" not in body      # SCAN_DOUBLE_CHECK=0 in tests


def test_slow_first_look_skips_the_second(monkeypatch):
    monkeypatch.setenv("SCAN_DOUBLE_CHECK", "1")
    scan = {"items": [_item("herbs")], "unidentified": []}
    same, report = app_module._second_look(b"x", scan, "m", scancheck.TIME_BUDGET_S + 1)
    assert same is scan and report["skipped"] == "the first look was slow"


def test_analyze_flags_a_scan_that_ignores_cooking(client, clean_db, monkeypatch):
    storage.save_scan({"items": [_item("Eggs", 12)], "unidentified": []}, "upload")
    kitchen.execute("cook_meal", {"title": "Egg Bhurji", "items": [{"name": "Eggs", "qty": 6}]})
    monkeypatch.setattr(app_module.vision_service, "analyze_image", _scripted([
        {"items": [_item("Eggs", 12)], "unidentified": []},
    ], []))
    body = client.post("/analyze", data={"image": (io.BytesIO(_png()), "a.png")},
                       content_type="multipart/form-data").get_json()
    [m] = body["mismatches"]
    assert m["extra"] == 6 and m["action"]["tool"] == "adjust_counts"
    assert m["action"]["arguments"]["scan_id"] == storage.get_latest_scan()["id"]
    res = client.post(f"/api/agent/actions/{m['action']['id']}/confirm")
    assert res.status_code == 200, res.get_json()
    current = client.get("/api/current").get_json()["scan"]
    assert current["items"][0]["count"] == 6
    # A rescan files fresh fixes and expires the old ones.
    monkeypatch.setattr(app_module.vision_service, "analyze_image", _scripted([
        {"items": [_item("Eggs", 6)], "unidentified": []},
    ], []))
    client.post("/analyze", data={"image": (io.BytesIO(_png()), "a.png")},
                content_type="multipart/form-data")
    pending = storage.list_actions(status=storage.ACTION_PENDING)
    assert not [a for a in pending if a["tool"] == "adjust_counts"]


# --- vision_service: avoid / report / max_attempts ------------------------------------------


def test_analyze_image_prefers_other_models_reports_and_caps_attempts(monkeypatch):
    monkeypatch.setenv("VISION_API_KEY", "k1")
    monkeypatch.setenv("VISION_MODEL", "m1")
    monkeypatch.setenv("VISION_BASE_URL", "https://a.example/v1")
    monkeypatch.setenv("VISION_MODEL_2", "m2")
    monkeypatch.setenv("VISION_MODEL_3", "m3")
    tried = []

    def call(base_url, api_key, payload, **_kw):
        tried.append(payload["model"])
        if payload["model"] != "m1":
            raise vision_service.VisionAPIError("down")
        return '{"items": [], "unidentified": []}'

    monkeypatch.setattr(vision_service, "_call_chat_completions", call)
    info = {}
    vision_service.analyze_image(_png(), avoid_models={"m1"}, report=info)
    assert tried == ["m2", "m3", "m1"] and info == {"model": "m1"}
    vision_service.reset_cooldowns()
    tried.clear()
    with pytest.raises(vision_service.VisionAPIError):
        vision_service.analyze_image(_png(), avoid_models={"m1"}, max_attempts=2)
    assert tried == ["m2", "m3"]
    assert set(vision_service.cooling_slots()) and len(vision_service.cooling_slots()) == 2
    vision_service.reset_cooldowns()
    timeouts = []
    monkeypatch.setattr(vision_service, "_call_chat_completions",
                        lambda *a, timeout, **k: (timeouts.append(timeout),
                                                  (_ for _ in ()).throw(
                                                      vision_service.VisionAPIError("slow")))[1])
    with pytest.raises(vision_service.VisionAPIError):
        vision_service.analyze_image(_png(), max_attempts=1, read_timeout=30,
                                     note_failures=False)
    assert timeouts == [(10, 30)] and vision_service.cooling_slots() == {}
