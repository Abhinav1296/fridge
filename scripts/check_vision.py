"""Health check for the scan models: which configured vision models still work?

Free vision models get retired or go paid-only every few weeks, and when they do the
scan (and Chef, which borrows the same models) quietly stops working. Run this to see
at a glance which slot died and what to replace it with:

    python scripts/check_vision.py              # test with a tiny built-in image
    python scripts/check_vision.py photo.jpg    # test with a real photo

For every configured slot (``VISION_MODEL``, ``VISION_MODEL_2`` … ``_4``) it makes one
real scan call and prints OK / FAIL with a plain-English reason, then lists the vision
models OpenRouter currently offers for free. The checking itself lives in
:mod:`vision_health` (the live site runs the same check weekly).

API keys are read from ``.env`` by the app's own code and are never printed.
"""

from __future__ import annotations

import logging
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dotenv import load_dotenv  # noqa: E402

import vision_service  # noqa: E402
from vision_health import (  # noqa: E402,F401 — re-exported for callers/tests
    check_slots,
    explain,
    free_openrouter_vision_models,
    tiny_png,
)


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
