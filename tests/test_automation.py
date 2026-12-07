"""Tests for Phase A (scheduled checks) and Phase B (the Telegram bot).

Hermetic like the rest of the suite: the Telegram Bot API and the vision provider are
stubbed — no request ever leaves the machine.
"""

from __future__ import annotations

import pytest

import agent
import app as webapp
import storage
import telegram_bot
import vision_health

CHAT = "424242"
TOKEN = "123:test-token"

FRIDGE = [
    {"name": "Spinach", "count": 1, "freshness": "use_soon"},
    {"name": "Paneer", "count": 1, "freshness": "fresh"},
    {"name": "Tomato", "count": 3, "freshness": "fresh"},
    {"name": "Onion", "count": 2, "freshness": "fresh"},
    {"name": "Garlic", "count": 1, "freshness": "fresh"},
    {"name": "Ginger", "count": 1, "freshness": "fresh"},
    {"name": "Green chili", "count": 2, "freshness": "fresh"},
    {"name": "Milk", "count": 1, "freshness": "spoiled"},
]


@pytest.fixture()
def client():
    return webapp.app.test_client()


@pytest.fixture()
def state(clean_db):
    storage.clear_state()
    yield


@pytest.fixture()
def fridge(state):
    storage.save_scan({"items": [dict(i) for i in FRIDGE], "unidentified": []},
                      storage.SOURCE_UPLOAD)
    yield


@pytest.fixture()
def cron(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s3cret")
    return {"Authorization": "Bearer s3cret"}


@pytest.fixture()
def bot(monkeypatch):
    """A configured bot whose Bot API calls are recorded instead of sent."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT)
    calls: list[tuple[str, dict]] = []

    def fake_call(method, payload=None, **_kw):
        calls.append((method, dict(payload or {})))
        if method == "getFile":
            return {"file_path": "photos/x.jpg", "file_size": 100}
        return {"message_id": len(calls)}

    monkeypatch.setattr(telegram_bot, "call", fake_call)
    return calls


def _sent(calls) -> list[dict]:
    return [payload for method, payload in calls if method == "sendMessage"]


def _hook_headers() -> dict:
    return {"X-Telegram-Bot-Api-Secret-Token": telegram_bot.webhook_secret(TOKEN)}


def _message(text=None, *, update_id=1, chat=CHAT, **extra) -> dict:
    message = {"message_id": 7, "chat": {"id": int(chat)}, **extra}
    if text is not None:
        message["text"] = text
    return {"update_id": update_id, "message": message}


# --- storage.app_state ------------------------------------------------------------


def test_state_roundtrip_and_counter(state):
    assert storage.get_state("x", "dflt") == "dflt"
    storage.set_state("x", [{"role": "user", "content": "hi"}])
    assert storage.get_state("x") == [{"role": "user", "content": "hi"}]
    assert storage.advance_state("n", 5) is True
    assert storage.advance_state("n", 5) is False   # same update again: a retry
    assert storage.advance_state("n", 4) is False   # older
    assert storage.advance_state("n", 6) is True


# --- Phase A: scheduled endpoints ----------------------------------------------------


def test_cron_is_off_without_a_secret(client, monkeypatch):
    monkeypatch.delenv("CRON_SECRET", raising=False)
    assert client.post("/api/cron/watch").status_code == 503
    assert client.post("/api/cron/vision-health").status_code == 503


def test_cron_rejects_a_wrong_secret(client, cron):
    assert client.post("/api/cron/watch").status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert client.post("/api/cron/watch", headers=bad).status_code == 401


def test_cron_watch_files_a_briefing_once(client, cron, fridge, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    first = client.post("/api/cron/watch", headers=cron).get_json()
    assert first["briefing"] == "new" and first["telegram"] == "off"
    assert "Milk" in first["headline"]
    again = client.get("/api/cron/watch", headers=cron).get_json()  # GET works (Vercel Cron)
    assert again["briefing"] == "unchanged"


def test_cron_watch_sends_new_briefing_to_telegram(client, cron, fridge, bot):
    body = client.post("/api/cron/watch", headers=cron).get_json()
    assert body["telegram"] == "sent"
    (msg,) = _sent(bot)
    assert msg["chat_id"] == CHAT and "Frost" in msg["text"]
    buttons = msg["reply_markup"]["inline_keyboard"]
    assert buttons and buttons[0][0]["callback_data"].startswith("ok:")
    # Nothing changed → nothing new sent.
    client.post("/api/cron/watch", headers=cron)
    assert len(_sent(bot)) == 1


def test_vision_health_reports_and_alerts(client, cron, bot, monkeypatch):
    report = {"total": 2, "working": 1, "all_ok": False, "scanning_works": True,
              "slots": [{"slot": 1, "model": "a", "ok": True, "verdict": "OK"},
                        {"slot": 2, "model": "b", "ok": False, "verdict": "GONE - x"}],
              "free_models": ["new/model:free"]}
    monkeypatch.setattr(vision_health, "report", lambda: report)
    body = client.post("/api/cron/vision-health", headers=cron).get_json()
    assert body["all_ok"] is False
    (msg,) = _sent(bot)
    assert "1 of 2 scan models failed" in msg["text"] and "new/model:free" in msg["text"]


def test_vision_health_quiet_when_all_ok(client, cron, bot, monkeypatch):
    monkeypatch.setattr(vision_health, "report", lambda: {
        "total": 1, "working": 1, "all_ok": True, "scanning_works": True,
        "slots": [], "free_models": []})
    assert client.post("/api/cron/vision-health", headers=cron).status_code == 200
    assert _sent(bot) == []


def test_health_reports_automation_status(client, monkeypatch):
    monkeypatch.delenv("CRON_SECRET", raising=False)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    body = client.get("/health").get_json()
    assert body["scheduled_checks"] is False
    assert body["telegram"] == "needs TELEGRAM_CHAT_ID"
    assert TOKEN not in str(body)


# --- Phase B: Telegram formatting -------------------------------------------------


def test_to_html_escapes_and_bolds():
    assert telegram_bot.to_html("**Milk** <3 & eggs") == "<b>Milk</b> &lt;3 &amp; eggs"


def test_keyboard_numbers_actions():
    markup = telegram_bot.keyboard([{"id": 9, "summary": "x"}, {"id": 11, "summary": "y"}])
    assert markup["inline_keyboard"][1] == [
        {"text": "✅ Do 2", "callback_data": "ok:11"},
        {"text": "✖ Skip 2", "callback_data": "no:11"},
    ]
    assert telegram_bot.keyboard([]) is None


def test_webhook_secret_depends_on_token():
    assert telegram_bot.webhook_secret("a") != telegram_bot.webhook_secret("b")
    secret = telegram_bot.webhook_secret(TOKEN)
    assert len(secret) == 64 and TOKEN not in secret  # Telegram allows [A-Za-z0-9_-]{1,256}


def test_call_never_leaks_the_token(monkeypatch):
    import requests

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)

    def boom(url, **_kw):
        raise requests.ConnectionError(f"failed to reach {url}")

    monkeypatch.setattr(requests, "post", boom)
    with pytest.raises(telegram_bot.TelegramError) as info:
        telegram_bot.call("getMe")
    assert TOKEN not in str(info.value)
    assert info.value.__cause__ is None and info.value.__suppress_context__


# --- Phase B: webhook -----------------------------------------------------------------


def test_webhook_off_without_token(client, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert client.post("/api/telegram/webhook", json={}).status_code == 404


def test_webhook_rejects_wrong_secret(client, bot):
    resp = client.post("/api/telegram/webhook", json=_message("hi"),
                       headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"})
    assert resp.status_code == 403
    assert _sent(bot) == []


def test_webhook_ignores_strangers(client, bot, state):
    resp = client.post("/api/telegram/webhook", json=_message("hi", chat="999"),
                       headers=_hook_headers())
    assert resp.get_json()["handled"] == "unauthorized"
    assert _sent(bot) == []


def test_start_tells_owner_their_chat_id_during_setup(client, bot, state, monkeypatch):
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    resp = client.post("/api/telegram/webhook", json=_message("/start", chat="777"),
                       headers=_hook_headers())
    assert resp.get_json()["handled"] == "setup-hint"
    (msg,) = _sent(bot)
    assert "TELEGRAM_CHAT_ID=777" in msg["text"]


def test_chat_message_goes_to_chef_once(client, bot, fridge, monkeypatch):
    monkeypatch.setattr(agent, "configured", lambda: False)  # offline Chef: deterministic
    update = _message("what's expiring?", update_id=50)
    first = client.post("/api/telegram/webhook", json=update, headers=_hook_headers())
    assert first.get_json()["handled"] == "chef"
    assert len(_sent(bot)) == 1
    retry = client.post("/api/telegram/webhook", json=update, headers=_hook_headers())
    assert retry.get_json().get("duplicate") is True
    assert len(_sent(bot)) == 1
    history = storage.get_state("telegram_history")
    assert history[0] == {"role": "user", "content": "what's expiring?"}


def test_commands(client, bot, fridge):
    for n, (cmd, expect) in enumerate([("/help", "photo"), ("/fridge", "Paneer"),
                                        ("/shopping", "shopping list"), ("/brief", "Frost")]):
        client.post("/api/telegram/webhook", json=_message(cmd, update_id=100 + n),
                    headers=_hook_headers())
        assert expect.lower() in _sent(bot)[-1]["text"].lower(), cmd


def test_button_confirms_the_action(client, bot, fridge):
    briefing = webapp._telegram_hooks().check_fridge(True)
    action = next(a for a in briefing["actions"] if a["tool"] == "discard_items")
    update = {"update_id": 200, "callback_query": {
        "id": "cb1", "data": f"ok:{action['id']}",
        "message": {"message_id": 5, "chat": {"id": int(CHAT)},
                    "reply_markup": {"inline_keyboard": [[{"callback_data": f"ok:{action['id']}"}]]}},
    }}
    resp = client.post("/api/telegram/webhook", json=update, headers=_hook_headers())
    assert resp.get_json()["handled"] == "confirmed"
    assert storage.get_action(action["id"])["status"] == storage.ACTION_DONE
    methods = [m for m, _ in bot]
    assert "answerCallbackQuery" in methods and "editMessageReplyMarkup" in methods
    assert _sent(bot)[-1]["text"].startswith("✅ Done")
    # Pressing it again (old message) is refused politely.
    update["update_id"] = 201
    again = client.post("/api/telegram/webhook", json=update, headers=_hook_headers())
    assert again.get_json()["handled"] == "failed"


def test_button_skip_cancels(client, bot, fridge):
    briefing = webapp._telegram_hooks().check_fridge(True)
    action = briefing["actions"][0]
    update = {"update_id": 300, "callback_query": {
        "id": "cb2", "data": f"no:{action['id']}",
        "message": {"message_id": 6, "chat": {"id": int(CHAT)}}}}
    resp = client.post("/api/telegram/webhook", json=update, headers=_hook_headers())
    assert resp.get_json()["handled"] == "skipped"
    assert storage.get_action(action["id"])["status"] == storage.ACTION_CANCELLED


def test_photo_is_scanned(client, bot, state, monkeypatch):
    monkeypatch.setattr(telegram_bot, "download_file", lambda _fid: vision_health.tiny_png(8))
    monkeypatch.setattr(webapp.vision_service, "analyze_image", lambda _img: {
        "items": [{"name": "Milk", "count": 2, "freshness": "use_soon"}], "unidentified": []})
    update = _message(update_id=400, photo=[{"file_id": "small"}, {"file_id": "big"}])
    resp = client.post("/api/telegram/webhook", json=update, headers=_hook_headers())
    assert resp.get_json()["handled"] == "scan"
    assert "Milk ×2 (use soon)" in _sent(bot)[0]["text"]
    latest = storage.get_latest_scan()
    assert latest["source"] == storage.SOURCE_TELEGRAM


def test_photo_scan_failure_is_explained(client, bot, state, monkeypatch):
    monkeypatch.setattr(telegram_bot, "download_file", lambda _fid: b"not an image")
    update = _message(update_id=500, photo=[{"file_id": "x"}])
    resp = client.post("/api/telegram/webhook", json=update, headers=_hook_headers())
    assert resp.get_json()["handled"] == "scan-failed"
    assert _sent(bot)[0]["text"].startswith("⚠️")
