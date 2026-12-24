"""Score a fridge scan against a hand-written answer key (the scan accuracy test).

Framework-agnostic helpers used by ``scripts/eval_scan.py``. For each test photo the
answer key lists what is really in it::

    {"name": "tomato", "count": 3, "freshness": "use_soon", "accept": ["cherry tomato"]}

and the model's scan is scored on four plain questions:

* **Found** (recall): of the real items, how many did the scan list?
* **Correct** (precision): of the items the scan listed, how many are really there?
* **Count**: for items it found, did it get the number exactly right?
* **Spoilage caught**: of the items that are going off (``use_soon`` / ``spoiled`` in
  the key), how many did the scan flag as ``use_soon`` or ``spoiled``? Plus the
  **false alarms**: fresh items it wrongly flagged.

Names are matched the way the app matches them, through the ingredient normaliser
(so "curd" = "dahi" = "yogurt", "bhindi" = "okra"). A key item also matches when one
name's words contain the other's ("pickle" ~ "mango pickle"), or any of its ``accept``
spellings. Each scanned item can match at most one key item.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

FLAGGED = frozenset({"use_soon", "spoiled"})


def _canon(name: str, normalize: Callable[[str], str] | None) -> str:
    text = " ".join(str(name).lower().split())
    if normalize is not None:
        try:
            text = normalize(text) or text
        except Exception:  # noqa: BLE001 — a matching hiccup must not crash the test
            pass
    return text.replace(" ", "_")


def _stem(word: str) -> str:
    """Crude stem so plurals/forms meet: strawberries~strawberry, pickled~pickle."""
    for suffix in ("ies", "es", "ed", "s", "y", "e"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _names_match(a: str, b: str) -> bool:
    if a == b:
        return True
    wa = {_stem(w) for w in a.split("_") if w}
    wb = {_stem(w) for w in b.split("_") if w}
    return bool(wa and wb) and (wa <= wb or wb <= wa)


def match_items(
    key_items: Sequence[Mapping[str, Any]],
    scanned: Sequence[Mapping[str, Any]],
    normalize: Callable[[str], str] | None = None,
) -> list[tuple[int, int]]:
    """Pair key items with scanned items. Returns ``[(key_index, scan_index), ...]``.

    Exact canonical matches are paired first, then looser word-overlap matches, so a
    precise name is never "used up" by a vaguer one.
    """
    key_names = [
        {_canon(k.get("name", ""), normalize)}
        | {_canon(a, normalize) for a in k.get("accept", [])}
        for k in key_items
    ]
    scan_names = [_canon(s.get("name", ""), normalize) for s in scanned]
    pairs: list[tuple[int, int]] = []
    used_k: set[int] = set()
    used_s: set[int] = set()
    for loose in (False, True):
        for ki, names in enumerate(key_names):
            if ki in used_k:
                continue
            for si, sname in enumerate(scan_names):
                if si in used_s:
                    continue
                hit = sname in names if not loose else any(_names_match(sname, n) for n in names)
                if hit:
                    pairs.append((ki, si))
                    used_k.add(ki)
                    used_s.add(si)
                    break
    return sorted(pairs)


def score_photo(
    key: Mapping[str, Any],
    scan: Mapping[str, Any],
    normalize: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Score one scan against one photo's answer key (raw tallies, not percentages)."""
    key_items = list(key.get("items") or [])
    scanned = list(scan.get("items") or [])
    pairs = match_items(key_items, scanned, normalize)
    matched_k = {k for k, _ in pairs}
    matched_s = {s for _, s in pairs}

    count_right = sum(
        1 for k, s in pairs
        if int(scanned[s].get("count") or 1) == int(key_items[k].get("count") or 1)
    )
    going_off = [i for i, k in enumerate(key_items) if k.get("freshness") in FLAGGED]
    fresh = [i for i, k in enumerate(key_items) if k.get("freshness", "fresh") not in FLAGGED]
    by_key = dict(pairs)
    caught = sum(1 for i in going_off
                 if i in by_key and scanned[by_key[i]].get("freshness") in FLAGGED)
    false_alarms = sum(1 for i in fresh
                       if i in by_key and scanned[by_key[i]].get("freshness") in FLAGGED)
    fresh_found = sum(1 for i in fresh if i in by_key)

    return {
        "key_items": len(key_items),
        "scanned_items": len(scanned),
        "found": len(matched_k),
        "correct": len(matched_s),
        "count_right": count_right,
        "going_off": len(going_off),
        "caught": caught,
        "fresh_found": fresh_found,
        "false_alarms": false_alarms,
        "missed": [key_items[i].get("name") for i in range(len(key_items)) if i not in matched_k],
        "extra": [scanned[i].get("name") for i in range(len(scanned)) if i not in matched_s],
    }


def _pct(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def summarize(scores: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Add up per-photo tallies into the headline percentages."""
    tot: dict[str, int] = {}
    photos = 0
    for s in scores:
        photos += 1
        for field in ("key_items", "scanned_items", "found", "correct", "count_right",
                      "going_off", "caught", "fresh_found", "false_alarms"):
            tot[field] = tot.get(field, 0) + int(s.get(field, 0))
    return {
        "photos": photos,
        "found": _pct(tot.get("found", 0), tot.get("key_items", 0)),
        "correct": _pct(tot.get("correct", 0), tot.get("scanned_items", 0)),
        "count_exact": _pct(tot.get("count_right", 0), tot.get("found", 0)),
        "spoilage_caught": _pct(tot.get("caught", 0), tot.get("going_off", 0)),
        "false_alarm_rate": _pct(tot.get("false_alarms", 0), tot.get("fresh_found", 0)),
        "totals": tot,
    }
