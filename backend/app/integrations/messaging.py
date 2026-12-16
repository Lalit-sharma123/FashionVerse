"""Outbound email and SMS. Delivery runs in Celery workers; these functions do the actual send."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage

import httpx

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)


def send_email(to: str, subject: str, text_body: str, html_body: str | None = None) -> None:
    if not settings.SMTP_HOST:
        log.info("email_not_configured", to_domain=to.split("@")[-1], subject=subject)
        return
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as smtp:
        smtp.starttls()
        if settings.SMTP_USERNAME:
            smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        smtp.send_message(msg)


def send_sms(phone: str, text: str) -> None:
    if settings.SMS_PROVIDER == "console":
        if settings.APP_ENV == "development":
            log.info("sms_console_provider", phone_suffix=phone[-4:], text=text)  # dev only: shows the OTP
        else:
            log.info("sms_console_provider", phone_suffix=phone[-4:], length=len(text))
        return
    if settings.SMS_PROVIDER == "msg91":
        resp = httpx.post(
            "https://control.msg91.com/api/v5/flow/",
            headers={"authkey": settings.SMS_API_KEY},
            json={"mobiles": phone.lstrip("+"), "message": text},
            timeout=15,
        )
        resp.raise_for_status()
        return
    raise RuntimeError(f"SMS provider {settings.SMS_PROVIDER} not configured")


EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"


def send_expo_push(tokens: list[str], title: str, body: str, data: dict) -> list[str]:
    """Send via Expo push (React Native/Expo apps). Returns tokens Expo reports as no longer registered."""
    if not tokens:
        return []
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if settings.EXPO_PUSH_ACCESS_TOKEN:
        headers["Authorization"] = f"Bearer {settings.EXPO_PUSH_ACCESS_TOKEN}"
    stale: list[str] = []
    for i in range(0, len(tokens), 100):  # Expo accepts up to 100 messages per request
        batch = tokens[i:i + 100]
        payload = [{"to": t, "title": title[:178], "body": body[:500], "data": data, "sound": "default"} for t in batch]
        resp = httpx.post(EXPO_PUSH_URL, json=payload, headers=headers, timeout=15)
        resp.raise_for_status()
        for token, ticket in zip(batch, resp.json().get("data", []), strict=False):
            if ticket.get("status") == "error" and (ticket.get("details") or {}).get("error") == "DeviceNotRegistered":
                stale.append(token)
    return stale
