"""Telegram notifications (optional — set TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID in .env)."""
import os

import requests

from .config import load_env


def telegram(text):
    load_env()
    tok = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return False
    try:
        requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                      json={"chat_id": chat, "text": text[:4000]}, timeout=10)
        return True
    except Exception:
        return False
