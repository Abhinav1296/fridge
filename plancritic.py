"""Plan checker: Chef reviews its own meal plan, fixes what's wrong, and checks again.

The optimizer (:mod:`optimizer`) finds the plan that best uses up the fridge, but "best
for the fridge" can still be a bad week: the same dish three times in a row, a chutney
scheduled as dinner, a heavy dish for someone trying to lose weight. This module is the
**critic** in a plan → critique → fix loop:

1. build a plan;
2. :func:`critique` it against checks the optimizer doesn't know about;
3. turn each problem into a fix the planner understands (never schedule recipe X; cap how
   often one dish appears) and plan again;
4. repeat until the plan passes or nothing new can be fixed (at most ``max_rounds``);
5. finally spread repeated dishes out so none land back to back or twice in one day.

The result carries a ``review`` record (what was checked, what was found, what was fixed,
what's left) so the user, and Chef's trace, can see that the plan was checked.

Deterministic and framework-agnostic: plain dicts in, plain dicts out. The planner is
passed in as a callable, so tests can drive the loop with a fake planner.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

import preferences

MAX_REPEATS = 2          # one dish at most this many times in a plan
MAX_ROUNDS = 3           # plan → critique → fix rounds
HEAVY_MEAL_KCAL = 600    # per serving, for a weight-loss goal

CHECKS = ("allergies & diet", "real meals", "variety", "spread across days", "goal", "budget")

# A recipe whose title ends in one of these is a condiment, not a meal...
_CONDIMENT_ENDINGS = frozenset({
    "sauce", "paste", "chutney", "dip", "dressing", "seasoning", "powder", "marinade",
    "syrup", "salsa", "stock", "broth", "spread", "rub", "mayonnaise", "relish", "glaze",
    "pickle", "ketchup",
})
# ...unless the title also names a main ingredient ("Chicken in Cashew Sauce" is dinner).
_MAIN_WORDS = frozenset({
    "chicken", "lamb", "mutton", "fish", "prawn", "prawns", "shrimp", "shrimps", "salmon",
    "cod", "tofu", "paneer", "egg", "eggs", "pasta", "noodles", "rice", "potato", "potatoes",
    "mushroom", "mushrooms", "cauliflower", "eggplant", "aubergine", "beans", "dal",
    "lentil", "lentils", "chana", "chole", "rajma", "burgers", "cutlets", "fillets",
    "dumplings", "kofta", "meatballs", "peas", "okra", "spinach",
})
_WEIGHT_LOSS = ("lose weight", "weight loss", "lose", "low calorie", "low-calorie", "cut",
                "slim", "diet")

PlanMaker = Callable[..., dict[str, Any]]


def is_condiment(title: str) -> bool:
    """True for a sauce / chutney / spice mix that shouldn't fill a meal slot."""
    words = [w.strip("()',.").lower() for w in str(title).split()]
    if not words or words[-1] not in _CONDIMENT_ENDINGS:
        return False
    return not any(w in _MAIN_WORDS for w in words)


def _wants_weight_loss(memory: Mapping[str, Any] | None) -> bool:
    goal = str((memory or {}).get("goal") or "").lower()
    return any(word in goal for word in _WEIGHT_LOSS)


def critique(
    plan: Mapping[str, Any],
    recipes_by_id: Mapping[str, Mapping[str, Any]],
    memory: Mapping[str, Any] | None,
    *,
    meals_per_day: int,
    max_repeats: int = MAX_REPEATS,
) -> list[dict[str, Any]]:
    """Every problem with ``plan``, each with the fix that would remove it.

    Issue shape: ``{"check", "message", "fix", "recipe_id"?}`` where ``fix`` is
    ``"exclude"`` (never schedule ``recipe_id``), ``"repeats"`` (cap repeats),
    ``"reorder"`` (spread dishes out) or ``None`` (reported, not fixable here).
    """
    rows = list(plan.get("plan") or [])
    issues: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def add(check: str, message: str, fix: str | None, recipe_id: Any = None) -> None:
        key = (check, str(recipe_id) if recipe_id is not None else message)
        if key in seen:
            return
        seen.add(key)
        issue: dict[str, Any] = {"check": check, "message": message, "fix": fix}
        if recipe_id is not None:
            issue["recipe_id"] = str(recipe_id)
        issues.append(issue)

    heavy_limit = HEAVY_MEAL_KCAL if _wants_weight_loss(memory) else None
    for row in rows:
        rid, title = row.get("id"), str(row.get("title") or "this dish")
        recipe = recipes_by_id.get(str(rid)) or {"ingredients": [], "tags": row.get("tags") or []}
        for reason in preferences.violations(recipe, memory):  # safety net over the filter
            check = "allergies & diet"
            add(check, f"{title} breaks a household rule: {reason}", "exclude", rid)
        if is_condiment(title):
            add("real meals", f"{title} is a condiment, not a meal", "exclude", rid)
        kcal = row.get("calories")
        if heavy_limit and isinstance(kcal, (int, float)) and kcal > heavy_limit:
            add("goal", f"{title} ({int(kcal)} kcal) is heavy for a weight-loss goal",
                "exclude", rid)

    counts = Counter(str(row.get("id")) for row in rows)
    for rid, count in counts.items():
        if count > max_repeats:
            title = next(str(r.get("title")) for r in rows if str(r.get("id")) == rid)
            add("variety", f"{title} is planned {count} times", "repeats", rid)

    for message in _crowding(rows, meals_per_day):
        add("spread across days", message, "reorder")

    metrics = plan.get("metrics") or {}
    if metrics.get("within_budget") is False:
        over = float(metrics.get("shopping_cost") or 0) - float(metrics.get("budget") or 0)
        add("budget", f"Over budget by {metrics.get('currency', '')}{over:.0f}", None)
    return issues


def _crowding(rows: Sequence[Mapping[str, Any]], meals_per_day: int) -> list[str]:
    """Same dish in back-to-back slots, or twice in one day."""
    per_day = max(1, int(meals_per_day or 1))
    out: list[str] = []
    for i, row in enumerate(rows):
        if i and str(rows[i - 1].get("id")) == str(row.get("id")):
            out.append(f"{row.get('title')} is planned back to back")
        same_day = [r for j, r in enumerate(rows) if j // per_day == i // per_day and j < i]
        if any(str(r.get("id")) == str(row.get("id")) for r in same_day):
            out.append(f"{row.get('title')} is planned twice on day {i // per_day + 1}")
    return out


def spread(rows: Sequence[Mapping[str, Any]], meals_per_day: int) -> list[dict[str, Any]]:
    """Reorder so no dish repeats back to back or within a day, where that's possible.

    Dishes that use up at-risk food stay early; otherwise the original order is kept as the
    tie-break. Slot numbers are renumbered 1..n.
    """
    per_day = max(1, int(meals_per_day or 1))
    pool = [dict(r) for r in rows]
    order: list[dict[str, Any]] = []
    while pool:
        day_ids = {str(r.get("id")) for r in order[len(order) - len(order) % per_day:]}
        prev = str(order[-1].get("id")) if order else None
        counts = Counter(str(r.get("id")) for r in pool)

        candidates = sorted(range(len(pool)), key=lambda i, c=counts: (
            0 if pool[i].get("uses_expiring") else 1, -c[str(pool[i].get("id"))], i))
        pick = next((i for i in candidates if str(pool[i].get("id")) != prev
                     and str(pool[i].get("id")) not in day_ids), None)
        if pick is None:
            pick = next((i for i in candidates if str(pool[i].get("id")) != prev), candidates[0])
        order.append(pool.pop(pick))
    for slot, row in enumerate(order, start=1):
        row["slot"] = slot
    return order


def review_plan(
    make_plan: PlanMaker,
    recipes_by_id: Mapping[str, Mapping[str, Any]],
    memory: Mapping[str, Any] | None,
    *,
    meals_per_day: int,
    max_rounds: int = MAX_ROUNDS,
    exclude_ids: Collection[str] = (),
) -> dict[str, Any]:
    """Plan, check, fix and re-plan until the plan passes; return it with a ``review``.

    ``make_plan(exclude_ids=set[str], max_repeats=int|None)`` must return an optimizer
    plan. The returned plan is the last one built, reordered by :func:`spread` if needed.
    """
    excluded = {str(i) for i in exclude_ids}
    repeat_cap: int | None = None
    found: list[dict[str, Any]] = []
    rounds = 0
    plan: dict[str, Any] = {}
    issues: list[dict[str, Any]] = []
    for _ in range(max(1, max_rounds)):
        rounds += 1
        plan = make_plan(exclude_ids=set(excluded), max_repeats=repeat_cap)
        issues = critique(plan, recipes_by_id, memory, meals_per_day=meals_per_day)
        new_excludes = {i["recipe_id"] for i in issues if i["fix"] == "exclude"} - excluded
        needs_cap = repeat_cap is None and any(i["fix"] == "repeats" for i in issues)
        if not new_excludes and not needs_cap:
            break
        found.extend(i for i in issues if i["fix"] in ("exclude", "repeats"))
        excluded |= new_excludes
        if needs_cap:
            repeat_cap = MAX_REPEATS

    if any(i["fix"] == "reorder" for i in issues):
        found.extend(i for i in issues if i["fix"] == "reorder")
        plan = dict(plan)
        plan["plan"] = spread(plan.get("plan") or [], meals_per_day)
        issues = critique(plan, recipes_by_id, memory, meals_per_day=meals_per_day)

    remaining = [i["message"] for i in issues]
    fixed: list[str] = []
    for issue in found:
        if issue["message"] not in remaining and issue["message"] not in fixed:
            fixed.append(issue["message"])
    plan = dict(plan)
    plan["review"] = {
        "checks": list(CHECKS),
        "rounds": rounds,
        "fixed": fixed,
        "remaining": remaining,
        "excluded": sorted(excluded),
        "max_repeats": repeat_cap,
    }
    notes = list(plan.get("notes") or [])
    if fixed:
        notes.append(f"Chef checked this plan and fixed {len(fixed)} problem"
                     f"{'' if len(fixed) == 1 else 's'}.")
    plan["notes"] = notes
    return plan
