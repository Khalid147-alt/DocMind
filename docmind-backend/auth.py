"""JWT + password primitives.

Two token kinds, both HS256-signed with `settings.SECRET_KEY`:

  * access   — short-lived (default 30 min). Carries `sub` (user id) and `tv`
               (the user's current `token_version`). Used by every protected
               endpoint via `get_current_user`.
  * refresh  — long-lived (default 7 days). Same shape but with `type=refresh`.
               Sent only to /auth/refresh, which rotates both tokens.

Rotation strategy: we don't store refresh tokens server-side. Instead each user
row has a monotonic `token_version`. Tokens embed the version they were issued
under; the verifier rejects tokens whose `tv` is stale. To revoke every active
session for a user (logout-everywhere, password change), we bump the column.

This is simple and survives DB restarts without extra tables, at the cost of
making "logout one device" the same as "logout everywhere". That's acceptable
for this app.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from jose import JWTError, jwt
from passlib.context import CryptContext

from config import settings


# bcrypt — `deprecated="auto"` lets passlib transparently re-hash on login if
# we ever change the scheme.
_pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")

ALGORITHM = "HS256"

TokenType = Literal["access", "refresh"]


# --- Passwords ---------------------------------------------------------------

def hash_password(plain: str) -> str:
    return _pwd.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return _pwd.verify(plain, hashed)
    except ValueError:
        # Malformed hash in the DB — treat as a failed auth, not a 500.
        return False


# --- JWT ---------------------------------------------------------------------

def _create_token(
    *,
    user_id: str,
    token_version: int,
    token_type: TokenType,
    expires_delta: timedelta,
) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "tv": token_version,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def create_access_token(user_id: str, token_version: int) -> str:
    return _create_token(
        user_id=user_id,
        token_version=token_version,
        token_type="access",
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )


def create_refresh_token(user_id: str, token_version: int) -> str:
    return _create_token(
        user_id=user_id,
        token_version=token_version,
        token_type="refresh",
        expires_delta=timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )


class TokenError(Exception):
    """Raised for any decode/validation failure. Routers map this to 401."""


def decode_token(token: str, *, expected_type: TokenType) -> dict[str, Any]:
    """Decode and validate a token; return its claims dict.

    Verifies signature, expiry, and `type` field. Does NOT verify token_version
    against the DB — that check lives in `dependencies.get_current_user` so
    that this module stays DB-free.
    """
    try:
        claims = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError as exc:
        raise TokenError(f"invalid token: {exc!s}") from exc

    if claims.get("type") != expected_type:
        raise TokenError(f"expected {expected_type} token")
    if "sub" not in claims or "tv" not in claims:
        raise TokenError("token missing required claims")
    return claims


# --- Cookie helpers ----------------------------------------------------------
#
# The frontend talks to the API cross-origin (Vercel ↔ HF Spaces), so cookies
# must be SameSite=None + Secure. We allow an env-driven override for local
# dev where Secure=False is needed because we serve plain http://.

ACCESS_COOKIE = "docmind_access"
REFRESH_COOKIE = "docmind_refresh"


def cookie_params(*, refresh: bool = False) -> dict[str, Any]:
    """Defaults for FastAPI's `response.set_cookie(...)`.

    The refresh cookie is scoped to /auth so it isn't sent on every API call.
    """
    secure = not settings.FRONTEND_URL.startswith("http://")
    return {
        "httponly": True,
        "secure": secure,
        "samesite": "none" if secure else "lax",
        "path": "/auth" if refresh else "/",
        "max_age": (
            settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600
            if refresh
            else settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        ),
    }
