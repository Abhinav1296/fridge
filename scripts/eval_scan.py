"""Scan accuracy test: run every configured vision model on the test photos and score it.

    python scripts/eval_scan.py                 # normal scan
    python scripts/eval_scan.py --deep          # with the "deep freshness check" prompt
    python scripts/eval_scan.py --slots 1,4     # only some model slots

Photos are read from ``images/test/`` and compared with ``data/scan_eval/answer_key.json``
(see :mod:`scaneval` for how each scan is scored). Each photo is prepared the way the
app prepares an upload (EXIF-rotated, longest side 1600 px, JPEG). Models run side by
side; photos run one after another per model, to stay inside free-tier rate limits.

Results go to ``data/scan_eval/results[-deep].json``: model names and numbers only.
API keys are read from ``.env`` by the app's own code and are never printed or saved.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dotenv import load_dotenv  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

import recommender  # noqa: E402
import scaneval  # noqa: E402
import vision_service  # noqa: E402
from vision_health import explain, scan_slot  # noqa: E402

MAX_DIMENSION = 1600  # same as the app's upload downscale
JPEG_QUALITY = 85


def prepare(path: str) -> bytes:
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((MAX_DIMENSION, MAX_DIMENSION))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=JPEG_QUALITY)
        return out.getvalue()


def _scan_with_retry(attempt, image: bytes, deep: bool, retries: int, wait: float) -> dict:
    """Free tiers rate-limit bursts: on a 429, wait and try again a few times."""
    for tries_left in range(retries, -1, -1):
        try:
            return scan_slot(attempt, image, deep=deep)
        except vision_service.RateLimitError:
            if not tries_left:
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")  # pragma: no cover


def run_model(label: str, attempt, photos: list[tuple[str, bytes]], key: dict, deep: bool,
              pause: float = 0.0, retries: int = 3):
    """Scan every photo with one model. Returns (summary, per-photo details)."""
    scores, details, seconds, failures = [], [], [], 0
    for n, (name, image) in enumerate(photos):
        if n and pause:
            time.sleep(pause)
        started = time.time()
        try:
            scan = _scan_with_retry(attempt, image, deep, retries, max(pause, 20.0))
        except vision_service.VisionServiceError as exc:
            failures += 1
            details.append({"photo": name, "error": explain(exc)})
            print(f"  {label}: {name} FAILED ({explain(exc)})", flush=True)
            continue
        took = time.time() - started
        seconds.append(took)
        score = scaneval.score_photo(key[name], scan, recommender.normalize_ingredient)
        scores.append(score)
        details.append({"photo": name, "seconds": round(took, 1), **score,
                        "scan": [{k: i.get(k) for k in ("name", "count", "freshness")}
                                 for i in scan.get("items", [])],
                        "unidentified": [u.get("description") for u in scan.get("unidentified", [])]})
        print(f"  {label}: {name} found {score['found']}/{score['key_items']} "
              f"in {took:.0f}s", flush=True)
    summary = scaneval.summarize(scores)
    summary["failed_calls"] = failures
    summary["avg_seconds"] = round(sum(seconds) / len(seconds), 1) if seconds else None
    return summary, details


def _fmt(value) -> str:
    return "  -  " if value is None else f"{value * 100:5.1f}%"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--photos", default=os.path.join(ROOT, "images", "test"))
    parser.add_argument("--key", default=os.path.join(ROOT, "data", "scan_eval", "answer_key.json"))
    parser.add_argument("--deep", action="store_true", help="use the deep freshness prompt")
    parser.add_argument("--slots", help="comma-separated slot numbers, e.g. 1,4 (default: all)")
    parser.add_argument("--out", help="results file (default data/scan_eval/results[-deep].json)")
    parser.add_argument("--rescore", metavar="RESULTS",
                        help="re-grade the scans saved in a results file (no model calls)")
    parser.add_argument("--pause", type=float, default=15.0,
                        help="seconds between photos per model, to stay under free-tier limits")
    args = parser.parse_args()

    load_dotenv(os.path.join(ROOT, ".env"))
    logging.disable(logging.CRITICAL)

    with open(args.key, encoding="utf-8") as handle:
        key = json.load(handle)["photos"]
    if args.rescore:
        return rescore(args.rescore, key)
    photos = []
    for name in sorted(key):
        path = os.path.join(args.photos, name)
        if os.path.exists(path):
            photos.append((name, prepare(path)))
        else:
            print(f"(skipping {name}: not found in {args.photos})")
    if not photos:
        print("No test photos found.")
        return 1

    attempts = vision_service._load_attempts()
    infos = vision_service.configured_models()
    wanted = {int(s) for s in args.slots.split(",")} if args.slots else None
    models = [(i, a, info) for i, (a, info) in enumerate(zip(attempts, infos), start=1)
              if wanted is None or i in wanted]
    if not models:
        print("No vision models configured.")
        return 1
    print(f"Testing {len(models)} model(s) on {len(photos)} photo(s)"
          f"{' with the deep freshness check' if args.deep else ''}...")

    def job(entry):
        slot, attempt, info = entry
        label = f"slot {slot} ({info['model']})"
        summary, details = run_model(label, attempt, photos, key, args.deep, args.pause)
        return {"slot": slot, "model": info["model"], "provider": info["provider"],
                **summary, "photos_detail": details}

    with ThreadPoolExecutor(max_workers=len(models)) as pool:
        results = list(pool.map(job, models))

    print_table(results)
    out = args.out or os.path.join(
        ROOT, "data", "scan_eval", f"results{'-deep' if args.deep else ''}.json")
    save(out, args.deep, [n for n, _ in photos], key, results)
    return 0


def rescore(path: str, key: dict) -> int:
    """Grade the scans stored in a results file again against the current key/matcher."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    for model in data["models"]:
        scores = []
        for detail in model["photos_detail"]:
            if "scan" not in detail or detail["photo"] not in key:
                continue
            score = scaneval.score_photo(key[detail["photo"]], {"items": detail["scan"]},
                                         recommender.normalize_ingredient)
            detail.update(score)
            scores.append(score)
        summary = scaneval.summarize(scores)
        summary["failed_calls"] = model.get("failed_calls", 0)
        summary["avg_seconds"] = model.get("avg_seconds")
        model.update(summary)
    print_table(data["models"])
    save(path, data.get("deep", False), data["photos"], key, data["models"], data.get("date"))
    return 0


def save(out: str, deep: bool, photo_names: list[str], key: dict, results: list,
         date: str | None = None) -> None:
    drafts = sum(1 for p in key.values() if p.get("status") != "checked")
    with open(out, "w", encoding="utf-8") as handle:
        json.dump({
            "date": date or dt.date.today().isoformat(), "deep": deep,
            "photos": photo_names, "answer_key_drafts": drafts, "models": results,
        }, handle, indent=1, ensure_ascii=False)
        handle.write("\n")
    print(f"\nSaved {os.path.relpath(out, ROOT)}")


def print_table(results: list) -> None:
    print()
    print(f"{'slot':<5}{'model':<48}{'found':>8}{'correct':>9}{'count':>8}"
          f"{'spoilage':>10}{'false alarm':>13}{'fails':>7}{'secs':>7}")
    for r in results:
        print(f"{r['slot']:<5}{r['model'][:46]:<48}{_fmt(r['found']):>8}{_fmt(r['correct']):>9}"
              f"{_fmt(r['count_exact']):>8}{_fmt(r['spoilage_caught']):>10}"
              f"{_fmt(r['false_alarm_rate']):>13}{r['failed_calls']:>7}"
              f"{(r['avg_seconds'] or 0):>7.0f}")


if __name__ == "__main__":
    raise SystemExit(main())
