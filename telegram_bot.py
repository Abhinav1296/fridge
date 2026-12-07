"""Telegram bot — Frost in your pocket.

The proactive watcher already writes briefings ("milk goes off tomorrow — you can make
paneer bhurji now"), but on its own they only show inside the web app. This module brings
Frost to Telegram:

* **Briefings come to you.** New briefings are sent as a message with one ✅ / ✖ button
  pair per suggestion, so you can confirm "throw out the milk" from your lock screen.
* **Chat with Chef.** Any text you send goes to the same Chef agent as the web app (same
  tools, same confirm-before-change rule).
* **Scan by photo.** Send a fridge photo and it is scanned exactly like an upload.
* Commands: ``/brief`` (check the fridge now), ``/fridge``, ``/shopping``, ``/help``.

Security:

* Only the one chat in ``TELEGRAM_CHAT_ID`` is served; every other chat is ignored.
* Telegram calls the webhook with a secret header (:func:`webhook_secret`, derived from
  the bot token, so there's nothing extra to configure); the web layer rejects anything else.
* The bot token is never logged: network errors are re-raised without the request URL
  (which contains the token).

Framework-agnostic: no Flask imports. The web layer passes in :class:`Hooks` — plain
callables for "ask Chef", "confirm action", "scan photo", ... — so this module never
touches storage or the vision service directly and is easy to test.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import logging
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import requests

logger = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"
TIMEOUT = 20                    # seconds per Bot API call
MAX_TEXT = 3500                 # Telegram allows 4096 chars; leave room for formatting
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_BUTTONS = 6                 # suggestions with buttons in one message


class TelegramError(Exception):
    """A Bot API call failed (message never contains the bot token)."""


class UserFacingError(Exception):
    """A problem to show the user as-is (e.g. "that photo isn't a fridge")."""


# --- Configuration ------------------------------------------------------------


def bot_token() -> str:
    return os.getenv("TELEGRAM_BOT_TOKEN", "").strip()


def allowed_chat_id() -> str:
    return os.getenv("TELEGRAM_CHAT_ID", "").strip()


def configured() -> bool:
    """The bot can answer webhooks (it has a token)."""
    return bool(bot_token())


def can_notify() -> bool:
    """The bot knows whom to message (token + chat id)."""
    return bool(bot_token() and allowed_chat_id())


def webhook_secret(token: str | None = None) -> str:
    """The secret Telegram must echo on every webhook call, derived from the bot token.

    ``scripts/telegram_setup.py`` registers the webhook with this value and the web layer
    checks it, so only Telegram (which knows it) can call the webhook.
    """
    token = bot_token() if token is None else token
    return hmac.new(token.encode(), b"frost-telegram-webhook", hashlib.sha256).hexdigest()


def secret_matches(header_value: str | None) -> bool:
    return bool(configured() and header_value) and hmac.compare_digest(
        str(header_value), webhook_secret()
    )


# --- Bot API ------------------------------------------------------------------


def call(method: str, payload: Mapping[str, Any] | None = None, *, timeout: int = TIMEOUT) -> Any:
    """Call one Bot API method and return its ``result``.

    Raises:
        TelegramError: Not configured, unreachable, or Telegram said no. The message never
            includes the token-bearing URL.
    """
    token = bot_token()
    if not token:
        raise TelegramError("TELEGRAM_BOT_TOKEN is not set")
    try:
        response = requests.post(
            f"{API_BASE}/bot{token}/{method}", json=dict(payload or {}), timeout=timeout
        )
    except requests.RequestException:
        raise TelegramError(f"Telegram unreachable ({method})") from None
    try:
        data = response.json()
    except ValueError:
        data = {}
    if not data.get("ok"):
        description = str(data.get("description") or "")[:200]
        raise TelegramError(f"Telegram {method} failed (HTTP {response.status_code}) {description}")
    return data.get("result")


def download_file(file_id: str, *, max_bytes: int = MAX_PHOTO_BYTES) -> bytes:
    """Fetch a file the user sent (e.g. a photo); refuses anything over ``max_bytes``."""
    info = call("getFile", {"file_id": file_id}) or {}
    if int(info.get("file_size") or 0) > max_bytes:
        raise UserFacingError("That photo is too big — please send a smaller one.")
    path = info.get("file_path")
    if not path:
        raise TelegramError("Telegram getFile returned no path")
    try:
        response = requests.get(
            f"{API_BASE}/file/bot{bot_token()}/{path}", timeout=60, stream=True
        )
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(64 * 1024):
            data.extend(chunk)
            if len(data) > max_bytes:
                raise UserFacingError("That photo is too big — please send a smaller one.")
    except requests.RequestException:
        raise TelegramError("Couldn't download the photo from Telegram") from None
    return bytes(data)


def send(
    text: str,
    actions: Sequence[Mapping[str, Any]] | None = None,
    *,
    chat_id: str | int | None = None,
) -> Any:
    """Send ``text`` (light Markdown: ``**bold**``) with ✅/✖ buttons for ``actions``."""
    payload: dict[str, Any] = {
        "chat_id": chat_id if chat_id is not None else allowed_chat_id(),
        "text": to_html(text),
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    markup = keyboard(actions or [])
    if markup:
        payload["reply_markup"] = markup
    return call("sendMessage", payload)


# --- Formatting ---------------------------------------------------------------

_BOLD = re.compile(r"\*\*(.+?)\*\*", re.DOTALL)


def to_html(text: str) -> str:
    """Escape for Telegram's HTML mode and turn ``**bold**`` into ``<b>bold</b>``."""
    text = str(text or "").strip()
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT].rstrip() + "…"
    return _BOLD.sub(r"<b>\1</b>", html.escape(text, quote=False))


def keyboard(actions: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """One row per pending action: ``✅ Do 1`` / ``✖ Skip 1`` (callback ``ok:<id>``/``no:<id>``)."""
    rows = []
    for number, action in enumerate(list(actions)[:MAX_BUTTONS], start=1):
        if action.get("id") is None:
            continue
        action_id = int(action["id"])
        rows.append([
            {"text": f"✅ Do {number}", "callback_data": f"ok:{action_id}"},
            {"text": f"✖ Skip {number}", "callback_data": f"no:{action_id}"},
        ])
    return {"inline_keyboard": rows} if rows else None


def numbered(actions: Sequence[Mapping[str, Any]]) -> str:
    """The text list that the buttons' numbers refer to."""
    return "\n".join(
        f"{number}. {action.get('summary') or action.get('tool')}"
        for number, action in enumerate(list(actions)[:MAX_BUTTONS], start=1)
    )


def briefing_text(briefing: Mapping[str, Any]) -> str:
    """A briefing as a Telegram message (headline, detail lines, numbered suggestions)."""
    body = briefing.get("body") or {}
    parts = [f"🧊 **Frost** — {briefing.get('headline') or 'Fridge check'}"]
    lines = [str(line) for line in body.get("lines") or []]
    if lines:
        parts.append("\n".join(f"• {line}" for line in lines))
    actions = briefing.get("actions") or []
    if actions:
        parts.append("Want me to do any of these?\n" + numbered(actions))
    return "\n\n".join(parts)


def scan_text(result: Mapping[str, Any]) -> str:
    """Summarise a scan result."""
    items = list(result.get("items") or [])
    if not items:
        return "📸 Scanned, but I couldn't spot any food in that photo. Try a clearer shot?"
    rows = []
    for item in items[:25]:
        count = int(item.get("count") or 1)
        fresh = str(item.get("freshness") or "")
        tag = {"use_soon": " (use soon)", "spoiled": " (looks spoiled)",
               "ripe": " (ripe)"}.get(fresh, "")
        times = f" ×{count}" if count > 1 else ""
        rows.append(f"• {item.get('name')}{times}{tag}")
    more = f"\n…and {len(items) - 25} more" if len(items) > 25 else ""
    unknown = len(result.get("unidentified") or [])
    tail = f"\n\n({unknown} thing(s) I couldn't identify.)" if unknown else ""
    return f"📸 Scanned! Your fridge now has **{len(items)}** item(s):\n" + "\n".join(rows) + more + tail


HELP_TEXT = (
    "Hi, I'm **Frost** 🧊 — your fridge, on Telegram.\n\n"
    "• Send me a **photo** of your fridge and I'll scan it.\n"
    "• Ask me anything: \"what can I cook tonight?\", \"I'm vegetarian\", \"I made dal\".\n"
    "• /brief — check the fridge now\n"
    "• /fridge — what's in it\n"
    "• /shopping — your shopping list\n\n"
    "I'll also message you on my own when something is about to go off. Anything that "
    "changes your fridge waits for your ✅."
)


# --- Update handling --------------------------------------------------------------


@dataclass
class Hooks:
    """What the bot can do, supplied by the web layer (keeps this module storage-free)."""

    ask_chef: Callable[[str], Mapping[str, Any]]          # → {"answer", "actions"}
    confirm: Callable[[int], tuple[Mapping[str, Any], int]]  # → (response body, http status)
    cancel: Callable[[int], tuple[Mapping[str, Any], int]]
    scan: Callable[[bytes], Mapping[str, Any]]            # → scan result; UserFacingError
    check_fridge: Callable[[bool], Mapping[str, Any] | None]  # force → briefing or None
    inventory: Callable[[], Mapping[str, Any] | None]
    shopping: Callable[[], Sequence[Mapping[str, Any]]]


def handle_update(update: Mapping[str, Any], hooks: Hooks) -> str:
    """Handle one webhook update; returns a short label of what happened (for logs/tests).

    Never raises: a failure is logged and, where possible, reported to the user, so
    Telegram doesn't keep retrying the same update.
    """
    try:
        if "callback_query" in update:
            return _handle_button(update["callback_query"], hooks)
        message = update.get("message")  # edits are ignored: no re-running a question
        if message:
            return _handle_message(message, hooks)
        return "ignored"
    except Exception:  # noqa: BLE001 — a webhook must always answer 200
        logger.exception("Telegram update failed")
        chat = _chat_of(update)
        if chat and _allowed(chat):
            _safe_send("Sorry — something went wrong on my side. Please try again.", chat=chat)
        return "error"


def _chat_of(update: Mapping[str, Any]) -> str | None:
    message = (update.get("callback_query") or {}).get("message") or update.get("message") or {}
    chat = (message.get("chat") or {}).get("id")
    return None if chat is None else str(chat)


def _allowed(chat_id: str) -> bool:
    allowed = allowed_chat_id()
    return bool(allowed) and hmac.compare_digest(str(chat_id), allowed)


def _safe_send(text: str, actions=None, *, chat: str | None = None) -> None:
    try:
        send(text, actions, chat_id=chat)
    except TelegramError as exc:
        logger.warning("Telegram send failed: %s", exc)


def _handle_message(message: Mapping[str, Any], hooks: Hooks) -> str:
    chat = str((message.get("chat") or {}).get("id", ""))
    text = str(message.get("text") or message.get("caption") or "").strip()
    if not _allowed(chat):
        if not allowed_chat_id() and text.startswith("/start"):
            # First-time setup helper: tell the owner which id to put in TELEGRAM_CHAT_ID.
            _safe_send(f"Almost set up! Add TELEGRAM_CHAT_ID={chat} to the app's settings, "
                       "then redeploy.", chat=chat)
            return "setup-hint"
        logger.info("Ignoring Telegram message from an unknown chat")
        return "unauthorized"

    photo = _photo_id(message)
    if photo:
        return _handle_photo(photo, hooks, chat)

    command = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
    if command in ("/start", "/help"):
        _safe_send(HELP_TEXT, chat=chat)
        return "help"
    if command == "/brief":
        briefing = hooks.check_fridge(True)
        if briefing:
            _safe_send(briefing_text(briefing), briefing.get("actions"), chat=chat)
        else:
            _safe_send("Nothing urgent in your fridge right now. 👍", chat=chat)
        return "brief"
    if command == "/fridge":
        _safe_send(_fridge_text(hooks.inventory()), chat=chat)
        return "fridge"
    if command == "/shopping":
        _safe_send(_shopping_text(hooks.shopping()), chat=chat)
        return "shopping"
    if not text:
        _safe_send("Send me a photo of your fridge, or ask me something. /help", chat=chat)
        return "empty"

    result = hooks.ask_chef(text[:1000])
    answer = str(result.get("answer") or "I'm not sure — try asking another way?")
    actions = [a for a in result.get("actions") or [] if a.get("status", "pending") == "pending"]
    if actions:
        answer += "\n\nWaiting for your OK:\n" + numbered(actions)
    _safe_send(answer, actions, chat=chat)
    return "chef"


def _photo_id(message: Mapping[str, Any]) -> str | None:
    photos = message.get("photo") or []
    if photos:  # several sizes; the last is the largest
        return str(photos[-1].get("file_id"))
    document = message.get("document") or {}
    if str(document.get("mime_type") or "").startswith("image/"):
        return str(document.get("file_id"))
    return None


def _handle_photo(file_id: str, hooks: Hooks, chat: str) -> str:
    try:
        call("sendChatAction", {"chat_id": chat, "action": "typing"})
    except TelegramError:
        pass  # cosmetic only
    try:
        image = download_file(file_id)
        result = hooks.scan(image)
    except UserFacingError as exc:
        _safe_send(f"⚠️ {exc}", chat=chat)
        return "scan-failed"
    _safe_send(scan_text(result), chat=chat)
    briefing = hooks.check_fridge(False)
    if briefing:
        _safe_send(briefing_text(briefing), briefing.get("actions"), chat=chat)
    return "scan"


def _handle_button(query: Mapping[str, Any], hooks: Hooks) -> str:
    query_id = query.get("id")
    message = query.get("message") or {}
    chat = str((message.get("chat") or {}).get("id", ""))
    if not _allowed(chat):
        _answer(query_id, "Not allowed.")
        return "unauthorized"
    verb, _, raw_id = str(query.get("data") or "").partition(":")
    if verb not in ("ok", "no") or not raw_id.isdigit():
        _answer(query_id, "")
        return "ignored"
    action_id = int(raw_id)
    body, status = (hooks.confirm if verb == "ok" else hooks.cancel)(action_id)
    if status < 300:
        summary = str(((body.get("action") or {}).get("summary")) or "")
        toast = "Done ✅" if verb == "ok" else "Skipped"
        reply = (f"✅ Done: {summary}" if summary else "✅ Done.") if verb == "ok" else "✖ Skipped."
    else:
        toast = str(body.get("error") or "Couldn't do that.")[:190]
        reply = f"⚠️ {toast}"
    _answer(query_id, toast)
    _drop_buttons(message, action_id)
    _safe_send(reply, chat=chat)
    return "confirmed" if verb == "ok" and status < 300 else ("skipped" if status < 300 else "failed")


def _answer(query_id: Any, text: str) -> None:
    if query_id is None:
        return
    try:
        call("answerCallbackQuery", {"callback_query_id": query_id, "text": text[:190]})
    except TelegramError as exc:
        logger.info("answerCallbackQuery failed: %s", exc)


def _drop_buttons(message: Mapping[str, Any], action_id: int) -> None:
    """Remove the handled action's button row so it can't be pressed twice."""
    rows = ((message.get("reply_markup") or {}).get("inline_keyboard")) or []
    keep = [row for row in rows
            if not any(str(b.get("callback_data", "")).endswith(f":{action_id}") for b in row)]
    try:
        call("editMessageReplyMarkup", {
            "chat_id": (message.get("chat") or {}).get("id"),
            "message_id": message.get("message_id"),
            "reply_markup": {"inline_keyboard": keep},
        })
    except TelegramError as exc:
        logger.info("Couldn't update the buttons: %s", exc)


def _fridge_text(inventory: Mapping[str, Any] | None) -> str:
    items = list((inventory or {}).get("items") or [])
    if not items:
        return "Your fridge is empty (or not scanned yet). Send me a photo to scan it! 📸"
    rows = []
    for item in items[:40]:
        count = int(item.get("count") or 1)
        rows.append(f"• {item.get('name')}" + (f" ×{count}" if count > 1 else ""))
    return f"🧊 **In your fridge** ({len(items)}):\n" + "\n".join(rows)


def _shopping_text(rows: Sequence[Mapping[str, Any]]) -> str:
    open_rows = [r for r in rows if not r.get("done")]
    if not open_rows:
        return "🛒 Your shopping list is empty."
    lines = []
    for row in open_rows[:40]:
        qty = row.get("qty")
        lines.append(f"• {row.get('name')}" + (f" ({qty})" if qty else ""))
    return f"🛒 **Shopping list** ({len(open_rows)}):\n" + "\n".join(lines)
