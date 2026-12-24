"""Health check for the scan models: which configured vision models still work?

Free vision models get retired or go paid-only every few weeks, and when they do the scan
(and Chef, which borrows the same models) quietly stops working. This module tests every
configured slot (``VISION_MODEL``, ``VISION_MODEL_2`` … ``_4``) with one real scan call and
says, in plain English, which one died and why.

Two callers share it:

* ``scripts/check_vision.py`` — run by hand on a laptop (reads ``.env``);
* ``GET /api/cron/vision-health`` — run weekly by the GitHub schedule against the live site
  (reads the host's env vars), which alerts on Telegram when a model has died.

The per-slot check sends exactly the request :func:`vision_service.analyze_image` sends, but
to one slot at a time and without touching module state, so it is safe to run while real
scans are being served. ``vision_service`` itself is left unchanged. API keys are never
returned, printed or logged. Framework-agnostic: no Flask imports.
"""

from __future__ import annotations

import struct
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import requests

import vision_service

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"


def tiny_png(size: int = 32) -> bytes:
    """A small solid light-grey PNG, built without any imaging library."""
    raw = b"".join(b"\x00" + b"\xdd\xdd\xdd" * size for _ in range(size))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def explain(exc: Exception) -> str:
    """Turn a vision-service failure into a plain-English verdict with the fix."""
    text = str(exc)
    if isinstance(exc, vision_service.RateLimitError):
        return "BUSY - rate limited right now (or today's free quota is used up). Try later."
    if isinstance(exc, vision_service.VisionParseError):
        return "REPLIED BADLY - the model answered but not in the format we need. Replace it."
    if "HTTP 404" in text:
        return "GONE - this model was retired or went paid-only. Replace it (see list below)."
    if "API key" in text:
        return "KEY REJECTED - check this slot's API key."
    if "reach" in text:
        return "UNREACHABLE - network problem or wrong base URL."
    return f"ERROR - {text}"


def check_slot(attempt: vision_service._Attempt, image: bytes) -> None:
    """One real scan call to one slot; raises the vision service's error if it fails."""
    scan_slot(attempt, image)


def scan_slot(attempt: vision_service._Attempt, image: bytes, *, deep: bool = False) -> dict:
    """Scan ``image`` with one slot only and return the normalized inventory.

    Mirrors the request :func:`vision_service.analyze_image` builds (same prompts, same
    parsing), aimed at this single slot. Used by the health check and the accuracy test.
    """
    prompt = vision_service._USER_PROMPT + (vision_service._DEEP_PROMPT if deep else "")
    payload = {
        "model": attempt.model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": vision_service._SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url",
                     "image_url": {"url": vision_service._to_data_url(image)}},
                ],
            },
        ],
    }
    content = vision_service._call_chat_completions(attempt.base_url, attempt.api_key, payload)
    return vision_service._normalize(vision_service._parse_model_json(content))


def check_slots(image: bytes) -> list[tuple[vision_service._Attempt, str | None, float]]:
    """Test every configured slot (in parallel). Returns (attempt, error-or-None, seconds)."""
    slots = vision_service._load_attempts()

    def run(attempt: vision_service._Attempt) -> tuple[vision_service._Attempt, str | None, float]:
        started = time.time()
        try:
            check_slot(attempt, image)
        except vision_service.VisionServiceError as exc:
            return attempt, explain(exc), time.time() - started
        return attempt, None, time.time() - started

    if not slots:
        return []
    with ThreadPoolExecutor(max_workers=len(slots)) as pool:
        return list(pool.map(run, slots))


def free_openrouter_vision_models() -> list[str]:
    """Model ids OpenRouter currently serves for free that accept images (public list)."""
    try:
        data = requests.get(OPENROUTER_MODELS_URL, timeout=20).json().get("data", [])
    except (requests.RequestException, ValueError):
        return []
    found = []
    for model in data:
        modalities = (model.get("architecture") or {}).get("input_modalities") or []
        free = model["id"].endswith(":free") or model["id"] == "openrouter/free"
        if free and "image" in modalities:
            found.append(model["id"])
    return sorted(found)


def report(image: bytes | None = None, *, list_free: bool = True) -> dict[str, Any]:
    """Check every slot and summarise: safe to return over HTTP (no keys, no URLs' paths)."""
    results = check_slots(image or tiny_png())
    slots = [
        {
            "slot": number,
            "model": attempt.model,
            "host": attempt.base_url.split("//")[-1].split("/")[0],
            "ok": error is None,
            "verdict": error or "OK",
            "seconds": round(seconds, 1),
        }
        for number, (attempt, error, seconds) in enumerate(results, start=1)
    ]
    working = sum(1 for s in slots if s["ok"])
    return {
        "total": len(slots),
        "working": working,
        "all_ok": bool(slots) and working == len(slots),
        "scanning_works": working > 0,
        "slots": slots,
        "free_models": free_openrouter_vision_models() if list_free and working < len(slots)
        else [],
    }
