"""Agentic upgrades: readable trace, plan checker, learning from taps, run-out forecasts."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import agent
import feedback
import optimizer
import plancritic
import restock
import storage
import usage
import watcher

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm(name: str) -> str:
    return " ".join(name.lower().split()).rstrip("s").replace(" ", "_")


# --- 1. Readable trace ---------------------------------------------------------------


def test_describe_step_reads_like_a_person():
    assert agent.describe_step("get_inventory", {
        "item_count": 16, "tracked_use_by": [{"name": "Butter", "days_left": -20}],
    }) == "16 items in the fridge; Butter close to the use-by date"
    assert agent.describe_step("get_recommendations", {
        "recipes": [{"can_make": True}, {"can_make": False}], "use_soon": [{}],
    }) == "2 recipes found, 1 you can make right now; 1 item to use soon"
    assert "fixed 2 problems in 2 rounds" in agent.describe_step("autopilot_week", {
        "plan": [{}] * 10, "metrics": {}, "review": {"fixed": ["a", "b"], "rounds": 2},
    })
    assert agent.describe_step("search_recipes", {"query": "paneer", "results": [{}]}) \
        == "1 match for “paneer”"
    assert agent.describe_step("x", {"error": "boom"}) == "Problem: boom"
    assert agent.describe_step("propose_log_item", {
        "proposed": True, "action": {"summary": "Log Milk as eaten"},
    }) == "Prepared “Log Milk as eaten”, waiting for your Confirm"
    assert agent.describe_step("anything", "not a dict") == ""


def test_thoughts_are_trimmed_to_a_clean_first_sentence():
    raw = "Great news — your fridge is **well-stocked**! Here's what I see: **Milk** expires."
    assert agent._short_thought(raw) == "Great news — your fridge is well-stocked!"
    assert agent._short_thought("x" * 300).endswith("…")
    assert agent._short_thought(None) == ""


class _Transport:
    def __init__(self, messages):
        self.queue = list(messages)

    def __call__(self, base_url, api_key, payload):
        return {"choices": [{"message": self.queue.pop(0)}]}


def test_trace_steps_carry_label_kind_note_and_thought(monkeypatch):
    tools = {"get_inventory": agent.Tool(
        name="get_inventory", description="d", parameters={"type": "object", "properties": {}},
        run=lambda _a: {"item_count": 3, "tracked_use_by": []}, label="Checking your fridge")}
    monkeypatch.setattr(agent, "_post_chat", _Transport([
        {"content": "First I'll look in the fridge.", "tool_calls": [
            {"id": "1", "type": "function",
             "function": {"name": "get_inventory", "arguments": "{}"}}]},
        {"content": "You have 3 things."},
    ]))
    events = []
    out = agent.run_agent("what do I have?", tools=tools, mode="tools", on_step=events.append)
    step = out["steps"][0]
    assert step["label"] == "Checking your fridge" and step["kind"] == "read"
    assert step["note"] == "3 items in the fridge"
    assert step["thought"] == "First I'll look in the fridge."
    done = [e for e in events if e.get("status") == "done"]
    assert done and done[0]["note"] == "3 items in the fridge"


def test_learned_line_reaches_the_system_prompt(monkeypatch):
    seen = {}

    def transport(base_url, api_key, payload):
        seen["system"] = payload["messages"][0]["content"]
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(agent, "_post_chat", transport)
    agent.run_agent("hi", tools={}, mode="tools", learned="The household keeps saying no to: cooking Okra Fry.")
    assert "keeps saying no to: cooking Okra Fry" in seen["system"]


# --- 3. Plan checker -----------------------------------------------------------------


def test_condiments_are_not_meals_but_dishes_in_sauce_are():
    assert plancritic.is_condiment("Fire Sauce")
    assert plancritic.is_condiment("Easy Tomato Chutney")
    assert plancritic.is_condiment("Curry Masala Use to Make Curry Paste")
    assert not plancritic.is_condiment("Chicken in a Cashew Sauce")
    assert not plancritic.is_condiment("Pasta in Tomato Sauce")
    assert not plancritic.is_condiment("Paneer Butter Masala")


def _row(rid, title, slot, kcal=200, expiring=()):
    return {"id": rid, "title": title, "slot": slot, "tags": [], "calories": kcal,
            "uses_expiring": list(expiring)}


def test_critique_finds_each_kind_of_problem():
    plan = {"plan": [_row("a", "Aloo", 1), _row("a", "Aloo", 2), _row("a", "Aloo", 3),
                     _row("s", "Fire Sauce", 4), _row("p", "Paneer", 5, kcal=650)],
            "metrics": {"within_budget": False, "shopping_cost": 240, "budget": 200,
                        "currency": "₹"}}
    recipes = {"a": {"ingredients": ["potato"], "tags": []},
               "s": {"ingredients": ["tomato"], "tags": []},
               "p": {"ingredients": ["paneer", "peanut"], "tags": []}}
    issues = plancritic.critique(plan, recipes, {"allergies": ["peanut"], "goal": "lose weight"},
                                 meals_per_day=3)
    checks = {(i["check"], i["fix"]) for i in issues}
    assert ("variety", "repeats") in checks
    assert ("real meals", "exclude") in checks
    assert ("allergies & diet", "exclude") in checks
    assert ("spread across days", "reorder") in checks
    assert ("budget", None) in checks
    # The allergy issue wins the dedupe for Paneer; the goal check is still a separate issue.
    assert any(i["check"] == "goal" and i["recipe_id"] == "p" for i in issues)


def test_review_loop_replans_until_the_plan_passes():
    calls = []

    def make_plan(exclude_ids, max_repeats):
        calls.append((set(exclude_ids), max_repeats))
        rows = [_row("a", "Aloo", 1), _row("a", "Aloo", 2), _row("a", "Aloo", 3),
                _row("s", "Fire Sauce", 4), _row("d", "Dal", 5), _row("e", "Egg Bhurji", 6)]
        rows = [r for r in rows if r["id"] not in exclude_ids]
        if max_repeats:
            rows = [r for i, r in enumerate(rows) if r["id"] != "a" or i < max_repeats]
        return {"plan": rows, "metrics": {}, "notes": []}

    plan = plancritic.review_plan(make_plan, {}, {}, meals_per_day=2)
    assert calls[0] == (set(), None)
    assert calls[1] == ({"s"}, plancritic.MAX_REPEATS)
    review = plan["review"]
    assert review["rounds"] == 2 and review["remaining"] == []
    assert any("condiment" in f for f in review["fixed"])
    assert any("planned 3 times" in f for f in review["fixed"])
    ids = [r["id"] for r in plan["plan"]]
    assert ids.count("a") == 2 and "s" not in ids
    assert all(ids[i] != ids[i + 1] for i in range(len(ids) - 1))      # never back to back
    assert [r["slot"] for r in plan["plan"]] == list(range(1, len(ids) + 1))
    assert "fixed" in plan["notes"][-1]


def test_spread_keeps_expiring_dishes_first():
    rows = [_row("a", "A", 1), _row("a", "A", 2), _row("b", "B", 3, expiring=["milk"]),
            _row("c", "C", 4)]
    out = plancritic.spread(rows, meals_per_day=2)
    assert out[0]["id"] == "b"
    assert [r["id"] for r in out] == ["b", "a", "c", "a"]


def test_optimizer_respects_max_repeats_and_exclusions():
    items = [{"name": "potato", "count": 9}, {"name": "onion", "count": 9}]
    for solver in ("ilp", "greedy"):
        plan = optimizer.plan_meals(items, days=3, meals_per_day=3, solver=solver, max_repeats=1)
        ids = [r["id"] for r in plan["plan"]]
        assert len(ids) == len(set(ids)), solver
        first = ids[0]
        again = optimizer.plan_meals(items, days=3, meals_per_day=3, solver=solver,
                                     exclude_ids={first})
        assert first not in [r["id"] for r in again["plan"]], solver


def test_one_expiring_item_does_not_shrink_the_week():
    # With 1,285 recipes, dishes using the one expiring item used to take every candidate
    # place; milk ran out after 3 dishes and a 21-slot week had 3 meals.
    items = [{"name": n, "count": c} for n, c in [
        ("eggs", 12), ("paneer", 1), ("curd", 1), ("butter", 1), ("chicken", 4), ("milk", 2),
        ("tomato", 6), ("onion", 4), ("potato", 6), ("capsicum", 3), ("spinach", 1),
        ("coriander", 1), ("green chili", 6), ("garlic", 1), ("ginger", 1)]]
    today = datetime.now(UTC).date()
    milk = [{"name": "Milk", "use_by": (today + timedelta(days=1)).isoformat()}]
    plain = optimizer.plan_meals(items, days=7, meals_per_day=3)
    urgent = optimizer.plan_meals(items, milk, days=7, meals_per_day=3)
    assert len(urgent["plan"]) >= len(plain["plan"]) - 4
    assert urgent["metrics"]["urgent_used"] == 1


def test_plan_endpoint_and_agent_tool_return_a_review(clean_db):
    import app as app_module
    storage.save_scan({"items": [{"name": "potato", "count": 9}, {"name": "onion", "count": 9},
                                 {"name": "tomato", "count": 6}], "unidentified": []}, "upload")
    client = app_module.app.test_client()
    body = client.post("/api/plan", json={"days": 7, "meals_per_day": 3}).get_json()
    assert body["review"]["checks"] == list(plancritic.CHECKS)
    ids = [r["id"] for r in body["plan"]]
    assert max(ids.count(i) for i in set(ids)) <= plancritic.MAX_REPEATS
    tools = app_module._agent_tools(source="chat")
    out = tools["autopilot_week"].run({})
    assert out["review"]["rounds"] >= 1


# --- 4. Learning from taps -----------------------------------------------------------


def _action(tool, args, status, days_ago=1):
    when = _ts(NOW - timedelta(days=days_ago))
    return {"tool": tool, "arguments": args, "status": status, "created_at": when,
            "resolved_at": when}


def test_learn_rejects_what_the_user_keeps_cancelling():
    curd = {"items": [{"name": "Curd", "qty": 1}]}
    actions = [
        _action("discard_items", curd, "cancelled"),
        _action("discard_items", curd, "cancelled", 3),
        _action("discard_items", {"items": [{"name": "Milk"}]}, "cancelled"),
        _action("discard_items", {"items": [{"name": "Milk"}]}, "done"),
        _action("cook_meal", {"title": "Okra Fry", "items": []}, "cancelled"),
        _action("cook_meal", {"title": "Okra Fry", "items": []}, "cancelled"),
        _action("add_shopping", {"items": [{"name": "Eggs"}]}, "cancelled", 40),  # too old
        _action("add_shopping", {"items": [{"name": "Eggs"}]}, "cancelled", 41),
        _action("add_shopping", {"items": [{"name": "Bread"}]}, "pending"),
    ]
    stats = feedback.learn(actions, normalize=_norm, now=NOW)
    rejects = feedback.rejected(stats)
    assert ("discard", "curd") in rejects
    assert ("cook", "okra fry") in rejects
    assert ("discard", "milk") not in rejects          # one no, one yes
    assert ("buy", "egg") not in rejects               # outside the window
    assert feedback.is_rejected(rejects, "cook", "Okra Fry")
    rows = feedback.describe(stats)
    assert rows[0]["text"].startswith("You said no to")
    assert "throwing out Curd" in feedback.summary(stats)
    # A reset forgets taps before it.
    after_reset = feedback.learn(actions, normalize=_norm, now=NOW, since=_ts(NOW))
    assert feedback.rejected(after_reset) == set()


def test_watcher_stops_proposing_a_throw_out_the_user_keeps_refusing(clean_db):
    storage.save_scan({"items": [{"name": "Butter", "count": 1}], "unidentified": []}, "upload")
    storage.add_perishable("Butter", "2026-12-01")
    first = watcher.generate_briefing("manual", force=True)
    discard = [a for a in first["body"]["actions"] if a["tool"] == "discard_items"]
    assert discard
    for _ in range(2):
        action = storage.create_action("discard_items", {"items": [{"name": "Butter", "qty": 1}]},
                                       "Throw out Butter", source="watcher")
        storage.resolve_action(action["id"], storage.ACTION_CANCELLED)
    again = watcher.generate_briefing("manual", force=True)
    assert not [a for a in again["body"]["actions"] if a["tool"] == "discard_items"]
    assert any("Not asking to throw out Butter again" in line for line in again["body"]["lines"])


def test_memory_endpoint_lists_learned_and_reset_clears_it(clean_db):
    import app as app_module
    client = app_module.app.test_client()
    for _ in range(2):
        action = storage.create_action("cook_meal", {"title": "Okra Fry", "items": []},
                                       "Cook Okra Fry", source="watcher")
        storage.resolve_action(action["id"], storage.ACTION_CANCELLED)
    learned = client.get("/api/agent/memory").get_json()["learned"]
    assert learned and learned[0]["name"] == "Okra Fry"
    assert client.post("/api/agent/learned/reset").get_json()["reset"] is True
    assert client.get("/api/agent/memory").get_json()["learned"] == []
    storage.set_state(feedback.RESET_KEY, None)


# --- 5. Run-out forecast -------------------------------------------------------------


def _history(rows):
    return [{"scan_id": sid, "created_at": _ts(NOW - timedelta(days=days)), "name": name,
             "count": count} for sid, days, name, count in rows]


def test_forecast_uses_drops_ignores_restocks_and_needs_history():
    history = _history([
        (1, 4, "Eggs", 12), (1, 4, "Milk", 2),
        (2, 2, "Eggs", 6), (2, 2, "Milk", 2),
        (3, 1, "Eggs", 12),                       # bought more: not "negative use"
        (4, 0, "Eggs", 9),
    ])
    out = usage.forecast(history, normalize=_norm, now=NOW)
    egg = out["egg"]
    assert egg["used"] == 9 and egg["days_observed"] == 4.0
    assert egg["per_day"] == 2.25 and egg["on_hand"] == 9 and egg["days_left"] == 4.0
    assert "milk" not in out                       # never went down: no pace to trust
    assert usage.forecast(history[:2], normalize=_norm, now=NOW) == {}  # one scan only
    # The current inventory (after cooking) overrides the last scan's count.
    assert usage.forecast(history, {"egg": 3}, normalize=_norm, now=NOW)["egg"]["days_left"] == 1.3
    soon = usage.running_out(usage.forecast(history, {"egg": 3}, normalize=_norm, now=NOW))
    assert [f["token"] for f in soon] == ["egg"]
    assert usage.pace_text(soon[0]) == "You use about 2.25 a day, so it runs out in about 1 day."


def test_restock_adds_items_about_to_run_out():
    forecasts = {"egg": {"token": "egg", "name": "Eggs", "per_day": 3, "on_hand": 3,
                         "days_left": 1.0, "used": 9, "days_observed": 3}}
    out = restock.suggest_restock([], [{"name": "egg", "count": 3}], forecasts=forecasts, now=NOW)
    assert out["has_data"] is True
    row = out["items"][0]
    assert row["token"] == "egg" and row["status"] == "low" and row["runs_out_in_days"] == 1.0
    assert "runs out in about 1 day" in row["reason"]
    listed = restock.suggest_restock([], [], forecasts=forecasts, on_list=["eggs"], now=NOW)
    assert listed["items"] == []


def test_scan_item_history_reads_counts_in_one_query(clean_db):
    storage.save_scan({"items": [{"name": "Eggs", "count": 12}], "unidentified": []}, "upload")
    storage.save_scan({"items": [{"name": "Eggs", "count": 6}, {"name": "Milk", "count": 1}],
                       "unidentified": []}, "upload")
    rows = storage.scan_item_history(limit_scans=2)
    assert [(r["name"], r["count"]) for r in rows] == [("Eggs", 12), ("Eggs", 6), ("Milk", 1)]
    assert rows[0]["scan_id"] < rows[-1]["scan_id"]


def test_restock_endpoint_includes_forecasts(clean_db, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module.storage, "scan_item_history", lambda *a, **k: _history([
        (1, 3, "Eggs", 12), (2, 0, "Eggs", 3)]))
    monkeypatch.setattr(app_module.usage, "datetime", _FrozenDateTime, raising=False)
    storage.save_scan({"items": [{"name": "Eggs", "count": 3}], "unidentified": []}, "upload")
    body = app_module.app.test_client().get("/api/restock").get_json()
    assert any(r["token"] == "egg" for r in body["items"]), json.dumps(body)


class _FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW
