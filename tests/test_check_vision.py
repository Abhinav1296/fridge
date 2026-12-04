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

    def fake_analyze(_image):
        (only,) = vision_service._load_attempts()  # exactly one slot per call
        if only.model == "dead-model":
            raise vision_service.VisionAPIError("returned an error (HTTP 404).")
        return {"items": [], "unidentified": []}

    monkeypatch.setattr(vision_service, "analyze_image", fake_analyze)
    results = check_vision.check_slots(b"img")
    assert [(a.model, err is None) for a, err, _ in results] == [
        ("good-model", True),
        ("dead-model", False),
    ]
    assert results[1][1].startswith("GONE")
