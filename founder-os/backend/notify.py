"""Outbound notifications: Telegram Bot API + generic webhook.

Both are optional and configured by env (see .env.example). send() never
raises — a failed notification must never break planning or the worker.
"""
import logging
from datetime import datetime, timezone

import httpx

import config

log = logging.getLogger("founder_os.notify")


def status() -> dict:
    return {
        "telegram": bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID),
        "webhook": bool(config.NOTIFY_WEBHOOK_URL),
    }


def send(title: str, body: str) -> dict:
    """Send to every configured channel. Returns {sent:[...], errors:[...]}."""
    sent: list[str] = []
    errors: list[str] = []
    text = f"{title}\n{body}".strip() if body else title

    if config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID:
        try:
            r = httpx.post(
                f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": config.TELEGRAM_CHAT_ID,
                    "text": text,
                    "disable_web_page_preview": True,
                },
                timeout=15.0,
            )
            r.raise_for_status()
            sent.append("telegram")
        except Exception as e:  # noqa: BLE001 - notification failures are non-fatal
            errors.append(f"telegram: {e}")
            log.warning("telegram send failed: %s", e)

    if config.NOTIFY_WEBHOOK_URL:
        try:
            r = httpx.post(
                config.NOTIFY_WEBHOOK_URL,
                json={
                    "title": title,
                    "text": text,
                    "source": "founder-os",
                    "ts": datetime.now(timezone.utc).isoformat(),
                },
                timeout=15.0,
            )
            r.raise_for_status()
            sent.append("webhook")
        except Exception as e:  # noqa: BLE001
            errors.append(f"webhook: {e}")
            log.warning("webhook send failed: %s", e)

    return {"sent": sent, "errors": errors}
