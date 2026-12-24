"""Offline tests for the vision service: response parsing, normalisation, HTTP error
mapping and the fallback chain. ``requests.post`` is faked; nothing leaves the machine."""

from __future__ import annotations

import pytest
import requests

import vision_service as vs

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


class _Resp:
    def __init__(self, status=200, body=None, text=""):
        self.status_code = status
        self._body = body
        self.text = text
        self.ok = 200 <= status < 300

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def _ok(content):
    return _Resp(200, {"choices": [{"message": {"content": content}}]})


@pytest.fixture()
def slots(monkeypatch):
    for i in range(2, 9):
        for var in ("VISION_API_KEY", "VISION_BASE_URL", "VISION_MODEL"):
            monkeypatch.delenv(f"{var}_{i}", raising=False)
    monkeypatch.setenv("VISION_API_KEY", "k1")
    monkeypatch.setenv("VISION_BASE_URL", "https://one.test/v1")
    monkeypatch.setenv("VISION_MODEL", "m1")
    monkeypatch.setenv("VISION_MODEL_2", "m2")
    monkeypatch.setenv("VISION_API_KEY_3", "k3")
    monkeypatch.setenv("VISION_BASE_URL_3", "https://three.test/v1/")
    monkeypatch.setenv("VISION_MODEL_3", "m3")


def test_fallback_slots_inherit_and_dedupe(slots):
    attempts = vs._load_attempts()
    triples = [(a.api_key, a.base_url, a.model) for a in attempts]
    assert triples[0] == ("k1", "https://one.test/v1", "m1")
    assert triples[1] == ("k1", "https://one.test/v1", "m2")  # inherits key + URL
    assert triples[2] == ("k3", "https://three.test/v1", "m3")  # trailing slash trimmed
    assert len(triples) == len(set(triples))


def test_parse_handles_code_fences_and_rejects_garbage():
    assert vs._parse_model_json('```json\n{"items": []}\n```') == {"items": []}
    assert vs._parse_model_json('  {"a": 1}  ') == {"a": 1}
    with pytest.raises(vs.VisionParseError):
        vs._parse_model_json("I see some milk")
    with pytest.raises(vs.VisionParseError):
        vs._parse_model_json("[1, 2]")


def test_normalize_snaps_enums_and_counts():
    out = vs._normalize({
        "items": [
            {"name": "  Milk ", "count": "3", "category": "DAIRY", "freshness": "Rotten",
             "freshness_confidence": "very high"},
            {"name": None, "count": -2},
            "not a dict",
        ],
        "unidentified": [{"description": None}, 5],
    })
    milk, unknown = out["items"]
    assert milk == {"name": "Milk", "count": 3, "category": "dairy", "freshness": "unknown",
                    "freshness_confidence": "low", "notes": ""}
    assert unknown["name"] == "unknown item" and unknown["count"] >= 1
    assert out["unidentified"] == [{"description": "unidentified object", "reason": ""}]
    assert vs._normalize({"items": "nope"}) == {"items": [], "unidentified": []}


def test_detect_mime():
    assert vs._detect_mime(PNG) == "image/png"
    assert vs._detect_mime(b"\xff\xd8\xff\xe0") == "image/jpeg"
    assert vs._detect_mime(b"GIF89a....") == "image/gif"
    assert vs._detect_mime(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert vs._to_data_url(PNG).startswith("data:image/png;base64,")


@pytest.mark.parametrize("resp,exc", [
    (_Resp(429, text="slow down"), vs.RateLimitError),
    (_Resp(401), vs.VisionConfigError),
    (_Resp(500, text="boom"), vs.VisionAPIError),
    (_Resp(200, ValueError("not json")), vs.VisionAPIError),
    (_Resp(200, {"choices": []}), vs.VisionAPIError),
])
def test_http_errors_map_to_service_errors(monkeypatch, resp, exc):
    monkeypatch.setattr(vs.requests, "post", lambda *a, **k: resp)
    with pytest.raises(exc):
        vs._call_chat_completions("https://x.test/v1", "k", {})


def test_network_errors(monkeypatch):
    def timeout(*a, **k):
        raise requests.exceptions.Timeout("t")

    def down(*a, **k):
        raise requests.exceptions.ConnectionError("c")

    monkeypatch.setattr(vs.requests, "post", timeout)
    with pytest.raises(vs.VisionAPIError, match="timed out"):
        vs._call_chat_completions("https://x.test/v1", "k", {})
    monkeypatch.setattr(vs.requests, "post", down)
    with pytest.raises(vs.VisionAPIError, match="Could not reach"):
        vs._call_chat_completions("https://x.test/v1", "k", {})


def test_list_content_parts_are_joined(monkeypatch):
    monkeypatch.setattr(vs.requests, "post",
                        lambda *a, **k: _ok([{"type": "text", "text": '{"items"'},
                                             {"type": "text", "text": ': []}'}]))
    assert vs._call_chat_completions("https://x.test/v1", "k", {}) == '{"items": []}'


def test_fallback_chain_uses_next_slot_on_failure(slots, monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json["model"]))
        if json["model"] == "m1":
            return _Resp(429, text="limited")
        if json["model"] == "m2":
            return _ok("not json at all")
        return _ok('{"items": [{"name": "Egg", "count": 6, "category": "dairy", '
                   '"freshness": "fresh", "freshness_confidence": "high", "notes": ""}], '
                   '"unidentified": []}')

    monkeypatch.setattr(vs.requests, "post", fake_post)
    out = vs.analyze_image(PNG)
    assert [m for _, m in calls] == ["m1", "m2", "m3"]
    assert calls[2][0] == "https://three.test/v1/chat/completions"
    assert out["items"][0]["name"] == "Egg"


def test_all_slots_fail_raises_last_error(slots, monkeypatch):
    monkeypatch.setattr(vs.requests, "post", lambda *a, **k: _Resp(429))
    with pytest.raises(vs.RateLimitError):
        vs.analyze_image(PNG)


def test_no_key_and_empty_image(monkeypatch):
    with pytest.raises(vs.VisionParseError):
        vs.analyze_image(b"")
    for i in range(1, 9):
        suffix = "" if i == 1 else f"_{i}"
        monkeypatch.delenv(f"VISION_API_KEY{suffix}", raising=False)
        monkeypatch.delenv(f"VISION_MODEL{suffix}", raising=False)
        monkeypatch.delenv(f"VISION_BASE_URL{suffix}", raising=False)
    with pytest.raises(vs.VisionConfigError):
        vs.analyze_image(PNG)
