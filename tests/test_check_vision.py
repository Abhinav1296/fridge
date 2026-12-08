"""Offline tests for scripts/check_vision.py (the scan-model health check)."""

from __future__ import annotations

import importlib.util
import os
import zlib

import vision_service

_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts", "check_vision.py")
_spec = importlib.util.spec_from_file_location("check_vision", _PATH)
check_vision = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_vision)


def test_tiny_png_is_a_valid_png():
    png = check_vision.tiny_png(8)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert vision_service._detect_mime(png) == "image/png"
    # The IDAT payload decompresses to 8 rows of (filter byte + 8 RGB pixels).
    start = png.index(b"IDAT") + 4
    length = int.from_bytes(png[start - 8 : start - 4], "big")
    assert len(zlib.decompress(png[start : start + length])) == 8 * (1 + 8 * 3)


def test_explain_maps_each_failure_to_a_plain_verdict():
    explain = check_vision.explain
    assert explain(vision_service.RateLimitError("x")).startswith("BUSY")
    assert explain(vision_service.VisionParseError("x")).startswith("REPLIED BADLY")
    gone = vision_service.VisionAPIError("The vision service returned an error (HTTP 404).")
    assert explain(gone).startswith("GONE")
    bad_key = vision_service.VisionAPIError("The vision service rejected the API key.")
    assert explain(bad_key).startswith("KEY REJECTED")


def test_check_slots_tests_each_slot_on_its_own(monkeypatch):
    slots = [
        vision_service._Attempt("k", "https://a.example/v1", "good-model"),
        vision_service._Attempt("k", "https://a.example/v1", "dead-model"),
    ]
    monkeypatch.setattr(vision_service, "_load_attempts", lambda: list(slots))
    called = []

    def fake_call(_base_url, _api_key, payload):
        called.append(payload["model"])  # each slot gets its own request
        if payload["model"] == "dead-model":
            raise vision_service.VisionAPIError("returned an error (HTTP 404).")
        return '{"items": [], "unidentified": []}'

    monkeypatch.setattr(vision_service, "_call_chat_completions", fake_call)
    results = check_vision.check_slots(check_vision.tiny_png(4))
    assert sorted(called) == ["dead-model", "good-model"]
    assert [(a.model, err is None) for a, err, _ in results] == [
        ("good-model", True),
        ("dead-model", False),
    ]
    assert results[1][1].startswith("GONE")


def test_report_summarises_without_secrets(monkeypatch):
    import vision_health

    slots = [
        vision_service._Attempt("sk-secret", "https://a.example/v1", "good-model"),
        vision_service._Attempt("sk-secret", "https://b.example/v1", "dead-model"),
    ]
    monkeypatch.setattr(vision_service, "_load_attempts", lambda: list(slots))

    def fake_call(_base_url, _api_key, payload):
        if payload["model"] == "dead-model":
            raise vision_service.VisionAPIError("returned an error (HTTP 404).")
        return '{"items": [], "unidentified": []}'

    monkeypatch.setattr(vision_service, "_call_chat_completions", fake_call)
    monkeypatch.setattr(vision_health, "free_openrouter_vision_models", lambda: ["x/y:free"])
    report = vision_health.report()
    assert report["total"] == 2 and report["working"] == 1
    assert report["scanning_works"] and not report["all_ok"]
    assert report["slots"][1]["host"] == "b.example"
    assert report["free_models"] == ["x/y:free"]
    assert "sk-secret" not in repr(report)


def test_up_to_eight_model_slots_are_read(monkeypatch):
    """Primary + 7 fallbacks; blank fields inherit from the slot before; slot 9 is ignored."""
    for i in range(1, 10):
        suffix = "" if i == 1 else f"_{i}"
        for var in ("VISION_API_KEY", "VISION_BASE_URL", "VISION_MODEL"):
            monkeypatch.delenv(var + suffix, raising=False)
    monkeypatch.setenv("VISION_API_KEY", "k1")
    monkeypatch.setenv("VISION_BASE_URL", "https://openrouter.example/v1")
    monkeypatch.setenv("VISION_MODEL", "m1")
    for i in range(2, 10):
        monkeypatch.setenv(f"VISION_MODEL_{i}", f"m{i}")
    monkeypatch.setenv("VISION_API_KEY_5", "k5")
    monkeypatch.setenv("VISION_BASE_URL_5", "https://gemini.example/v1")
    slots = vision_service._load_attempts()
    assert [s.model for s in slots] == [f"m{i}" for i in range(1, 9)]
    assert slots[3].api_key == "k1" and slots[4].api_key == "k5"
    assert slots[7].base_url == "https://gemini.example/v1"  # inherited from slot 5
