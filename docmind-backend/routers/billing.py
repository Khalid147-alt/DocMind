"""Billing router: LemonSqueezy checkout, webhook, customer portal.

Two operating modes, switched on whether `LEMONSQUEEZY_API_KEY` is set:

  REAL mode
  ---------
    POST /billing/checkout  -> LS Checkouts API -> { checkout_url }
    POST /billing/webhook   -> verifies HMAC-SHA256, updates user plan/status
    POST /billing/portal    -> LS Customers API -> { portal_url }

  MOCK mode (key blank, for local dev / portfolio demo)
  -----------------------------------------------------
    POST /billing/checkout      -> { checkout_url: "/billing/mock-upgrade" }
    POST /billing/mock-activate -> directly flips user.plan='pro' in DB
    POST /billing/webhook       -> 503 (LS can't reach a dev box anyway)
    POST /billing/portal        -> 503 (no real customer)
    GET  /billing/status        -> { mock_mode: true|false }  (always useful)

The webhook is the sharp edge: per LS docs we must verify the signature against
the EXACTLY-AS-RECEIVED raw body — even a single byte of re-serialization
breaks HMAC. We use `await request.body()` BEFORE any JSON parsing.

Per spec, four event types are handled:
  - subscription_created          -> plan=pro,   status=active   (+ store ids)
  - subscription_cancelled        -> status=cancelled (plan stays pro until expiry)
  - subscription_expired          -> plan=free,  status=inactive
  - subscription_payment_failed   -> status=past_due
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel

import database
from config import settings
from dependencies import get_current_user


router = APIRouter(prefix="/billing", tags=["billing"])
log = logging.getLogger("docmind.billing")


LS_API_BASE = "https://api.lemonsqueezy.com/v1"


# --- Mode detection ----------------------------------------------------------

def _is_mock_mode() -> bool:
    """Mock when no LS API key is configured.

    We treat short/placeholder values the same way the Gemini module does —
    avoids confusion when the value is `YOUR_LS_KEY` rather than empty.
    """
    key = (settings.LEMONSQUEEZY_API_KEY or "").strip()
    if not key:
        return True
    lowered = key.lower()
    return lowered.startswith(("your_", "replace", "<", "todo", "xxxx"))


# --- Schemas -----------------------------------------------------------------

class CheckoutResponse(BaseModel):
    checkout_url: str


class PortalResponse(BaseModel):
    portal_url: str


class StatusResponse(BaseModel):
    mock_mode: bool
    plan: str
    subscription_status: str


# --- /billing/status --------------------------------------------------------

@router.get("/status", response_model=StatusResponse)
async def billing_status(
    user: Annotated[dict, Depends(get_current_user)],
):
    """What plan is the caller on, and is the backend in mock mode?

    Frontend uses this to decide whether to show the 'Demo mode' banner and
    whether to render the 'Manage Subscription' (Pro) vs 'Upgrade' (Free) CTA.
    """
    return StatusResponse(
        mock_mode=_is_mock_mode(),
        plan=user["plan"],
        subscription_status=user["subscription_status"],
    )


# --- /billing/checkout ------------------------------------------------------

@router.post("/checkout", response_model=CheckoutResponse)
async def create_checkout(
    user: Annotated[dict, Depends(get_current_user)],
):
    if _is_mock_mode():
        # Frontend routes /billing/mock-upgrade to a 'Simulate Payment' page.
        return CheckoutResponse(checkout_url="/billing/mock-upgrade")

    if not (settings.LS_STORE_ID and settings.LS_PRO_VARIANT_ID):
        # Key is set but variant/store aren't — better to fail loud than to
        # silently hand the user a broken LS checkout URL.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Billing is misconfigured (missing LS_STORE_ID / LS_PRO_VARIANT_ID)",
        )

    payload = {
        "data": {
            "type": "checkouts",
            "attributes": {
                "checkout_data": {
                    "email": user["email"],
                    "custom": {"user_id": str(user["id"])},
                },
                "product_options": {
                    "redirect_url": f"{settings.FRONTEND_URL}/billing?success=true",
                },
            },
            "relationships": {
                "store": {
                    "data": {"type": "stores", "id": str(settings.LS_STORE_ID)},
                },
                "variant": {
                    "data": {
                        "type": "variants",
                        "id": str(settings.LS_PRO_VARIANT_ID),
                    },
                },
            },
        },
    }
    headers = {
        "Authorization": f"Bearer {settings.LEMONSQUEEZY_API_KEY}",
        "Accept": "application/vnd.api+json",
        "Content-Type": "application/vnd.api+json",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{LS_API_BASE}/checkouts", json=payload, headers=headers,
            )
    except httpx.HTTPError as exc:
        log.exception("LS checkout request failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="LemonSqueezy unreachable",
        )

    if resp.status_code >= 400:
        log.error("LS checkout %d: %s", resp.status_code, resp.text[:500])
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="LemonSqueezy rejected the checkout request",
        )

    body = resp.json()
    try:
        url = body["data"]["attributes"]["url"]
    except (KeyError, TypeError) as exc:
        log.error("LS checkout response missing data.attributes.url: %s", body)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="LemonSqueezy returned an unexpected response shape",
        ) from exc
    return CheckoutResponse(checkout_url=url)


# --- /billing/mock-activate -------------------------------------------------

@router.post("/mock-activate", status_code=status.HTTP_200_OK)
async def mock_activate(
    user: Annotated[dict, Depends(get_current_user)],
    db: Any = Depends(database.get_db_dep),
):
    """Demo-only: flip the caller to Pro without going through LS.

    Only usable while the backend is in mock mode — refuses with 404 if a
    real LS API key is configured, so this can't be used to bypass billing
    in prod.
    """
    if not _is_mock_mode():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not found",
        )
    await db.execute(
        """
        UPDATE users
        SET plan='pro', subscription_status='active'
        WHERE id=$1
        """,
        user["id"],
    )
    return {"ok": True, "plan": "pro", "subscription_status": "active"}


# --- /billing/webhook -------------------------------------------------------

def _verify_signature(payload: bytes, signature: str | None, secret: str) -> bool:
    """LS uses HMAC-SHA256 over the raw request body, hex-encoded."""
    if not signature or not secret:
        return False
    expected = hmac.new(
        secret.encode(), payload, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


async def _apply_webhook_event(
    event_name: str,
    user_id: str,
    customer_id: str | None,
    subscription_id: str | None,
    db: Any,
) -> None:
    """Translate an LS event into a row update.

    We update by `user_id` because we asked LS to round-trip it via the
    checkout `custom_data.user_id` field. If the event somehow arrives
    without the custom field (e.g. a recurring billing event we created
    before storing the ids), we fall back to matching by
    lemonsqueezy_subscription_id.
    """
    if event_name == "subscription_created":
        await db.execute(
            """
            UPDATE users
            SET plan='pro',
                subscription_status='active',
                lemonsqueezy_customer_id=$1,
                lemonsqueezy_subscription_id=$2
            WHERE id=$3
            """,
            customer_id, subscription_id, user_id,
        )
    elif event_name == "subscription_cancelled":
        # User cancelled — keep them on Pro until the period ends. LS will
        # send `subscription_expired` at that point.
        await db.execute(
            "UPDATE users SET subscription_status='cancelled' WHERE id=$1",
            user_id,
        )
    elif event_name == "subscription_expired":
        await db.execute(
            """
            UPDATE users
            SET plan='free', subscription_status='inactive'
            WHERE id=$1
            """,
            user_id,
        )
    elif event_name == "subscription_payment_failed":
        await db.execute(
            "UPDATE users SET subscription_status='past_due' WHERE id=$1",
            user_id,
        )
    else:
        log.info("ignoring unhandled LS event: %s", event_name)


@router.post("/webhook")
async def lemonsqueezy_webhook(
    request: Request,
    x_signature: Annotated[str | None, Header(alias="X-Signature")] = None,
    db: Any = Depends(database.get_db_dep),
):
    if _is_mock_mode():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Billing is in mock mode; webhooks disabled.",
        )

    # CRITICAL: read raw body BEFORE JSON parsing. The HMAC is over the bytes
    # exactly as LS sent them; any re-serialization would invalidate the
    # signature and we'd reject every event.
    raw_body = await request.body()

    if not _verify_signature(
        raw_body, x_signature, settings.LEMONSQUEEZY_WEBHOOK_SECRET
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid signature",
        )

    try:
        event = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid JSON",
        )

    # LS event envelope:
    #   { "meta": { "event_name": "...", "custom_data": { "user_id": "..." } },
    #     "data": { "id": "...", "attributes": { "customer_id": ..., ... } } }
    meta = event.get("meta") or {}
    data = event.get("data") or {}
    event_name = meta.get("event_name", "")
    custom = meta.get("custom_data") or {}
    user_id = custom.get("user_id")

    attrs = (data.get("attributes") or {}) if isinstance(data, dict) else {}
    subscription_id = str(data.get("id")) if data.get("id") is not None else None
    customer_id = (
        str(attrs.get("customer_id")) if attrs.get("customer_id") is not None
        else None
    )

    if not user_id:
        # No user_id round-tripped via custom_data; try fallback by subscription id.
        if subscription_id:
            row = await db.fetchrow(
                "SELECT id FROM users WHERE lemonsqueezy_subscription_id=$1",
                subscription_id,
            )
            if row is not None:
                user_id = row["id"]

    if not user_id:
        log.warning(
            "webhook %s lacked user_id and no matching subscription_id found",
            event_name,
        )
        # Per LS docs we still 200 so they don't keep retrying.
        return {"ok": True, "ignored": True}

    await _apply_webhook_event(
        event_name, user_id, customer_id, subscription_id, db,
    )
    return {"ok": True}


# --- /billing/portal --------------------------------------------------------

@router.post("/portal", response_model=PortalResponse)
async def customer_portal(
    user: Annotated[dict, Depends(get_current_user)],
):
    if _is_mock_mode():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Billing is in mock mode; customer portal is unavailable.",
        )
    if not user.get("lemonsqueezy_customer_id"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active subscription on this account.",
        )

    headers = {
        "Authorization": f"Bearer {settings.LEMONSQUEEZY_API_KEY}",
        "Accept": "application/vnd.api+json",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{LS_API_BASE}/customers/{user['lemonsqueezy_customer_id']}",
                headers=headers,
            )
    except httpx.HTTPError as exc:
        log.exception("LS customer fetch failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="LemonSqueezy unreachable",
        )

    if resp.status_code >= 400:
        log.error("LS customer %d: %s", resp.status_code, resp.text[:500])
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="LemonSqueezy rejected the customer lookup",
        )

    body = resp.json()
    try:
        url = body["data"]["attributes"]["urls"]["customer_portal"]
    except (KeyError, TypeError) as exc:
        log.error("LS customer response missing portal url: %s", body)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="LemonSqueezy returned an unexpected response shape",
        ) from exc
    return PortalResponse(portal_url=url)
