"""FastAPI dependencies for auth and plan limits.

The spec sketches these with `oauth2_scheme` (Bearer header), but we agreed on
httpOnly cookies — so `get_current_user` reads from the cookie set during
/auth/login. We expose a thin `oauth2_scheme` shim only to keep the import
contract similar; in practice nothing else uses it.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import Cookie, Depends, HTTPException, status

import database
from auth import ACCESS_COOKIE, TokenError, decode_token


# Convenience alias so routers read `db: DB` instead of the longer form.
DB = Annotated[Any, Depends(database.get_db_dep)]


async def get_current_user(
    access_token: Annotated[str | None, Cookie(alias=ACCESS_COOKIE)] = None,
    db: Any = Depends(database.get_db_dep),
) -> dict:
    """Resolve the calling user from the access cookie.

    401 on any failure (missing cookie, bad signature, expired, type mismatch,
    deleted user, or token_version stale due to a logout-everywhere bump).
    """
    creds_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if not access_token:
        raise creds_exc

    try:
        claims = decode_token(access_token, expected_type="access")
    except TokenError:
        raise creds_exc

    user = await db.fetchrow(
        "SELECT * FROM users WHERE id=$1", claims["sub"]
    )
    if user is None:
        raise creds_exc

    user = dict(user)
    if user["token_version"] != claims["tv"]:
        # User logged out / changed password since this token was minted.
        raise creds_exc

    return user


async def check_document_limit(
    user: Annotated[dict, Depends(get_current_user)],
    db: Any = Depends(database.get_db_dep),
) -> dict:
    """Free plan: cap at 3 documents. Pro: unlimited."""
    if user["plan"] == "free":
        count = await db.fetchval(
            "SELECT COUNT(*) FROM documents WHERE user_id=$1", user["id"]
        )
        if count >= 3:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "FREE_LIMIT_REACHED",
                    "message": (
                        "Free plan is limited to 3 documents. Upgrade to Pro."
                    ),
                },
            )
    return user
