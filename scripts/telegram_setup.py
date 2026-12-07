"""One-time setup for the Frost Telegram bot.

Before running: create a bot with @BotFather in Telegram, put its token in ``.env`` as
``TELEGRAM_BOT_TOKEN=...``, then send your new bot any message (e.g. "hi").

    python scripts/telegram_setup.py                 # 1. check the token, find your chat id
    python scripts/telegram_setup.py --connect URL   # 2. point the bot at your live site
    python scripts/telegram_setup.py --test          # 3. send yourself a test message
    python scripts/telegram_setup.py --status        # see where the bot points / last error

``URL`` is your deployed site, e.g. https://fridge-mu-fawn.vercel.app. The bot token is read
from ``.env`` and never printed.
"""

from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dotenv import load_dotenv  # noqa: E402

import telegram_bot  # noqa: E402


def find_chat() -> int:
    """Check the token and print the chat id of whoever messaged the bot."""
    me = telegram_bot.call("getMe")
    print(f"Token OK - your bot is @{me.get('username')}.")
    info = telegram_bot.call("getWebhookInfo") or {}
    if info.get("url"):
        print("The bot is already connected to a site, so new chats can't be listed here.")
        print("If you still need your chat id: send /start to the bot - while TELEGRAM_CHAT_ID")
        print("is unset, the bot replies with it.")
        return 0
    updates = telegram_bot.call("getUpdates", {"limit": 20}) or []
    chats = {}
    for update in updates:
        chat = (update.get("message") or {}).get("chat") or {}
        if chat.get("id") is not None:
            chats[chat["id"]] = chat.get("first_name") or chat.get("title") or ""
    if not chats:
        print(f"\nNo messages yet. Open Telegram, send @{me.get('username')} a message "
              "(e.g. 'hi'), then run this again.")
        return 1
    print("\nAdd this line to .env AND to Vercel (Settings -> Environment Variables):")
    for chat_id, name in chats.items():
        print(f"  TELEGRAM_CHAT_ID={chat_id}" + (f"    # {name}" if name else ""))
    return 0


def connect(url: str) -> int:
    """Register the live site's webhook (with the derived secret) with Telegram."""
    url = url.rstrip("/")
    if not url.startswith("https://"):
        print("The site address must start with https://")
        return 1
    telegram_bot.call("setWebhook", {
        "url": f"{url}/api/telegram/webhook",
        "secret_token": telegram_bot.webhook_secret(),
        "allowed_updates": ["message", "callback_query"],
        "drop_pending_updates": True,
    })
    telegram_bot.call("setMyCommands", {"commands": [
        {"command": "brief", "description": "Check my fridge now"},
        {"command": "fridge", "description": "What's in my fridge"},
        {"command": "shopping", "description": "My shopping list"},
        {"command": "help", "description": "What can you do?"},
    ]})
    print(f"Connected: Telegram will now send the bot's messages to {url}")
    print("Make sure TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are also set in Vercel (then Redeploy).")
    return 0


def status() -> int:
    info = telegram_bot.call("getWebhookInfo") or {}
    print(f"Connected to : {info.get('url') or '(nothing - run --connect)'}")
    print(f"Waiting msgs : {info.get('pending_update_count', 0)}")
    if info.get("last_error_message"):
        print(f"Last error   : {info['last_error_message']}")
    return 0


def test() -> int:
    if not telegram_bot.allowed_chat_id():
        print("Set TELEGRAM_CHAT_ID in .env first (run this script with no options to find it).")
        return 1
    telegram_bot.send("👋 Test from Frost — the bot can reach you. Send /help to see what I can do.")
    print("Sent! Check Telegram.")
    return 0


def main() -> int:
    load_dotenv(os.path.join(ROOT, ".env"))
    parser = argparse.ArgumentParser(description="Set up the Frost Telegram bot.")
    parser.add_argument("--connect", metavar="URL", help="point the bot at your live site")
    parser.add_argument("--test", action="store_true", help="send yourself a test message")
    parser.add_argument("--status", action="store_true", help="show the bot's connection")
    args = parser.parse_args()

    if not telegram_bot.configured():
        print("TELEGRAM_BOT_TOKEN is missing from .env. Create a bot with @BotFather in")
        print("Telegram, copy the token it gives you, and add: TELEGRAM_BOT_TOKEN=<token>")
        return 1
    try:
        if args.connect:
            return connect(args.connect)
        if args.test:
            return test()
        if args.status:
            return status()
        return find_chat()
    except telegram_bot.TelegramError as exc:
        print(f"Telegram said no: {exc}")
        if "401" in str(exc) or "Unauthorized" in str(exc):
            print("The token looks wrong - copy it again from @BotFather.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
