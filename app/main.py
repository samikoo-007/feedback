"""FastAPI application — feedback service API (phase 2)."""
from __future__ import annotations

import logging
import re
import secrets
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from auth import (
    access_limiter,
    admin_limiter,
    sign_payload,
    unsign_payload,
)
from config import LOGS_DIR, ROLES, STRENGTHS, TARGETS, get_settings
from db import (
    create_invitation,
    get_all_settings_public,
    get_invitation_by_token,
    init_db,
    list_invitations,
    public_stats,
    stats_summary,
    submit_response,
    update_settings,
    verify_admin_password,
)
from mail import render_template, send_email

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
LOGS_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    handlers=[
        logging.FileHandler(LOGS_DIR / "app.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("feedback.app")

ACCESS_COOKIE = "feedback_access"
ADMIN_COOKIE = "feedback_admin"
ACCESS_TTL = 60 * 60 * 12
ADMIN_TTL = 60 * 60 * 8

app = FastAPI(title="Feedback", docs_url=None, redoc_url=None, openapi_url=None)


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    logger.info("DB ready (per-invitation PIN model)")


@app.middleware("http")
async def robots_and_security(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    path = request.url.path
    if path.startswith("/static/") or path in ("/", "/admin", "/embed/wordcloud"):
        # Avoid Cloudflare/browser serving stale JS after deploys
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("CF-Connecting-IP") or request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def require_admin(request: Request) -> dict[str, Any]:
    token = request.cookies.get(ADMIN_COOKIE)
    payload = unsign_payload(token) if token else None
    if not payload or payload.get("role") != "admin":
        raise HTTPException(status_code=401, detail="Unauthorized")
    return payload


def require_access(request: Request) -> dict[str, Any]:
    token = request.cookies.get(ACCESS_COOKIE)
    payload = unsign_payload(token) if token else None
    if not payload or payload.get("role") != "access":
        raise HTTPException(status_code=401, detail="Access required")
    return payload


class PinBody(BaseModel):
    """Legacy body shape; PIN must be paired with invitation token."""

    pin: str = Field(min_length=4, max_length=4)
    token: str = Field(min_length=8)

    @field_validator("pin")
    @classmethod
    def digits(cls, v: str) -> str:
        if not v.isdigit():
            raise ValueError("PIN must be digits")
        return v


class SubmitBody(BaseModel):
    role: str
    nps: int = Field(ge=0, le=10)
    strengths: list[str] = Field(default_factory=list)
    comment: str | None = ""

    @field_validator("role")
    @classmethod
    def role_ok(cls, v: str) -> str:
        if v not in ROLES:
            raise ValueError("Invalid role")
        return v

    @field_validator("strengths")
    @classmethod
    def strengths_ok(cls, v: list[str]) -> list[str]:
        if len(v) > 3:
            raise ValueError("Max 3 strengths")
        for item in v:
            if item not in STRENGTHS:
                raise ValueError("Invalid strength")
        return v


class AdminLogin(BaseModel):
    password: str


EMAIL_RE = re.compile(
    r"[a-zA-Z0-9](?:[a-zA-Z0-9._%+\-]*[a-zA-Z0-9])?@[a-zA-Z0-9](?:[a-zA-Z0-9.\-]*[a-zA-Z0-9])?\.[a-zA-Z]{2,}"
)


def extract_emails_from_paste(raw: str) -> list[str]:
    """Extract emails from Gmail/Outlook paste (Name <email>, quotes, ; , Cc/kopio)."""
    if not raw or not raw.strip():
        return []
    # Prefer addresses inside <...> when present (display-name formats)
    bracketed = re.findall(r"<([^<>@\s]+@[^<>@\s]+)>", raw)
    found = bracketed if bracketed else EMAIL_RE.findall(raw)
    # If both styles mixed, merge: brackets first, then any bare emails not already included
    if bracketed:
        bare = EMAIL_RE.findall(raw)
        extras = [e for e in bare if e.lower() not in {b.lower() for b in bracketed}]
        found = bracketed + extras

    emails: list[str] = []
    seen: set[str] = set()
    for item in found:
        e = item.strip().strip("<>").strip().lower()
        # strip wrapping quotes leftovers
        e = e.strip("\"'")
        if not EMAIL_RE.fullmatch(e):
            continue
        if e not in seen:
            seen.add(e)
            emails.append(e)
    return emails


class InviteBody(BaseModel):
    """One or many emails (Gmail/Outlook paste OK) + required target."""

    emails: str | None = None
    email: str | None = None  # backward compatible single
    target: str
    lang: str = "fi"

    @field_validator("target")
    @classmethod
    def target_ok(cls, v: str) -> str:
        if v not in TARGETS:
            raise ValueError("Invalid target")
        return v

    def parsed_emails(self) -> list[str]:
        raw = self.emails if self.emails is not None else (self.email or "")
        emails = extract_emails_from_paste(raw)
        if not emails:
            raise ValueError("At least one email required")
        return emails


class SettingsBody(BaseModel):
    public_stats_enabled: bool | None = None
    templates: dict[str, str] | None = None


@app.get("/api/meta")
def meta():
    return {
        "roles": ROLES,
        "strengths": STRENGTHS,
        "targets": TARGETS,
        "public_base_url": get_settings()["public_base_url"],
        "turnstile_site_key": get_settings()["turnstile_site_key"] or None,
    }


def _invitation_valid(inv: dict[str, Any] | None) -> bool:
    if inv is None or not inv["is_active"] or inv["is_used"]:
        return False
    if inv.get("deactivates_at"):
        from datetime import datetime, timezone

        try:
            exp = datetime.fromisoformat(inv["deactivates_at"])
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp <= datetime.now(timezone.utc):
                return False
        except Exception:
            return False
    return True


def cookie_secure(request: Request | None = None) -> bool:
    """Secure cookies on HTTPS (Cloudflare); allow HTTP on localhost for testing."""
    if request is None:
        return False
    if request.url.scheme == "https":
        return True
    return request.headers.get("x-forwarded-proto", "").lower() == "https"


def _grant_access(response: Response, token: str, request: Request) -> None:
    cookie = sign_payload({"role": "access", "mode": "token", "token": token}, ACCESS_TTL)
    response.set_cookie(
        ACCESS_COOKIE,
        cookie,
        httponly=True,
        secure=cookie_secure(request),
        samesite="lax",
        max_age=ACCESS_TTL,
        path="/",
    )


@app.get("/api/verify-access")
def verify_access(
    request: Request,
    response: Response,
    token: str = "",
    pin: str = "",
):
    """Require invitation token + PIN. Used invites return 410 already_used (no rate penalty)."""
    ip = client_ip(request)
    ok, msg = access_limiter.check(ip)
    if not ok:
        raise HTTPException(status_code=429, detail=msg)

    token = (token or "").strip()
    # Allow paste noise: keep first 4 digits only
    pin_digits = "".join(ch for ch in (pin or "") if ch.isdigit())[:4]

    if not token:
        access_limiter.fail(ip)
        raise HTTPException(status_code=400, detail="token required")

    inv = get_invitation_by_token(token)
    if inv is None:
        _, detail = access_limiter.fail(ip)
        raise HTTPException(status_code=403, detail=detail)

    if inv["is_used"]:
        return JSONResponse(
            status_code=410,
            content={"ok": False, "code": "already_used", "detail": "already_used"},
        )

    if not inv["is_active"]:
        return JSONResponse(
            status_code=410,
            content={"ok": False, "code": "expired", "detail": "expired"},
        )

    if inv.get("deactivates_at"):
        from datetime import datetime, timezone

        try:
            exp = datetime.fromisoformat(inv["deactivates_at"])
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp <= datetime.now(timezone.utc):
                return JSONResponse(
                    status_code=410,
                    content={"ok": False, "code": "expired", "detail": "expired"},
                )
        except Exception:
            pass

    if len(pin_digits) != 4:
        raise HTTPException(status_code=400, detail="pin_required")

    if not inv.get("pin") or inv["pin"] != pin_digits:
        _, detail = access_limiter.fail(ip)
        raise HTTPException(status_code=403, detail=detail)

    access_limiter.success(ip)
    _grant_access(response, token, request)
    return {"ok": True, "mode": "invite", "target": inv.get("target") or None}


@app.post("/api/verify-pin")
def verify_pin_endpoint(body: PinBody, request: Request, response: Response):
    """Same checks as verify-access."""
    return verify_access(request, response, token=body.token, pin=body.pin)


@app.post("/api/submit")
def submit(body: SubmitBody, access: dict = Depends(require_access)):
    token = access.get("token")
    if not token:
        raise HTTPException(status_code=401, detail="Invitation required")
    try:
        response_id = submit_response(
            role=body.role,
            nps=body.nps,
            strengths=body.strengths,
            comment=body.comment,
            invitation_token=token,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "id": response_id}


@app.post("/api/admin/login")
def admin_login(body: AdminLogin, request: Request, response: Response):
    """Admin login with same rate limit as PIN: 3 fails → 30s, next 3 → 24h (per IP)."""
    ip = client_ip(request)
    ok, msg = admin_limiter.check(ip)
    if not ok:
        raise HTTPException(status_code=429, detail=msg)
    if not verify_admin_password(body.password):
        _, detail = admin_limiter.fail(ip)
        raise HTTPException(status_code=401, detail=detail)
    admin_limiter.success(ip)
    cookie = sign_payload({"role": "admin"}, ADMIN_TTL)
    response.set_cookie(
        ADMIN_COOKIE,
        cookie,
        httponly=True,
        secure=cookie_secure(request),
        samesite="lax",
        max_age=ADMIN_TTL,
        path="/",
    )
    return {"ok": True}


@app.post("/api/admin/logout")
def admin_logout(response: Response, _admin: dict = Depends(require_admin)):
    response.delete_cookie(ADMIN_COOKIE, path="/")
    return {"ok": True}


@app.get("/api/admin/stats")
def admin_stats(_admin: dict = Depends(require_admin)):
    return stats_summary()


@app.post("/api/admin/send-invitation")
def send_invitation(body: InviteBody, _admin: dict = Depends(require_admin)):
    settings = get_settings()
    try:
        emails = body.parsed_emails()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    lang = body.lang if body.lang in ("fi", "se", "en") else "fi"
    from db import connect, get_setting

    with connect() as conn:
        subject = get_setting(conn, f"invite_subject_{lang}") or get_setting(conn, "invite_subject_fi") or ""
        tmpl = get_setting(conn, f"invite_body_{lang}") or get_setting(conn, "invite_body_fi") or ""

    sent = 0
    failed: list[str] = []
    created_ids: list[int] = []

    for email in emails:
        token = secrets.token_urlsafe(24)
        try:
            inv = create_invitation(email, token, target=body.target)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        link = f"{settings['public_base_url']}/?token={token}&pin={inv['pin']}"
        try:
            send_email(
                to_addr=email,
                subject=render_template(subject, link=link, pin=inv["pin"]),
                body=render_template(tmpl, link=link, pin=inv["pin"]),
            )
            sent += 1
            created_ids.append(inv["id"])
        except Exception:
            logger.exception("SMTP send failed for one recipient")
            failed.append(email.split("@")[-1])  # domain only, no full address in response

    if sent == 0:
        raise HTTPException(status_code=502, detail="Email send failed for all recipients")

    return {
        "ok": True,
        "sent": sent,
        "failed_domains": failed,
        "ids": created_ids,
        "target": body.target,
    }


@app.get("/api/admin/settings")
def admin_get_settings(_admin: dict = Depends(require_admin)):
    return get_all_settings_public()


@app.put("/api/admin/settings")
def admin_put_settings(body: SettingsBody, _admin: dict = Depends(require_admin)):
    payload: dict[str, Any] = {}
    if body.public_stats_enabled is not None:
        payload["public_stats_enabled"] = body.public_stats_enabled
    if body.templates is not None:
        payload.update(body.templates)
    try:
        update_settings(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@app.get("/api/admin/invitations")
def admin_invitations(_admin: dict = Depends(require_admin)):
    return {"invitations": list_invitations()}


@app.get("/api/public-stats")
def api_public_stats():
    data = public_stats()
    if data is None:
        raise HTTPException(status_code=404, detail="Public stats disabled")
    return data


@app.get("/api/health")
def health():
    return {"ok": True, "service": "feedback"}


@app.get("/robots.txt")
def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /\n")


# Static stubs (full UI in phase 3)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
if not (STATIC_DIR / "index.html").exists():
    (STATIC_DIR / "index.html").write_text(
        "<!doctype html><meta name='robots' content='noindex,nofollow'>"
        "<title>Feedback</title><p>Feedback UI — phase 3</p>",
        encoding="utf-8",
    )
if not (STATIC_DIR / "admin.html").exists():
    (STATIC_DIR / "admin.html").write_text(
        "<!doctype html><meta name='robots' content='noindex,nofollow'>"
        "<title>Admin</title><p>Admin UI — phase 3</p>",
        encoding="utf-8",
    )


@app.get("/")
def index_page():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/admin")
def admin_page():
    return FileResponse(STATIC_DIR / "admin.html")


@app.get("/embed/wordcloud")
def wordcloud_stub():
    path = STATIC_DIR / "embed-wordcloud.html"
    if not path.exists():
        path.write_text(
            "<!doctype html><meta name='robots' content='noindex'><title>Wordcloud</title>"
            "<p>Wordcloud — phase 3</p>",
            encoding="utf-8",
        )
    return FileResponse(path)


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
