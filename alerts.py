"""Alerting helpers for state-change notifications (Console/DB, Email, Telegram)."""

from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

import requests

import database

logger = logging.getLogger(__name__)


def _env_bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def get_alert_channel_status() -> dict[str, bool]:
    """Return which external alert channels are currently configured."""
    email_ready = bool(
        _env_bool("ALERT_EMAIL_ENABLED")
        and os.environ.get("SMTP_HOST")
        and os.environ.get("SMTP_USER")
        and os.environ.get("SMTP_PASSWORD")
        and os.environ.get("ALERT_EMAIL_TO")
    )
    telegram_ready = bool(
        _env_bool("TELEGRAM_ENABLED")
        and os.environ.get("TELEGRAM_BOT_TOKEN")
        and os.environ.get("TELEGRAM_CHAT_ID")
    )
    return {
        "dashboard_log": True,
        "email": email_ready,
        "telegram": telegram_ready,
    }


def send_email_alert(subject: str, body: str) -> tuple[bool, str]:
    """Send an email alert via SMTP using environment configuration."""
    smtp_host = os.environ.get("SMTP_HOST", "")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER", "")
    smtp_password = os.environ.get("SMTP_PASSWORD", "")
    recipient = os.environ.get("ALERT_EMAIL_TO", "")

    if not all([smtp_host, smtp_user, smtp_password, recipient]):
        return False, "Missing SMTP configuration"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("ALERT_EMAIL_FROM", smtp_user)
    msg["To"] = recipient
    msg.set_content(body)

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
        return True, "Sent"
    except Exception as exc:
        logger.error("Failed to send email alert: %s", exc)
        return False, str(exc)


def send_telegram_alert(message: str) -> tuple[bool, str]:
    """Send a Telegram alert via the Bot API."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return False, "Missing Telegram credentials"

    api_url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        resp = requests.post(
            api_url,
            json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
            timeout=10,
        )
        if resp.ok:
            return True, "Sent"
        return False, f"HTTP {resp.status_code}: {resp.text[:150]}"
    except requests.RequestException as exc:
        logger.error("Failed to send Telegram alert: %s", exc)
        return False, str(exc)


def notify_state_change(
    site_id: int,
    site_name: str,
    url: str,
    event_type: str,
    reason: str,
) -> None:
    """
    Dispatch notifications across enabled channels when a site changes state
    (e.g., UP -> DOWN or DOWN -> RECOVERED).
    """
    if event_type == "DOWN":
        headline = f"[DOWN] {site_name} is unreachable"
    else:
        headline = f"[RECOVERED] {site_name} is back UP"

    body = f"{headline}\nURL: {url}\nDetails: {reason}"
    logger.warning("ALERT %s | %s (%s) - %s", event_type, site_name, url, reason)

    channels_sent = ["dashboard"]
    status = get_alert_channel_status()

    if status["email"]:
        ok, _ = send_email_alert(headline, body)
        if ok:
            channels_sent.append("email")

    if status["telegram"]:
        tg_text = f"<b>{headline}</b>\nURL: {url}\nDetails: {reason}"
        ok, _ = send_telegram_alert(tg_text)
        if ok:
            channels_sent.append("telegram")

    database.save_alert_log(
        site_id=site_id,
        site_name=site_name,
        url=url,
        event_type=event_type,
        channel=", ".join(channels_sent),
        message=reason,
    )
