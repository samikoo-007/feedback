"""SMTP sending via stdlib smtplib."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from config import get_settings

logger = logging.getLogger("feedback.mail")


def smtp_login_test() -> dict:
    """Verify SMTP credentials without sending mail. Never log secrets."""
    s = get_settings()
    context = ssl.create_default_context()
    with smtplib.SMTP(s["smtp_host"], s["smtp_port"], timeout=30) as server:
        server.ehlo()
        if s["smtp_use_tls"]:
            server.starttls(context=context)
            server.ehlo()
        server.login(s["smtp_user"], s["smtp_password"])
    return {"ok": True, "host": s["smtp_host"], "port": s["smtp_port"], "from": s["smtp_from"]}


def send_email(*, to_addr: str, subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = s["smtp_from"]
    msg["To"] = to_addr
    msg.set_content(body)

    context = ssl.create_default_context()
    with smtplib.SMTP(s["smtp_host"], s["smtp_port"], timeout=30) as server:
        server.ehlo()
        if s["smtp_use_tls"]:
            server.starttls(context=context)
            server.ehlo()
        server.login(s["smtp_user"], s["smtp_password"])
        server.send_message(msg)
    logger.info("Email sent to recipient domain=%s", to_addr.split("@")[-1] if "@" in to_addr else "unknown")


def render_template(template: str, *, link: str, pin: str = "") -> str:
    return template.replace("{{link}}", link).replace("{{pin}}", pin)
