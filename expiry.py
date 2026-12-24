"""Expiry calendar: what needs eating on which day over the next week or two.

Two sources:

* **Tracked items** (perishables with a real use-by date, incl. leftovers) go on that date.
* **Scanned items** get an *estimated* date: the scan day plus a typical fridge life for that
  kind of food, shortened by what the scan saw (ripe → 2 days, use soon → 1, spoiled → today).
  These are marked ``estimated`` so the UI can say so. Packaged goods and drinks with no
  visible freshness are left off rather than guessed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, timedelta
from typing import Any

# Typical days in a home fridge once bought (rough, conservative household guidance).
_TYPICAL_DAYS: dict[str, int] = {
    "spinach": 3, "methi": 3, "coriander": 3, "mint": 3, "lettuce": 3, "spring_onion": 4,
    "strawberry": 3, "berries": 3, "mushroom": 4, "banana": 4, "milk": 3, "paneer": 4,
    "curd": 4, "yogurt": 5, "cream": 5, "chicken": 2, "mutton": 2, "fish": 1, "prawn": 1,
    "egg": 14, "butter": 21, "cheese": 14, "ghee": 60, "carrot": 14, "cabbage": 10,
    "potato": 21, "onion": 21, "garlic": 21, "ginger": 14, "apple": 21, "orange": 14,
    "lemon": 14, "capsicum": 6, "tomato": 5, "cucumber": 5, "cauliflower": 6, "okra": 3,
    "eggplant": 5, "peas": 4, "beans": 5, "mango": 4, "papaya": 3, "grapes": 5,
}
_CATEGORY_DAYS = {"vegetable": 5, "fruit": 5, "dairy": 5, "other": 4}
_SKIP_CATEGORIES = {"beverage", "packaged"}
_FRESHNESS_CAP = {"spoiled": 0, "use_soon": 1, "ripe": 2}


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def estimate_days(token: str, category: str | None, freshness: str | None) -> int | None:
    """Days until a scanned item should be eaten, or None when we shouldn't guess."""
    freshness = freshness or "unknown"
    if freshness in _FRESHNESS_CAP:
        cap = _FRESHNESS_CAP[freshness]
        base = _TYPICAL_DAYS.get(token, _CATEGORY_DAYS.get(category or "other", 4))
        return min(cap, base)
    if token in _TYPICAL_DAYS:
        return _TYPICAL_DAYS[token]
    if (category or "other") in _SKIP_CATEGORIES:
        return None
    if freshness == "unknown":
        return None
    return _CATEGORY_DAYS.get(category or "other", 4)


def build(
    scan: Mapping[str, Any] | None,
    perishables: Iterable[Mapping[str, Any]],
    today: date,
    *,
    normalize: Callable[[str], str] | None = None,
    horizon: int = 7,
) -> dict[str, Any]:
    """Calendar for ``today`` .. ``today + horizon - 1`` plus overdue and later counts."""
    entries: list[dict[str, Any]] = []
    for p in perishables:
        due = _parse_date(p.get("use_by"))
        if due is None:
            continue
        entries.append({"name": str(p.get("name", "")).strip() or "Item", "date": due,
                        "source": "tracked", "estimated": False, "id": p.get("id")})

    tracked_names = {e["name"].lower() for e in entries}
    scan_day = _parse_date((scan or {}).get("created_at")) or today
    for item in (scan or {}).get("items", []) or []:
        name = str(item.get("name", "")).strip()
        if not name or name.lower() in tracked_names:
            continue
        token = name.lower()
        if normalize is not None:
            try:
                token = normalize(name) or token
            except Exception:  # noqa: BLE001 — never fail the calendar on one name
                pass
        days = estimate_days(token, item.get("category"), item.get("freshness"))
        if days is None:
            continue
        due = scan_day + timedelta(days=days)
        if item.get("freshness") in _FRESHNESS_CAP:
            due = max(due, today) if item.get("freshness") != "spoiled" else min(due, today)
        entries.append({"name": name, "date": due, "source": "scan", "estimated": True,
                        "freshness": item.get("freshness")})

    end = today + timedelta(days=horizon - 1)
    days_out = []
    for offset in range(horizon):
        day = today + timedelta(days=offset)
        items = sorted((e for e in entries if e["date"] == day), key=lambda e: e["name"].lower())
        days_out.append({
            "date": day.isoformat(),
            "label": "Today" if offset == 0 else "Tomorrow" if offset == 1 else day.strftime("%a %d"),
            "items": [_public(e) for e in items],
        })
    overdue = sorted((e for e in entries if e["date"] < today), key=lambda e: e["date"])
    later = [e for e in entries if e["date"] > end]
    return {
        "today": today.isoformat(),
        "days": days_out,
        "overdue": [_public(e) for e in overdue],
        "later_count": len(later),
        "estimated_note": "Dates for scanned items are estimates from typical fridge life "
                          "and what the scan saw. Tracked items use their real use-by date.",
    }


def _public(entry: Mapping[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in entry.items() if k != "date" and v is not None}
    out["date"] = entry["date"].isoformat()
    return out
