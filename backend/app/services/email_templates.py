"""Transactional email bodies (plain text + minimal HTML). All dynamic values are escaped."""

from __future__ import annotations

from html import escape

from app.core.config import settings


def _layout(title: str, body_html: str) -> str:
    return (
        "<!doctype html><html><body style=\"font-family:Georgia,serif;background:#faf7f2;color:#111;padding:24px\">"
        f"<div style=\"max-width:560px;margin:auto;background:#fff;padding:32px;border:1px solid #e9e2d6\">"
        f"<h1 style=\"font-weight:400;letter-spacing:.02em\">{escape(title)}</h1>{body_html}"
        f"<p style=\"color:#777;font-size:12px;margin-top:32px\">{escape(settings.APP_NAME)}</p></div></body></html>"
    )


def verification_email(name: str, token: str) -> tuple[str, str, str]:
    link = f"{settings.FRONTEND_BASE_URL}/verify-email?token={token}"
    text = f"Hi {name},\n\nConfirm your email address: {link}\n\nThis link expires in 24 hours."
    html = _layout("Confirm your email", f"<p>Hi {escape(name)},</p><p><a href=\"{escape(link)}\">Confirm your "
                   "email address</a>. This link expires in 24 hours.</p>")
    return "Confirm your FashionVerse email", text, html


def password_reset_email(name: str, token: str) -> tuple[str, str, str]:
    link = f"{settings.FRONTEND_BASE_URL}/reset-password?token={token}"
    text = (f"Hi {name},\n\nReset your password: {link}\n\nThis link expires in 30 minutes. "
            "If you didn't ask for this, ignore this email.")
    html = _layout("Reset your password", f"<p>Hi {escape(name)},</p><p><a href=\"{escape(link)}\">Reset your "
                   "password</a>. The link expires in 30 minutes.</p><p>If you didn't ask for this, ignore this "
                   "email.</p>")
    return "Reset your FashionVerse password", text, html


def otp_email(name: str, code: str) -> tuple[str, str, str]:
    text = f"Hi {name},\n\nYour sign-in code is {code}. It expires in 10 minutes. Never share it with anyone."
    html = _layout("Your sign-in code", f"<p>Hi {escape(name)},</p><p style=\"font-size:28px;letter-spacing:.3em\">"
                   f"{escape(code)}</p><p>It expires in 10 minutes. Never share it with anyone.</p>")
    return f"{code} is your FashionVerse code", text, html


def security_alert_email(name: str, device: str) -> tuple[str, str, str]:
    text = (f"Hi {name},\n\nWe noticed a sign-in from a new device: {device}.\nIf this wasn't you, reset your "
            "password and sign out of other sessions in Settings > Security.")
    html = _layout("New sign-in detected", f"<p>Hi {escape(name)},</p><p>We noticed a sign-in from a new device: "
                   f"<b>{escape(device)}</b>.</p><p>If this wasn't you, reset your password and sign out of other "
                   "sessions in Settings &gt; Security.</p>")
    return "New sign-in to your FashionVerse account", text, html


def notification_email(name: str, title: str, body: str) -> tuple[str, str, str]:
    text = f"Hi {name},\n\n{title}\n\n{body}\n\nManage notification preferences in Settings."
    html = _layout(title, f"<p>Hi {escape(name)},</p><p>{escape(body)}</p>"
                   "<p style=\"color:#777\">Manage notification preferences in Settings.</p>")
    return title, text, html
