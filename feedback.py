"""Learning from the user's Confirm / Cancel taps.

Every suggestion Chef files (throw this out, cook that, buy these) ends up confirmed,
cancelled or expired in the actions table. That history is a direct signal of what this
household actually wants, so the agent learns from it:

* a suggestion the user has **said no to at least twice** (and more often than yes) in the
  last ``window_days`` is **rejected**: the watcher stops filing it, and Chef is told about it;
* everything learned is listed in plain English ("You said no to throwing out curd 2 times")
  so the user can see why Chef behaves the way it does, and reset it.

Deterministic and framework-agnostic: actions in, plain dicts out.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

RESET_KEY = "feedback_reset_at"   # app_state key: ignore taps before this time
WINDOW_DAYS = 30
MIN_NOS = 2

DONE, CANCELLED = "done", "cancelled"

# kind -> how a rejected suggestion reads in the "learned" list
_VERB = {"discard": "throwing out", "cook": "cooking", "buy": "buying"}


def _parse(ts: Any) -> datetime | None:
    try:
        return datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def _subjects(action: Mapping[str, Any], normalize: Callable[[str], str]) -> list[tuple[str, str, str]]:
    """``(kind, key, display name)`` for each thing an action suggested."""
    tool = str(action.get("tool") or "")
    args = action.get("arguments") or {}
    items = args.get("items") if isinstance(args, Mapping) else None
    names = [str(i.get("name")) for i in items or [] if isinstance(i, Mapping) and i.get("name")]
    if tool == "discard_items":
        return [("discard", normalize(n), n) for n in names]
    if tool == "add_shopping":
        return [("buy", normalize(n), n) for n in names]
    if tool == "cook_meal":
        title = str(args.get("title") or "").strip() if isinstance(args, Mapping) else ""
        return [("cook", title.lower(), title)] if title else []
    return []


def learn(
    actions: Iterable[Mapping[str, Any]],
    *,
    normalize: Callable[[str], str],
    now: datetime | None = None,
    window_days: int = WINDOW_DAYS,
    since: str | None = None,
) -> dict[tuple[str, str], dict[str, Any]]:
    """Tally yes/no per suggestion over the recent window (and after ``since``, if set)."""
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=window_days)
    reset = _parse(since) if since else None
    stats: dict[tuple[str, str], dict[str, Any]] = {}
    for action in actions:
        status = action.get("status")
        if status not in (DONE, CANCELLED):
            continue
        when = _parse(action.get("resolved_at") or action.get("created_at"))
        if when is None or when < cutoff or (reset and when <= reset):
            continue
        for kind, key, name in _subjects(action, normalize):
            if not key:
                continue
            row = stats.setdefault((kind, key), {"kind": kind, "key": key, "name": name,
                                                 "said_yes": 0, "said_no": 0})
            row["said_yes" if status == DONE else "said_no"] += 1
    return stats


def rejected(stats: Mapping[tuple[str, str], Mapping[str, Any]]) -> set[tuple[str, str]]:
    """Suggestions the household keeps turning down."""
    return {key for key, row in stats.items()
            if row["said_no"] >= MIN_NOS and row["said_no"] > row["said_yes"]}


def is_rejected(rejects: set[tuple[str, str]], kind: str, key: str) -> bool:
    return (kind, str(key).lower() if kind == "cook" else key) in rejects


def describe(stats: Mapping[tuple[str, str], Mapping[str, Any]]) -> list[dict[str, Any]]:
    """What Chef learned, most decisive first, as plain-English rows."""
    rejects = rejected(stats)
    rows = []
    for key, row in stats.items():
        if key not in rejects:
            continue
        verb = _VERB.get(row["kind"], row["kind"])
        times = row["said_no"]
        rows.append({
            "kind": row["kind"], "name": row["name"], "said_no": times,
            "said_yes": row["said_yes"],
            "text": f"You said no to {verb} {row['name']} {times} times, so Chef stops suggesting it.",
        })
    rows.sort(key=lambda r: (-r["said_no"], r["name"].lower()))
    return rows


def summary(stats: Mapping[tuple[str, str], Mapping[str, Any]]) -> str:
    """One line for the agent's system prompt ('' when nothing was learned)."""
    rows = describe(stats)
    if not rows:
        return ""
    parts = [f"{_VERB.get(r['kind'], r['kind'])} {r['name']}" for r in rows[:6]]
    return "The household keeps saying no to: " + "; ".join(parts) + ". Don't suggest these."
