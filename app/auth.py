"""Auth helpers: PBKDF2 hashing, signed cookies, rate limiting."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from config import get_settings

PBKDF2_ITERATIONS = 200_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2${PBKDF2_ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters_s, salt_b64, hash_b64 = stored.split("$", 3)
        if algo != "pbkdf2":
            return False
        iters = int(iters_s)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


def hash_pin(pin: str) -> str:
    return hash_password(pin)


def verify_pin(pin: str, stored_hash: str) -> bool:
    return verify_password(pin, stored_hash)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def sign_payload(payload: dict[str, Any], max_age_seconds: int) -> str:
    body = dict(payload)
    body["exp"] = int(time.time()) + max_age_seconds
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    secret = get_settings()["session_secret"].encode("utf-8")
    sig = hmac.new(secret, raw, hashlib.sha256).digest()
    return f"{_b64url(raw)}.{_b64url(sig)}"


def unsign_payload(token: str) -> dict[str, Any] | None:
    try:
        raw_b64, sig_b64 = token.split(".", 1)
        raw = _b64url_decode(raw_b64)
        sig = _b64url_decode(sig_b64)
        secret = get_settings()["session_secret"].encode("utf-8")
        expected = hmac.new(secret, raw, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(raw.decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


@dataclass
class RateLimitState:
    fails: int = 0
    stage: int = 0  # 0 = first trio, 1 = after 30s lock
    lock_until: float = 0.0


@dataclass
class RateLimiter:
    """3 fails → 30s lock; next 3 fails → 24h lock (per key)."""

    states: dict[str, RateLimitState] = field(default_factory=dict)

    def check(self, key: str) -> tuple[bool, str | None]:
        state = self.states.setdefault(key, RateLimitState())
        now = time.time()
        if state.lock_until > now:
            remaining = int(state.lock_until - now)
            return False, f"Locked. Try again in {remaining} seconds"
        return True, None

    def success(self, key: str) -> None:
        self.states[key] = RateLimitState()

    def fail(self, key: str) -> tuple[bool, str]:
        state = self.states.setdefault(key, RateLimitState())
        now = time.time()
        if state.lock_until > now:
            remaining = int(state.lock_until - now)
            return False, f"Locked. Try again in {remaining} seconds"
        state.fails += 1
        if state.fails >= 3:
            if state.stage == 0:
                state.lock_until = now + 30
                state.stage = 1
                state.fails = 0
                return False, "Too many attempts. Locked for 30 seconds"
            state.lock_until = now + 86400
            state.stage = 0
            state.fails = 0
            return False, "Too many attempts. Locked for 24 hours"
        left = 3 - state.fails
        return False, f"Invalid credentials. {left} attempts remaining before lock"


access_limiter = RateLimiter()
pin_limiter = RateLimiter()
admin_limiter = RateLimiter()
