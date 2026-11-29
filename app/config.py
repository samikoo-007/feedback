"""Application configuration from environment (.env)."""
from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

logger = logging.getLogger("feedback.config")

# Juurihakemisto: tuotannossa /home/feedback. Dev/testit: FEEDBACK_HOME=<polku>.
HOME = Path(os.getenv("FEEDBACK_HOME", "/home/feedback"))
APP_DIR = HOME / "app"
DATA_DIR = HOME / "data"
LOGS_DIR = HOME / "logs"
DB_PATH = DATA_DIR / "feedback.db"
ENV_PATH = HOME / ".env"

load_dotenv(ENV_PATH)

# Palautteen kohteet (taloyhtiöt) eivät ole koodissa: ne luetaan tiedostosta,
# jota ei julkaista. Malli: targets.example.json (repon juuressa).
TARGETS_PATH = Path(os.getenv("FEEDBACK_TARGETS_FILE", str(HOME / "targets.json")))


def _req(name: str) -> str:
    value = (os.getenv(name) or "").strip()
    if not value:
        raise RuntimeError(f"Missing required env var: {name}")
    return value


@lru_cache(maxsize=1)
def get_settings() -> dict:
    return {
        "public_base_url": _req("PUBLIC_BASE_URL").rstrip("/"),
        "host": os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1",
        "port": int(os.getenv("PORT", "8520")),
        # Vain ensiasennukseen: hash luodaan tästä, jos tietokannassa ei ole vielä hashia.
        # Sen jälkeen voi poistaa .env:stä. Vaihto: python set_admin_password.py
        "admin_password": (os.getenv("ADMIN_PASSWORD") or "").strip(),
        "session_secret": _req("SESSION_SECRET"),
        "smtp_host": _req("SMTP_HOST"),
        "smtp_port": int(os.getenv("SMTP_PORT", "587")),
        "smtp_user": _req("SMTP_USER"),
        "smtp_password": _req("SMTP_PASSWORD"),
        "smtp_from": _req("SMTP_FROM"),
        "smtp_use_tls": (os.getenv("SMTP_USE_TLS", "true").strip().lower() in ("1", "true", "yes")),
        "turnstile_site_key": (os.getenv("TURNSTILE_SITE_KEY") or "").strip(),
        "turnstile_secret": (os.getenv("TURNSTILE_SECRET") or "").strip(),
        "db_path": str(DB_PATH),
        "home": str(HOME),
    }


ROLES = [
    "Hallituksen jäsen / Puheenjohtaja",
    "Isännöitsijä / Asiantuntija",
    "Osakas / Asukas",
    "Urakoitsija / Yhteistyökumppani",
    "Muu",
]

STRENGTHS = [
    "Aktiivinen & aloitteellinen",
    "Selkeä viestijä",
    "Talous- ja/tai hankeosaaja",
    "Ratkaisukeskeinen",
    "Strateginen & pitkäjänteinen",
    "Tasapuolinen & riippumaton",
]

def load_targets(path: Path = TARGETS_PATH) -> list[str]:
    """Lue kohteet JSON-tiedostosta: {"targets": ["Nimi", ...]} tai pelkkä lista.

    Puuttuva tai rikkinäinen tiedosto → tyhjä lista ja varoitus lokiin
    (kutsuja ei voi luoda, mutta olemassa olevat kutsulinkit toimivat).
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logger.warning("Kohdetiedostoa ei löydy: %s (kutsuja ei voi luoda)", path)
        return []
    except (OSError, ValueError) as exc:
        logger.error("Kohdetiedoston luku epäonnistui: %s (%s)", path, exc)
        return []
    items = data.get("targets") if isinstance(data, dict) else data
    if not isinstance(items, list):
        logger.error("Kohdetiedostossa ei ole listaa: %s", path)
        return []
    targets = [str(t).strip() for t in items if str(t).strip()]
    return list(dict.fromkeys(targets))


TARGETS = load_targets()

DEFAULT_TEMPLATES = {
    "invite_subject_fi": "Kutsu: anna palautetta",
    "invite_body_fi": (
        "Hei,\n\nSinut on kutsuttu antamaan anonyymi palaute.\n\n"
        "Avaa tämä linkki selaimessa (koko rivi on linkki):\n\n"
        "{{link}}\n\n"
        "PIN-koodi (neljä numeroa): {{pin}}\n\n"
        "Kiitos!\n"
    ),
    "invite_subject_se": "Inbjudan: lämna feedback",
    "invite_body_se": (
        "Hej,\n\nDu är inbjuden att lämna anonym feedback.\n\n"
        "Öppna denna länk i webbläsaren:\n\n"
        "{{link}}\n\n"
        "PIN-kod (fyra siffror): {{pin}}\n\n"
        "Tack!\n"
    ),
    "invite_subject_en": "Invitation: leave feedback",
    "invite_body_en": (
        "Hi,\n\nYou are invited to leave anonymous feedback.\n\n"
        "Open this link in your browser:\n\n"
        "{{link}}\n\n"
        "PIN code (four digits): {{pin}}\n\n"
        "Thank you!\n"
    ),
    "reminder1_subject_fi": "Muistutus: palaute odottaa",
    "reminder1_body_fi": (
        "Hei,\n\nMuistutus anonyymistä palautteesta.\n\n"
        "{{link}}\n\n"
        "PIN: {{pin}}\n\nKiitos!\n"
    ),
    "reminder1_subject_se": "Påminnelse: feedback väntar",
    "reminder1_body_se": (
        "Hej,\n\nPåminnelse om anonym feedback.\n\n"
        "{{link}}\n\n"
        "PIN: {{pin}}\n\nTack!\n"
    ),
    "reminder1_subject_en": "Reminder: feedback pending",
    "reminder1_body_en": (
        "Hi,\n\nReminder about anonymous feedback.\n\n"
        "{{link}}\n\n"
        "PIN: {{pin}}\n\nThank you!\n"
    ),
    "reminder2_subject_fi": "Viimeinen muistutus: palaute",
    "reminder2_body_fi": (
        "Hei,\n\nViimeinen muistutus. Linkki vanhenee pian.\n\n"
        "{{link}}\n\n"
        "PIN: {{pin}}\n\nKiitos!\n"
    ),
    "reminder2_subject_se": "Sista påminnelsen: feedback",
    "reminder2_body_se": (
        "Hej,\n\nSista påminnelsen. Länken upphör snart.\n\n"
        "{{link}}\n\n"
        "PIN: {{pin}}\n\nTack!\n"
    ),
    "reminder2_subject_en": "Final reminder: feedback",
    "reminder2_body_en": (
        "Hi,\n\nFinal reminder. The link will expire soon.\n\n"
        "{{link}}\n\n"
        "PIN: {{pin}}\n\nThank you!\n"
    ),
}
