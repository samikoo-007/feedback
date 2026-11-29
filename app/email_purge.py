"""Weekly privacy job: clear emails from used / deactivated invitations."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from db import deactivate_expired, init_db, purge_invitation_emails

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("feedback.email_purge")


def run() -> dict:
    """Deactivate expired invites first, then purge emails. Responses untouched."""
    init_db()
    deactivated = deactivate_expired()
    purged = purge_invitation_emails()
    result = {"deactivated": deactivated, **purged}
    logger.info("Email purge job done: %s", result)
    return result


if __name__ == "__main__":
    run()
