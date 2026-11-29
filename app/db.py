"""SQLite persistence for feedback service."""
from __future__ import annotations

import json
import logging
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from config import DB_PATH, DEFAULT_TEMPLATES, LOGS_DIR, get_settings
from auth import hash_password, verify_password

logger = logging.getLogger("feedback.db")


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    settings = get_settings()
    path = Path(settings["db_path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS responses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    role TEXT NOT NULL,
    nps INTEGER NOT NULL CHECK (nps >= 0 AND nps <= 10),
    strengths TEXT NOT NULL,
    comment TEXT,
    target TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invitations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    pin TEXT,
    target TEXT,
    is_used INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    used_at TEXT,
    reminder_count INTEGER NOT NULL DEFAULT 0,
    last_reminder_at TEXT,
    deactivates_at TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_invitations_token ON invitations(token);
CREATE INDEX IF NOT EXISTS idx_invitations_active ON invitations(is_active, is_used);
"""


def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    return row["value"]


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def _migrate(conn: sqlite3.Connection) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(invitations)").fetchall()}
    if "pin" not in cols:
        conn.execute("ALTER TABLE invitations ADD COLUMN pin TEXT")
    if "target" not in cols:
        conn.execute("ALTER TABLE invitations ADD COLUMN target TEXT")
    # Remove legacy shared PIN setting if present
    conn.execute("DELETE FROM settings WHERE key = 'pin_hash'")
    pin_file = LOGS_DIR / "bootstrap_pin.txt"
    if pin_file.exists():
        pin_file.unlink()
        logger.info("Removed legacy bootstrap_pin.txt (per-invitation PIN model)")


def _email_present_sql() -> str:
    """SQL fragment: invitation still has a real email (not privacy-purged)."""
    return "email IS NOT NULL AND TRIM(email) != ''"


def init_db() -> dict[str, Any]:
    """Initialize schema and settings. PIN is per invitation, not global."""
    settings = get_settings()

    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)

        # Only seed missing template keys — never overwrite admin-saved templates
        for key, value in DEFAULT_TEMPLATES.items():
            if get_setting(conn, key) is None:
                set_setting(conn, key, value)

        if get_setting(conn, "public_stats_enabled") is None:
            set_setting(conn, "public_stats_enabled", "0")

        if get_setting(conn, "admin_password_hash") is None:
            if settings["admin_password"]:
                set_setting(conn, "admin_password_hash", hash_password(settings["admin_password"]))
            else:
                logger.warning("Admin-salasanaa ei ole asetettu: aja python set_admin_password.py")

    return {"ok": True}


def verify_admin_password(password: str) -> bool:
    """Vertaa vain tallennettuun PBKDF2-hashiin (ei selväkielistä .env-vertailua)."""
    if not password:
        return False
    with connect() as conn:
        stored = get_setting(conn, "admin_password_hash")
    if not stored:
        return False
    return verify_password(password, stored)


def set_admin_password(password: str) -> None:
    """Tallenna uusi admin-salasana hashina."""
    with connect() as conn:
        set_setting(conn, "admin_password_hash", hash_password(password))


def generate_invitation_pin() -> str:
    """Fresh 4-digit PIN for one invitation."""
    return f"{secrets.randbelow(10000):04d}"


def public_stats_enabled() -> bool:
    with connect() as conn:
        return get_setting(conn, "public_stats_enabled", "0") == "1"


def get_all_settings_public() -> dict[str, str]:
    """Settings safe for admin UI (no password/pin hashes)."""
    with connect() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    out: dict[str, str] = {}
    for row in rows:
        key = row["key"]
        if key.endswith("_hash") or key in ("admin_password_hash", "pin_hash"):
            continue
        out[key] = row["value"]
    return out


def update_settings(payload: dict[str, Any]) -> None:
    with connect() as conn:
        if "public_stats_enabled" in payload:
            set_setting(
                conn,
                "public_stats_enabled",
                "1" if payload["public_stats_enabled"] in (True, "1", 1, "true") else "0",
            )
        for key, value in payload.items():
            if key in ("public_stats_enabled", "pin"):
                continue
            if key.endswith("_hash"):
                continue
            if key in DEFAULT_TEMPLATES or key.startswith(("invite_", "reminder")):
                set_setting(conn, key, str(value))


def create_invitation(
    email: str,
    token: str,
    pin: str | None = None,
    target: str | None = None,
) -> dict[str, Any]:
    from config import TARGETS

    now = utcnow()
    pin = pin or generate_invitation_pin()
    if not target or target not in TARGETS:
        raise ValueError("Invalid target")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO invitations(email, token, pin, target, is_used, is_active, created_at, reminder_count) "
            "VALUES (?, ?, ?, ?, 0, 1, ?, 0)",
            (email.strip().lower(), token, pin, target, now),
        )
        return {
            "id": cur.lastrowid,
            "email": email.strip().lower(),
            "token": token,
            "pin": pin,
            "target": target,
            "created_at": now,
        }


def get_invitation_by_token(token: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM invitations WHERE token = ?",
            (token,),
        ).fetchone()
    return dict(row) if row else None


def list_invitations(limit: int = 200, *, include_email: bool = False) -> list[dict[str, Any]]:
    """Admin list without emails by default (anonymity for self-admin)."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, email, target, is_used, is_active, created_at, used_at, reminder_count, "
            "last_reminder_at, deactivates_at FROM invitations ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    out = []
    for r in rows:
        item = {
            "id": r["id"],
            "target": r["target"],
            "is_used": r["is_used"],
            "is_active": r["is_active"],
            "created_at": r["created_at"],
            "used_at": r["used_at"],
            "reminder_count": r["reminder_count"],
            "last_reminder_at": r["last_reminder_at"],
            "deactivates_at": r["deactivates_at"],
        }
        if include_email:
            item["email"] = r["email"]
        out.append(item)
    return out


def submit_response(
    *,
    role: str,
    nps: int,
    strengths: list[str],
    comment: str | None,
    invitation_token: str,
) -> int:
    """Insert anonymous response; target comes from invitation (not from client)."""
    now = utcnow()
    strengths_json = json.dumps(strengths, ensure_ascii=False)
    with connect() as conn:
        inv = conn.execute(
            "SELECT id, is_used, is_active, target, email FROM invitations WHERE token = ?",
            (invitation_token,),
        ).fetchone()
        if inv is None or not inv["is_active"] or inv["is_used"]:
            raise ValueError("Invitation invalid or already used")
        if not inv["target"]:
            raise ValueError("Invitation missing target")
        # Atomic claim prevents double submit if two requests race
        claimed = conn.execute(
            "UPDATE invitations SET is_used = 1, used_at = ?, pin = NULL "
            "WHERE id = ? AND is_used = 0 AND is_active = 1",
            (now, inv["id"]),
        )
        if claimed.rowcount != 1:
            raise ValueError("Invitation invalid or already used")
        # Remove unused duplicate invites to the same address (no reminders / ghosts)
        email = (inv["email"] or "").strip()
        if email:
            conn.execute(
                "DELETE FROM invitations "
                "WHERE is_used = 0 AND id != ? AND lower(trim(email)) = lower(?)",
                (inv["id"], email),
            )
        cur = conn.execute(
            "INSERT INTO responses(created_at, role, nps, strengths, comment, target) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (now, role, nps, strengths_json, comment or "", inv["target"]),
        )
        return int(cur.lastrowid)


def _pct_distribution(counts: dict[str, int], total: int) -> list[dict[str, Any]]:
    """Sorted list of {label, count, pct} for dashboard charts."""
    if total <= 0:
        return []
    items = [
        {
            "label": label,
            "count": count,
            "pct": round(100.0 * count / total, 1),
        }
        for label, count in counts.items()
    ]
    items.sort(key=lambda x: (-x["count"], x["label"]))
    return items


def compute_nps(scores: list[int]) -> dict[str, Any]:
    """Classic NPS: (% promoters 9–10) − (% detractors 0–6). Passives 7–8 ignored in formula."""
    if not scores:
        return {
            "nps": None,
            "nps_avg": None,
            "promoters_pct": None,
            "passives_pct": None,
            "detractors_pct": None,
            "promoters": 0,
            "passives": 0,
            "detractors": 0,
        }
    n = len(scores)
    promoters = sum(1 for s in scores if s >= 9)
    passives = sum(1 for s in scores if 7 <= s <= 8)
    detractors = sum(1 for s in scores if s <= 6)
    promoters_pct = 100.0 * promoters / n
    passives_pct = 100.0 * passives / n
    detractors_pct = 100.0 * detractors / n
    return {
        "nps": int(round(promoters_pct - detractors_pct)),
        "nps_avg": round(sum(scores) / n, 2),
        "promoters_pct": round(promoters_pct, 1),
        "passives_pct": round(passives_pct, 1),
        "detractors_pct": round(detractors_pct, 1),
        "promoters": promoters,
        "passives": passives,
        "detractors": detractors,
    }


def stats_summary() -> dict[str, Any]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT nps, strengths, comment, role, target, created_at FROM responses"
        ).fetchall()
        invitations = list_invitations()
    empty_nps = compute_nps([])
    if not rows:
        return {
            "count": 0,
            "invitation_count": len(invitations),
            **empty_nps,
            "strength_counts": {},
            "role_distribution": [],
            "target_distribution": [],
            "responses": [],
            "invitations": invitations,
        }
    nps_vals = [int(r["nps"]) for r in rows]
    nps_meta = compute_nps(nps_vals)
    strength_counts: dict[str, int] = {}
    role_counts: dict[str, int] = {}
    target_counts: dict[str, int] = {}
    responses = []
    for r in rows:
        items = json.loads(r["strengths"] or "[]")
        for s in items:
            strength_counts[s] = strength_counts.get(s, 0) + 1
        role = r["role"] or "—"
        role_counts[role] = role_counts.get(role, 0) + 1
        target = r["target"] or "—"
        target_counts[target] = target_counts.get(target, 0) + 1
        responses.append(
            {
                "created_at": r["created_at"],
                "role": r["role"],
                "nps": r["nps"],
                "strengths": items,
                "comment": r["comment"],
                "target": r["target"],
            }
        )
    total = len(nps_vals)
    return {
        "count": total,
        "invitation_count": len(invitations),
        **nps_meta,
        "strength_counts": strength_counts,
        "role_distribution": _pct_distribution(role_counts, total),
        "target_distribution": _pct_distribution(target_counts, total),
        "responses": list(reversed(responses)),
        "invitations": invitations,
    }


def public_stats() -> dict[str, Any] | None:
    if not public_stats_enabled():
        return None
    full = stats_summary()
    return {
        "count": full["count"],
        "nps": full["nps"],
        "nps_avg": full["nps"],  # legacy field now carries true NPS
        "strength_counts": full["strength_counts"],
    }


def fetch_due_reminders(now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM invitations WHERE is_active = 1 AND is_used = 0 "
            f"AND {_email_present_sql()}"
        ).fetchall()
    due = []
    for row in rows:
        created = datetime.fromisoformat(row["created_at"])
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        age_days = (now - created).total_seconds() / 86400
        reminder_count = int(row["reminder_count"])
        if reminder_count == 0 and age_days >= 3:
            due.append({**dict(row), "_action": "reminder1"})
        elif reminder_count == 1 and age_days >= 7:
            due.append({**dict(row), "_action": "reminder2"})
    return due


def mark_reminder_sent(invitation_id: int, reminder_number: int) -> None:
    now = utcnow()
    with connect() as conn:
        if reminder_number == 2:
            # deactivate 3 days after second reminder
            deactivates = (
                datetime.now(timezone.utc).replace(microsecond=0)
            )
            from datetime import timedelta

            deactivates_at = (deactivates + timedelta(days=3)).isoformat()
            conn.execute(
                "UPDATE invitations SET reminder_count = ?, last_reminder_at = ?, deactivates_at = ? "
                "WHERE id = ?",
                (reminder_number, now, deactivates_at, invitation_id),
            )
        else:
            conn.execute(
                "UPDATE invitations SET reminder_count = ?, last_reminder_at = ? WHERE id = ?",
                (reminder_number, now, invitation_id),
            )


def deactivate_expired(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    now_s = now.replace(microsecond=0).isoformat()
    with connect() as conn:
        cur = conn.execute(
            "UPDATE invitations SET is_active = 0 "
            "WHERE is_active = 1 AND is_used = 0 AND deactivates_at IS NOT NULL AND deactivates_at <= ?",
            (now_s,),
        )
        return cur.rowcount


def delete_unused_duplicate_invitations() -> int:
    """Delete unused invites when the same email already has a used invite.

    Safe for stats: responses untouched; only unused duplicate rows removed.
    Run before email purge so matching is still possible.
    """
    with connect() as conn:
        before_responses = conn.execute("SELECT COUNT(*) AS c FROM responses").fetchone()["c"]
        rows = conn.execute(
            "SELECT id AS iid, lower(trim(email)) AS em, is_used FROM invitations "
            "WHERE email IS NOT NULL AND trim(email) != ''"
        ).fetchall()
        by_email: dict[str, list[sqlite3.Row]] = {}
        for r in rows:
            by_email.setdefault(r["em"], []).append(r)
        to_delete: list[int] = []
        for invs in by_email.values():
            used = [i for i in invs if i["is_used"]]
            unused = [i for i in invs if not i["is_used"]]
            if used and unused:
                to_delete.extend(int(i["iid"]) for i in unused)
        deleted = 0
        if to_delete:
            q = ",".join("?" * len(to_delete))
            deleted = conn.execute(
                f"DELETE FROM invitations WHERE id IN ({q}) AND is_used = 0",
                to_delete,
            ).rowcount
        after_responses = conn.execute("SELECT COUNT(*) AS c FROM responses").fetchone()["c"]
        if before_responses != after_responses:
            raise RuntimeError("Response count changed during duplicate invite cleanup")
    logger.info("Unused duplicate invites deleted: %s", deleted)
    return deleted


def purge_invitation_emails() -> dict[str, int]:
    """Clear emails from used or deactivated invitations. Never touches responses.

    Option A (weekly): invitation rows stay for stats; email replaced with empty string
    (keeps NOT NULL schema without table rebuild risk).
    """
    # Match duplicates while emails still present
    duplicates_removed = delete_unused_duplicate_invitations()
    with connect() as conn:
        before_responses = conn.execute("SELECT COUNT(*) AS c FROM responses").fetchone()["c"]
        before_invites = conn.execute("SELECT COUNT(*) AS c FROM invitations").fetchone()["c"]
        used = conn.execute(
            f"UPDATE invitations SET email = '' "
            f"WHERE is_used = 1 AND {_email_present_sql()}"
        ).rowcount
        expired = conn.execute(
            f"UPDATE invitations SET email = '' "
            f"WHERE is_active = 0 AND is_used = 0 AND {_email_present_sql()}"
        ).rowcount
        after_responses = conn.execute("SELECT COUNT(*) AS c FROM responses").fetchone()["c"]
        after_invites = conn.execute("SELECT COUNT(*) AS c FROM invitations").fetchone()["c"]
        if before_responses != after_responses:
            raise RuntimeError(
                "Integrity check failed during email purge "
                f"(responses {before_responses}->{after_responses})"
            )
    result = {
        "duplicates_removed": duplicates_removed,
        "purged_used": used,
        "purged_expired": expired,
        "responses_unchanged": after_responses,
        "invitations_after": after_invites,
        "invitations_before_purge_step": before_invites,
    }
    logger.info("Email purge: %s", result)
    return result


def has_invitation_email(email: str | None) -> bool:
    return bool(email and str(email).strip())
