"""Combine several fridge photos into one inventory, and apply learned name corrections.

Framework-agnostic helpers used by the ``/analyze`` route:

* :func:`merge_scans` — the same fridge photographed from a few angles (door, shelves,
  crisper) gives overlapping item lists. Items are matched by their *canonical* ingredient
  (so "Tomatoes" and "tomato" are one item). The **largest** count seen in any one photo is
  kept, rather than the sum, because overlapping shots usually show the same items again.
  For freshness the **worst** state any photo saw wins: if one angle shows mould, the item
  is flagged, which is the safer call for food.
* :func:`apply_corrections` — when the user renames a scanned item (e.g. the model said
  "red bell pepper", they fixed it to "capsicum"), that fix is remembered and applied to
  every later scan automatically.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

# Worst first. "unknown" ranks below every real observation so it never hides one.
_FRESHNESS_SEVERITY = {"spoiled": 4, "use_soon": 3, "ripe": 2, "fresh": 1, "unknown": 0}
_CONFIDENCE_RANK = {"high": 2, "medium": 1, "low": 0}

MAX_CORRECTIONS = 300


def _key(name: str, normalize: Callable[[str], str] | None) -> str:
    text = " ".join(str(name).lower().split())
    if normalize is None:
        return text
    try:
        return normalize(text) or text
    except Exception:  # noqa: BLE001 — a matching hiccup must never lose an item
        return text


def merge_scans(
    results: Iterable[Mapping[str, Any]],
    normalize: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Merge per-photo ``{"items", "unidentified"}`` results into one inventory.

    A single photo is returned as the model listed it (two different onions stay two
    lines). Across photos, items with the same canonical ingredient are matched: within
    one photo their counts add up, and across photos the largest per-photo count is kept.
    """
    results = list(results)
    if len(results) <= 1:
        only = results[0] if results else {}
        return {"items": [dict(i) for i in only.get("items") or []],
                "unidentified": [dict(u) for u in only.get("unidentified") or []]}
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    unidentified: list[dict[str, Any]] = []
    seen_unidentified: set[str] = set()
    photos = 0

    for result in results:
        photos += 1
        # Same ingredient listed twice in ONE photo (shelf + crisper) → add the counts.
        per_photo: dict[str, dict[str, Any]] = {}
        for item in result.get("items") or []:
            key = _key(item.get("name", ""), normalize)
            if not key:
                continue
            if key in per_photo:
                seen = per_photo[key]
                seen["count"] = int(seen.get("count") or 1) + int(item.get("count") or 1)
                if _FRESHNESS_SEVERITY.get(item.get("freshness", "unknown"), 0) > \
                        _FRESHNESS_SEVERITY.get(seen.get("freshness", "unknown"), 0):
                    seen["freshness"] = item.get("freshness")
                    seen["freshness_confidence"] = item.get("freshness_confidence")
            else:
                per_photo[key] = dict(item)
        for key, item in per_photo.items():
            current = merged.get(key)
            if current is None:
                merged[key] = {**item, "seen_in": 1}
                order.append(key)
                continue
            current["seen_in"] += 1
            current["count"] = max(int(current.get("count") or 1), int(item.get("count") or 1))
            new_sev = _FRESHNESS_SEVERITY.get(item.get("freshness", "unknown"), 0)
            old_sev = _FRESHNESS_SEVERITY.get(current.get("freshness", "unknown"), 0)
            if new_sev > old_sev:
                current["freshness"] = item.get("freshness")
                current["freshness_confidence"] = item.get("freshness_confidence")
                if item.get("notes"):
                    current["notes"] = item["notes"]
            elif new_sev == old_sev and _CONFIDENCE_RANK.get(
                item.get("freshness_confidence"), 0
            ) > _CONFIDENCE_RANK.get(current.get("freshness_confidence"), 0):
                current["freshness_confidence"] = item.get("freshness_confidence")
            if not current.get("notes") and item.get("notes"):
                current["notes"] = item["notes"]
        for entry in result.get("unidentified") or []:
            desc = " ".join(str(entry.get("description", "")).lower().split())
            if desc and desc not in seen_unidentified:
                seen_unidentified.add(desc)
                unidentified.append(dict(entry))

    items = [merged[k] for k in order]
    if photos <= 1:
        for item in items:
            item.pop("seen_in", None)
    return {"items": items, "unidentified": unidentified}


def apply_corrections(
    result: Mapping[str, Any], corrections: Mapping[str, str] | None
) -> tuple[dict[str, Any], int]:
    """Rename items the user has corrected before. Returns ``(result, n_renamed)``."""
    if not corrections:
        return dict(result), 0
    renamed = 0
    items = []
    for item in result.get("items") or []:
        key = " ".join(str(item.get("name", "")).lower().split())
        fixed = corrections.get(key)
        if fixed and fixed.lower() != key:
            items.append({**item, "name": fixed, "corrected_from": item.get("name")})
            renamed += 1
        else:
            items.append(dict(item))
    return {**result, "items": items}, renamed


def learn_corrections(
    existing: Mapping[str, str] | None, pairs: Iterable[tuple[str, str]]
) -> dict[str, str]:
    """Add ``(model_name, user_name)`` pairs to the correction map (newest wins, capped)."""
    out = dict(existing or {})
    for original, fixed in pairs:
        src = " ".join(str(original).lower().split())[:60]
        dst = " ".join(str(fixed).split())[:60]
        if not src or not dst or src == dst.lower():
            continue
        out.pop(src, None)
        out[src] = dst
    while len(out) > MAX_CORRECTIONS:
        out.pop(next(iter(out)))
    return out
