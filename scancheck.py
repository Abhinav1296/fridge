"""Scan checks: a second look at unsure items, and scans that don't add up.

Two ways the agent checks a scan before trusting it.

**1. Double-check unsure items.** A scan can be unsure: it lists something vaguely
("herbs", "leafy greens", "cheese"), leaves things it couldn't name in ``unidentified``,
or flags food as going off with low confidence. :func:`needs_second_look` spots that;
the web layer then asks a second model, using the careful deep-freshness prompt, and
:func:`merge_second_look` compares the two answers:

* both agree → the item is marked double-checked (``freshness_confidence: high``);
* the second look names a vague item precisely → it's renamed ("herbs" → "coriander");
* the second look names things the first couldn't → they replace "couldn't identify" rows;
* the second look spots spoilage the first missed → it's flagged (the deep check caught
  more spoilage in the accuracy test, with no false alarms);
* the looks disagree on spoilage the first flagged → the user is asked, not guessed for.

**2. Catch scans that don't add up.** Since the last scan the user may have cooked with,
or thrown out, some items. :func:`find_mismatches` compares that log with the new scan:
"you threw out the butter, but the scan still shows butter" or "you cooked with 6 eggs,
but the scan still shows 12". Each mismatch gets a confirm-gated fix that takes the
difference off the fridge.

Deterministic and framework-agnostic: plain dicts in, plain dicts out.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import scaneval

CORRECTION_NOTE = "Scan correction"  # consumption note for confirmed scan fixes
TIME_BUDGET_S = 40.0   # skip the second look if the first one already took this long
READ_TIMEOUT_S = 30   # each second-look model try gets at most this long to answer
FLAGGED = scaneval.FLAGGED

# Names too vague to cook from: worth a second look.
VAGUE_NAMES = frozenset({
    "herb", "herbs", "fresh herbs", "greens", "leafy greens", "leafy vegetables",
    "vegetable", "vegetables", "veggies", "mixed vegetables", "fruit", "fruits",
    "cheese", "sauce", "condiment", "condiments", "container", "jar", "bottle", "box",
    "packet", "pack", "food", "leftovers", "leftover food", "grains", "jar of grains",
    "dairy", "produce", "item", "unknown", "something", "beverage", "drink",
})


def enabled() -> bool:
    """The double-check is on unless ``SCAN_DOUBLE_CHECK=0``."""
    return os.getenv("SCAN_DOUBLE_CHECK", "1").strip() != "0"


def _clean(name: Any) -> str:
    return " ".join(str(name or "").lower().split())


def is_vague(name: Any) -> bool:
    return _clean(name) in VAGUE_NAMES


def needs_second_look(result: Mapping[str, Any]) -> list[str]:
    """Why this scan is worth double-checking (empty list: it isn't)."""
    reasons: list[str] = []
    unidentified = list(result.get("unidentified") or [])
    if unidentified:
        n = len(unidentified)
        reasons.append(f"{n} thing{'' if n == 1 else 's'} it couldn't name")
    items = list(result.get("items") or [])
    vague = [str(i.get("name")) for i in items if is_vague(i.get("name"))]
    if vague:
        reasons.append(f"vague name{'' if len(vague) == 1 else 's'}: {', '.join(vague[:4])}")
    unsure = [str(i.get("name")) for i in items
              if i.get("freshness") in FLAGGED and i.get("freshness_confidence") != "high"]
    if unsure:
        reasons.append(f"not sure {', '.join(unsure[:4])} {'is' if len(unsure) == 1 else 'are'} "
                       "going off")
    return reasons


def merge_second_look(
    first: Mapping[str, Any],
    second: Mapping[str, Any],
    normalize: Callable[[str], str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Combine a scan with its second look; return ``(scan, report)``.

    The first scan stays the base: its items and counts are kept, and the second look can
    only confirm, rename, flag, or fill in "couldn't identify" rows. It never deletes items.
    """
    items = [dict(i) for i in first.get("items") or []]
    unidentified = [dict(u) for u in first.get("unidentified") or []]
    others = [dict(i) for i in second.get("items") or []]
    report: dict[str, Any] = {"confirmed": [], "renamed": [], "resolved": [], "flagged": [],
                              "disagreed": []}

    pairs = scaneval.match_items(items, others, normalize)
    matched_first = {i for i, _ in pairs}
    matched_second = {j for _, j in pairs}

    for i, j in pairs:
        mine, theirs = items[i], others[j]
        if is_vague(mine.get("name")) and not is_vague(theirs.get("name")):
            report["renamed"].append({"from": mine.get("name"), "to": theirs.get("name")})
            mine["name"] = theirs.get("name")
        _compare_freshness(mine, theirs, report, unidentified)

    # Vague items the matcher couldn't pair: rename from a precise, unpaired second-look
    # item in the same category ("leafy greens" + "spinach", both vegetables).
    spare = [j for j in range(len(others)) if j not in matched_second
             and not is_vague(others[j].get("name"))]
    for i, mine in enumerate(items):
        if i in matched_first or not is_vague(mine.get("name")):
            continue
        same = next((j for j in spare
                     if others[j].get("category") == mine.get("category")), None)
        if same is None:
            continue
        spare.remove(same)
        report["renamed"].append({"from": mine.get("name"), "to": others[same].get("name")})
        mine["name"] = others[same].get("name")
        _compare_freshness(mine, others[same], report, unidentified)

    # Things only the second look named fill the first look's "couldn't identify" rows.
    while unidentified and spare:
        j = spare.pop(0)
        new = dict(others[j])
        new["notes"] = (str(new.get("notes") or "") + " (found on a second look)").strip()
        items.append(new)
        resolved = unidentified.pop(0)
        report["resolved"].append({"was": resolved.get("description"), "now": new.get("name")})

    merged = dict(first)
    merged["items"] = items
    merged["unidentified"] = unidentified
    return merged, report


def _compare_freshness(
    mine: dict[str, Any],
    theirs: Mapping[str, Any],
    report: dict[str, Any],
    unidentified: list[dict[str, Any]],
) -> None:
    name = mine.get("name")
    a, b = mine.get("freshness") in FLAGGED, theirs.get("freshness") in FLAGGED
    if a == b:
        if a:
            mine["freshness_confidence"] = "high"
        report["confirmed"].append(name)
        _note(mine, "double-checked")
    elif b:  # the careful second look saw spoilage the first missed
        mine["freshness"] = theirs.get("freshness")
        mine["freshness_confidence"] = theirs.get("freshness_confidence") or "medium"
        report["flagged"].append(name)
        _note(mine, "second look: going off")
    else:  # first said going off, second said fine: ask, don't guess
        mine["freshness_confidence"] = "low"
        report["disagreed"].append(name)
        _note(mine, "two looks disagreed")
        unidentified.append({
            "description": f"{name}: one look says it's going off, the other says it's fine",
            "question": f"Is the {name} still good?",
        })


def _note(item: dict[str, Any], text: str) -> None:
    notes = str(item.get("notes") or "")
    if text not in notes:
        item["notes"] = f"{notes} ({text})".strip()


def report_text(report: Mapping[str, Any]) -> list[str]:
    """Plain-English lines describing a second look."""
    lines: list[str] = []
    for r in report.get("renamed") or []:
        lines.append(f"“{r['from']}” is {r['to']}.")
    for r in report.get("resolved") or []:
        lines.append(f"Identified {r['now']} (it couldn't name it at first).")
    for name in report.get("flagged") or []:
        lines.append(f"{name} looks like it's going off.")
    for name in report.get("disagreed") or []:
        lines.append(f"Not sure about {name}: please check it.")
    confirmed = list(report.get("confirmed") or [])
    if confirmed:
        lines.append(f"Confirmed {len(confirmed)} item{'' if len(confirmed) == 1 else 's'}.")
    return lines


# --- Scans that don't add up ------------------------------------------------------


def find_mismatches(
    previous: Mapping[str, Any] | None,
    consumed: Sequence[Mapping[str, Any]],
    new: Mapping[str, Any],
    normalize: Callable[[str], str],
) -> list[dict[str, Any]]:
    """Items the new scan shows although they were cooked with or thrown out since the last.

    Args:
        previous: The last scan (raw, before cooking was subtracted).
        consumed: Consumption rows logged since that scan (``{item, name, qty, note}``).
        new: The new scan.

    Returns:
        ``[{name, token, before, used, expected, scanned, extra, how}]``: ``extra`` is how
        many units to take off so the fridge matches the log.
    """
    if not previous or not consumed:
        return []

    def totals(rows: Sequence[Mapping[str, Any]]) -> tuple[dict[str, int], dict[str, str]]:
        counts: dict[str, int] = {}
        names: dict[str, str] = {}
        for row in rows:
            token = normalize(str(row.get("name") or ""))
            if not token:
                continue
            try:
                n = max(0, int(row.get("count") or 1))
            except (TypeError, ValueError):
                n = 1
            counts[token] = counts.get(token, 0) + n
            names.setdefault(token, str(row.get("name")))
        return counts, names

    before, _ = totals(previous.get("items") or [])
    after, names = totals(new.get("items") or [])
    used: dict[str, int] = {}
    how: dict[str, str] = {}
    for row in consumed:
        token = str(row.get("item") or "") or normalize(str(row.get("name") or ""))
        token = normalize(token.replace("_", " ")) if token else ""
        if not token:
            continue
        try:
            qty = max(1, int(row.get("qty") or 1))
        except (TypeError, ValueError):
            qty = 1
        note = str(row.get("note") or "")
        if note == CORRECTION_NOTE:
            continue  # an earlier fix, not cooking
        used[token] = used.get(token, 0) + qty
        how[token] = "threw out" if note.lower().startswith("thrown") else "cooked with"

    out: list[dict[str, Any]] = []
    for token, qty in used.items():
        if token not in how or token not in before or token not in after:
            continue
        expected = max(0, before[token] - qty)
        scanned = after[token]
        if scanned >= before[token] and scanned > expected:
            out.append({
                "name": names.get(token, token), "token": token, "before": before[token],
                "used": qty, "expected": expected, "scanned": scanned,
                "extra": scanned - expected, "how": how[token],
            })
    out.sort(key=lambda m: m["name"].lower())
    return out


def mismatch_text(m: Mapping[str, Any]) -> str:
    """'You threw out the butter, but the scan still shows 1 butter.'"""
    name = m["name"]
    if m["expected"] == 0:
        return (f"You {m['how']} the {name} since the last scan, but this scan still shows "
                f"{m['scanned']}. Did you buy more?")
    return (f"You {m['how']} {m['used']} {name} since the last scan, so about {m['expected']} "
            f"should be left, but this scan shows {m['scanned']}. Did you buy more?")
