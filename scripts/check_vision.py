"""Health check for the scan models: which configured vision models still work?

Free vision models get retired or go paid-only every few weeks, and when they do the
scan (and Chef, which borrows the same models) quietly stops working. Run this to see
at a glance which slot died and what to replace it with:

    python scripts/check_vision.py              # test with a tiny built-in image
    python scripts/check_vision.py photo.jpg    # test with a real photo

For every configured slot (``VISION_MODEL``, ``VISION_MODEL_2`` … ``_4``) it makes one
real scan call through :mod:`vision_service` and prints OK / FAIL with a plain-English
reason, then lists the vision models OpenRouter currently offers for free.

API keys are read from ``.env`` by the app's own code and are never printed.
"""

from __future__ import annotations

import logging
import os
import struct
import sys
import time
import zlib
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import requests  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

import vision_service  # noqa: E402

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
        return "KEY REJECTED - check this slot's API key in .env."
    if "reach" in text:
        return "UNREACHABLE - network problem or wrong base URL."
    return f"ERROR - {text}"


def check_slots(image: bytes) -> list[tuple[vision_service._Attempt, str | None, float]]:
    """Scan ``image`` once per configured slot. Returns (attempt, error-or-None, seconds)."""
    results = []
    for attempt in vision_service._load_attempts():
        started = time.time()
        error = None
        # Run the real scan code, restricted to this one slot.
        with mock.patch.object(vision_service, "_load_attempts", return_value=[attempt]):
            try:
                vision_service.analyze_image(image)
            except vision_service.VisionServiceError as exc:
                error = explain(exc)
        results.append((attempt, error, time.time() - started))
    return results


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


def main() -> int:
    load_dotenv(os.path.join(ROOT, ".env"))
    logging.disable(logging.CRITICAL)  # the per-slot verdicts below say it all

    if len(sys.argv) > 1:
        with open(sys.argv[1], "rb") as fh:
            image = fh.read()
    else:
        image = tiny_png()

    slots = vision_service._load_attempts()
    if not slots:
        print("No scan model is configured. Set VISION_API_KEY and VISION_MODEL in .env.")
        return 1

    print(f"Testing {len(slots)} scan model(s)...\n")
    results = check_slots(image)
    for number, (attempt, error, seconds) in enumerate(results, start=1):
        host = attempt.base_url.split("//")[-1].split("/")[0]
        verdict = error or "OK"
        print(f"  {number}. {attempt.model}  ({host}, {seconds:.1f}s)\n     {verdict}")

    working = sum(1 for _, error, _ in results if error is None)
    print()
    if working == 0:
        print("SCANNING IS DOWN: no model works. Replace the GONE ones in .env.")
    elif working < len(results):
        print(f"Scanning works ({working}/{len(results)} models OK), but replace the failing ones.")
    else:
        print("All good: every scan model works.")

    free = free_openrouter_vision_models()
    if free:
        print("\nFree OpenRouter vision models available today (copy one into .env):")
        for model_id in free:
            print(f"  {model_id}")
    return 0 if working else 1


if __name__ == "__main__":
    sys.exit(main())
