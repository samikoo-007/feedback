"""Reminder + deactivation job (python -m reminders)."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

# Ensure app dir on path when run as script
APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from config import get_settings
from db import (
    connect,
    deactivate_expired,
    fetch_due_reminders,
    get_setting,
    has_invitation_email,
    mark_reminder_sent,
)
from mail import render_template, send_email

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("feedback.reminders")


def _template(conn, kind: str, lang: str = "fi") -> tuple[str, str]:
    subject = get_setting(conn, f"{kind}_subject_{lang}") or get_setting(conn, f"{kind}_subject_fi") or ""
    body = get_setting(conn, f"{kind}_body_{lang}") or get_setting(conn, f"{kind}_body_fi") or ""
    return subject, body


def run() -> dict:
    settings = get_settings()
    base = settings["public_base_url"]
    deactivated = deactivate_expired()
    due = fetch_due_reminders()
    sent = 0
    errors = 0
    skipped_no_email = 0

    with connect() as conn:
        for inv in due:
            if not has_invitation_email(inv.get("email")):
                skipped_no_email += 1
                continue
            action = inv["_action"]
            kind = "reminder1" if action == "reminder1" else "reminder2"
            subject, body = _template(conn, kind, "fi")
            link = f"{base}/?token={inv['token']}&pin={inv.get('pin') or ''}"
            try:
                send_email(
                    to_addr=inv["email"],
                    subject=render_template(subject, link=link, pin=inv.get("pin") or ""),
                    body=render_template(body, link=link, pin=inv.get("pin") or ""),
                )
                mark_reminder_sent(inv["id"], 1 if action == "reminder1" else 2)
                sent += 1
            except Exception:
                logger.exception("Failed reminder id=%s", inv["id"])
                errors += 1

    result = {
        "deactivated": deactivated,
        "due": len(due),
        "sent": sent,
        "errors": errors,
        "skipped_no_email": skipped_no_email,
    }
    logger.info("Reminders done: %s", result)
    return result


if __name__ == "__main__":
    run()
