"""Run-out forecast: how fast the household goes through each item, from scan to scan.

Every scan is a snapshot of the fridge. Comparing snapshots over time shows what was used
up: 12 eggs on Monday, 6 on Wednesday means about 3 eggs a day. From that pace and what's
left now, the agent predicts **when each item will run out** and can suggest restocking it
before it does.

The rule is simple and explainable:

* per item, add up every *drop* in count between consecutive scans that both saw it (a
  rise means the user bought more, so it's ignored; a scan that doesn't list the item is
  skipped, because scans miss things and absence isn't proof it was used up);
* divide by the days between the first and last scan that saw the item, giving a daily pace;
* ``days_left = on hand now / daily pace``.

Nothing is predicted from less than ``min_days`` of history or fewer than two drops'
worth of usage, so one odd scan can't trigger a forecast. Framework-agnostic: rows in,
plain dicts out; pass ``now`` for deterministic results.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

WINDOW_DAYS = 21       # how far back scans count
MIN_DAYS = 1.0         # least history (days between first and last scan) to forecast from
MIN_USED = 2           # least total units used before a pace is trusted
SOON_DAYS = 3          # "running out soon" horizon


def _parse(ts: Any) -> datetime | None:
    try:
        return datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def forecast(
    history: Iterable[Mapping[str, Any]],
    on_hand: Mapping[str, int] | None = None,
    *,
    normalize: Callable[[str], str],
    now: datetime | None = None,
    window_days: int = WINDOW_DAYS,
    min_days: float = MIN_DAYS,
    min_used: int = MIN_USED,
) -> dict[str, dict[str, Any]]:
    """Daily pace and days left per item token.

    Args:
        history: Rows ``{scan_id, created_at, name, count}`` (see
            :func:`storage.scan_item_history`), any order.
        on_hand: ``{token: units}`` left right now (e.g. the current inventory after
            cooking). Defaults to the latest scan's counts.
        normalize: Maps a display name to its ingredient token.

    Returns:
        ``{token: {token, name, per_day, on_hand, days_left, used, days_observed}}`` for
        items with a trustworthy pace.
    """
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=window_days)

    scans: dict[Any, dict[str, Any]] = {}
    for row in history:
        when = _parse(row.get("created_at"))
        if when is None or when < cutoff:
            continue
        scan = scans.setdefault(row.get("scan_id"), {"when": when, "counts": {}, "names": {}})
        name = str(row.get("name") or "").strip()
        token = normalize(name) if name else ""
        if not token:
            continue
        try:
            count = max(0, int(row.get("count") or 1))
        except (TypeError, ValueError):
            count = 1
        scan["counts"][token] = scan["counts"].get(token, 0) + count
        scan["names"].setdefault(token, name)

    ordered = sorted(scans.values(), key=lambda s: s["when"])
    if len(ordered) < 2:
        return {}

    tokens = {t for s in ordered for t in s["counts"]}
    result: dict[str, dict[str, Any]] = {}
    for token in tokens:
        first_seen = next(i for i, s in enumerate(ordered) if token in s["counts"])
        used = 0
        prev = ordered[first_seen]["counts"][token]
        last_seen = ordered[first_seen]["when"]
        for scan in ordered[first_seen + 1:]:
            if token not in scan["counts"]:
                continue  # scans miss things; absence is not proof it was used up
            current = scan["counts"][token]
            if current < prev:
                used += prev - current
            prev = current
            last_seen = scan["when"]
        days = (last_seen - ordered[first_seen]["when"]).total_seconds() / 86400
        if used < min_used or days < min_days:
            continue
        per_day = used / days
        left = (on_hand or {}).get(token, prev) if on_hand is not None else prev
        name = next(s["names"][token] for s in reversed(ordered) if token in s["names"])
        result[token] = {
            "token": token,
            "name": name,
            "per_day": round(per_day, 2),
            "on_hand": int(left),
            "days_left": round(left / per_day, 1) if per_day > 0 else None,
            "used": used,
            "days_observed": round(days, 1),
        }
    return result


def on_hand_counts(items: Iterable[Mapping[str, Any]], normalize: Callable[[str], str]) -> dict[str, int]:
    """``{token: units}`` from inventory items (counts default to 1)."""
    totals: dict[str, int] = {}
    for item in items or []:
        token = normalize(str(item.get("name") or ""))
        if not token:
            continue
        try:
            count = max(0, int(item.get("count") or 1))
        except (TypeError, ValueError):
            count = 1
        totals[token] = totals.get(token, 0) + count
    return totals


def running_out(
    forecasts: Mapping[str, Mapping[str, Any]], *, within_days: float = SOON_DAYS
) -> list[dict[str, Any]]:
    """Items predicted to run out within ``within_days``, soonest first."""
    soon = [dict(f) for f in forecasts.values()
            if f.get("days_left") is not None and f["days_left"] <= within_days]
    soon.sort(key=lambda f: (f["days_left"], f["name"].lower()))
    return soon


def pace_text(f: Mapping[str, Any]) -> str:
    """'About 3 a day, so about 2 days left' — plain English for one forecast."""
    per_day = float(f.get("per_day") or 0)
    pace = f"about {per_day:g} a day" if per_day >= 1 else f"about 1 every {1 / per_day:.0f} days"
    left = f.get("days_left")
    if left is None:
        return f"You use {pace}."
    if left < 1:
        return f"You use {pace}, so it will run out today."
    days = round(left)
    return f"You use {pace}, so it runs out in about {days} day{'' if days == 1 else 's'}."
