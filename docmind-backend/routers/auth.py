"""Auth router: /auth/register, /auth/login, /auth/refresh, /auth/logout, /auth/me.

Token rotation rules (agreed in design):
  - /auth/register and /auth/login mint a fresh (access, refresh) pair using
    the user's CURRENT token_version. Both go out as httpOnly cookies.
  - /auth/refresh accepts the refresh cookie, bumps token_version (so the old
    refresh cookie can never be reused), then mints a new pair under the new
    version. This is the rotation guarantee.
  - /auth/logout clears cookies AND bumps token_version, invalidating any
    other live sessions for the same user.

We deliberately use vague error messages on /auth/login ("invalid credentials")
to avoid user-enumeration through the login endpoint. /auth/register returns a
distinct 409 on email collision because the email field would leak the
information anyway via the form UX, and a clean error improves DX.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi import Cookie
from pydantic import BaseModel, EmailStr, Field

import database
from auth import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    TokenError,
    cookie_params,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from dependencies import get_current_user


router = APIRouter(prefix="/auth", tags=["auth"])


# --- Schemas -----------------------------------------------------------------

class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=120)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: str
    email: EmailStr
    full_name: str | None
    plan: str
    subscription_status: str


def _user_out(user: dict) -> UserOut:
    return UserOut(
        id=user["id"],
        email=user["email"],
        full_name=user["full_name"],
        plan=user["plan"],
        subscription_status=user["subscription_status"],
    )


# --- Cookie helper -----------------------------------------------------------

def _set_auth_cookies(response: Response, user_id: str, token_version: int) -> None:
    response.set_cookie(
        ACCESS_COOKIE,
        create_access_token(user_id, token_version),
        **cookie_params(refresh=False),
    )
    response.set_cookie(
        REFRESH_COOKIE,
        create_refresh_token(user_id, token_version),
        **cookie_params(refresh=True),
    )


def _clear_auth_cookies(response: Response) -> None:
    # The path must match what we set on the cookie or browsers won't clear it.
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path="/auth")


# --- Endpoints ---------------------------------------------------------------

@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterIn,
    response: Response,
    db: Any = Depends(database.get_db_dep),
):
    existing = await db.fetchrow("SELECT id FROM users WHERE email=$1", body.email)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="email already registered",
        )

    user_id = database.new_id()
    await db.execute(
        """
        INSERT INTO users (id, email, hashed_password, full_name)
        VALUES ($1, $2, $3, $4)
        """,
        user_id,
        body.email,
        hash_password(body.password),
        body.full_name,
    )
    user = dict(await db.fetchrow("SELECT * FROM users WHERE id=$1", user_id))

    # Auto-login (per design decision).
    _set_auth_cookies(response, user["id"], user["token_version"])
    return _user_out(user)


@router.post("/login", response_model=UserOut)
async def login(
    body: LoginIn,
    response: Response,
    db: Any = Depends(database.get_db_dep),
):
    row = await db.fetchrow("SELECT * FROM users WHERE email=$1", body.email)
    if row is None or not verify_password(body.password, row["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid credentials",
        )
    user = dict(row)
    _set_auth_cookies(response, user["id"], user["token_version"])
    return _user_out(user)


@router.post("/refresh", response_model=UserOut)
async def refresh(
    response: Response,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
    db: Any = Depends(database.get_db_dep),
):
    """Rotate tokens: validate the refresh cookie, bump token_version, mint new pair."""
    creds_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="invalid refresh token",
    )
    if not refresh_token:
        raise creds_exc

    try:
        claims = decode_token(refresh_token, expected_type="refresh")
    except TokenError:
        raise creds_exc

    user = await db.fetchrow("SELECT * FROM users WHERE id=$1", claims["sub"])
    if user is None:
        raise creds_exc
    user = dict(user)
    if user["token_version"] != claims["tv"]:
        # Refresh token was already rotated (or revoked).
        raise creds_exc

    # Rotation: bump the version so the just-used refresh token is now stale,
    # then mint the new pair under the new version.
    new_version = user["token_version"] + 1
    await db.execute(
        "UPDATE users SET token_version=$1 WHERE id=$2",
        new_version,
        user["id"],
    )
    _set_auth_cookies(response, user["id"], new_version)
    user["token_version"] = new_version
    return _user_out(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    user: Annotated[dict, Depends(get_current_user)],
    db: Any = Depends(database.get_db_dep),
):
    """Clear cookies and invalidate every live session for this user."""
    await db.execute(
        "UPDATE users SET token_version = token_version + 1 WHERE id=$1",
        user["id"],
    )
    _clear_auth_cookies(response)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
async def me(user: Annotated[dict, Depends(get_current_user)]):
    return _user_out(user)
