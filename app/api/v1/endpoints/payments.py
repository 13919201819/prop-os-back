import asyncio
import hashlib
import hmac
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import urllib.parse

import razorpay
from razorpay.errors import BadRequestError, GatewayError, ServerError, SignatureVerificationError
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from app.core.config import settings
from app.core.deps import get_current_user
from app.core.supabase_rest import (
    ensure_valid_tenant_id,
    fetch_supabase_table,
    fetch_tenant_by_id_async,
    insert_supabase_row,
    update_supabase_row,
)
from app.models.models import User

logger = logging.getLogger("propos.payments")
router = APIRouter()

COUNTRY_PAYMENT_MATRIX: Dict[str, Dict[str, Any]] = {
    "IN": {
        "country_code": "IN",
        "country_name": "India",
        "region": "india",
        "currency": "INR",
        "symbol": "₹",
        "tax_label": "GST (18%)",
        "tax_rate": 0.18,
        "methods": ["razorpay", "upi", "card", "netbanking"],
        "default_method": "razorpay",
        "monthly_prices": {"starter": 3499, "growth": 5999, "enterprise": 8449},
    },
    "US": {
        "country_code": "US",
        "country_name": "United States",
        "region": "international",
        "currency": "USD",
        "symbol": "$",
        "tax_label": "US Sales Tax (5%)",
        "tax_rate": 0.05,
        "methods": ["razorpay", "card", "paypal", "applepay"],
        "default_method": "razorpay",
        "monthly_prices": {"starter": 79, "growth": 149, "enterprise": 249},
    },
    "AE": {
        "country_code": "AE",
        "country_name": "United Arab Emirates",
        "region": "international",
        "currency": "AED",
        "symbol": "AED ",
        "tax_label": "UAE VAT (5%)",
        "tax_rate": 0.05,
        "methods": ["razorpay", "card", "applepay"],
        "default_method": "razorpay",
        "monthly_prices": {"starter": 289, "growth": 549, "enterprise": 915},
    },
    "GB": {
        "country_code": "GB",
        "country_name": "United Kingdom",
        "region": "international",
        "currency": "GBP",
        "symbol": "£",
        "tax_label": "UK VAT (20%)",
        "tax_rate": 0.20,
        "methods": ["razorpay", "card", "paypal", "applepay"],
        "default_method": "razorpay",
        "monthly_prices": {"starter": 62, "growth": 119, "enterprise": 195},
    },
    "SG": {
        "country_code": "SG",
        "country_name": "Singapore",
        "region": "international",
        "currency": "SGD",
        "symbol": "S$",
        "tax_label": "Singapore GST (9%)",
        "tax_rate": 0.09,
        "methods": ["razorpay", "card", "applepay"],
        "default_method": "razorpay",
        "monthly_prices": {"starter": 105, "growth": 199, "enterprise": 335},
    },
    "EU": {
        "country_code": "EU",
        "country_name": "Europe (EUR)",
        "region": "international",
        "currency": "EUR",
        "symbol": "€",
        "tax_label": "VAT (15%)",
        "tax_rate": 0.15,
        "methods": ["razorpay", "card", "paypal"],
        "default_method": "razorpay",
        "monthly_prices": {"starter": 73, "growth": 139, "enterprise": 229},
    },
    "CN": {
        "country_code": "CN",
        "country_name": "China",
        "region": "international",
        "currency": "CNY",
        "symbol": "¥",
        "tax_label": "VAT (6%)",
        "tax_rate": 0.06,
        "methods": ["razorpay", "card", "applepay"],
        "default_method": "razorpay",
        "monthly_prices": {"starter": 575, "growth": 1080, "enterprise": 1800},
    },
    "JP": {
        "country_code": "JP",
        "country_name": "Japan",
        "region": "international",
        "currency": "JPY",
        "symbol": "¥",
        "tax_label": "Consumption Tax (10%)",
        "tax_rate": 0.10,
        "methods": ["razorpay", "card", "applepay"],
        "default_method": "razorpay",
        "monthly_prices": {"starter": 11990, "growth": 22600, "enterprise": 37800},
    },
    "RU": {
        "country_code": "RU",
        "country_name": "Russia",
        "region": "international",
        "currency": "RUB",
        "symbol": "₽",
        "tax_label": "VAT (20%)",
        "tax_rate": 0.20,
        "methods": ["razorpay", "card"],
        "default_method": "razorpay",
        "monthly_prices": {"starter": 7490, "growth": 14150, "enterprise": 23650},
    },
}

# Authoritative server-side subscription catalog (clients cannot override prices)
PLAN_PRICING_MATRIX: Dict[str, Dict[str, Any]] = {
    "starter": {
        "plan_id": "starter",
        "plan_name": "Starter Plan",
        "plan_cap": "Starter",
        "inr_monthly": 3499,
        "usd_monthly": 79,
    },
    "growth": {
        "plan_id": "growth",
        "plan_name": "Growth Plan",
        "plan_cap": "Growth",
        "inr_monthly": 5999,
        "usd_monthly": 149,
    },
    "enterprise": {
        "plan_id": "enterprise",
        "plan_name": "Enterprise Builder",
        "plan_cap": "Enterprise",
        "inr_monthly": 8449,
        "usd_monthly": 249,
    },
}


class PaymentInitRequest(BaseModel):
    plan_id: str
    plan_name: str
    amount: float = 0.0
    currency: str = "INR"
    payment_method: str
    country_code: str = "IN"
    tenant_id: Optional[str] = None


class CreateOrderRequest(BaseModel):
    tenant_id: Optional[str] = None
    plan_id: str = "growth"
    plan_name: str = "Growth Plan"
    billing_cycle: str = "monthly"
    country_code: str = "IN"
    currency: str = "INR"
    payment_method: str = "razorpay"
    base_amount: float = 0.0
    tax_amount: float = 0.0
    total_amount: float = 0.0
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    customer_phone: Optional[str] = None
    vpa_handle: Optional[str] = None


class VerifyPaymentRequest(BaseModel):
    tenant_id: Optional[str] = None
    transaction_id: Optional[str] = None
    invoice_no: Optional[str] = None
    plan_id: str = "growth"
    plan_name: str = "Growth Plan"
    billing_cycle: str = "monthly"
    country_code: str = "IN"
    currency: str = "INR"
    payment_method: str = "razorpay"
    base_amount: float = 0.0
    tax_amount: float = 0.0
    total_amount: float = 0.0
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    razorpay_order_id: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    razorpay_signature: Optional[str] = None


def _resolve_country(country_code: Optional[str]) -> Dict[str, Any]:
    code = (country_code or "IN").strip().upper()
    return COUNTRY_PAYMENT_MATRIX.get(code, COUNTRY_PAYMENT_MATRIX["IN"])


def _resolve_plan(plan_id: Optional[str]) -> Dict[str, Any]:
    key = (plan_id or "growth").strip().lower()
    if key not in PLAN_PRICING_MATRIX:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown subscription plan '{plan_id}'. Valid plans: starter, growth, enterprise.",
        )
    return PLAN_PRICING_MATRIX[key]


def _calculate_server_pricing(
    plan_id: str, billing_cycle: str, country_code: str
) -> Dict[str, Any]:
    """Compute authoritative base, tax, total, currency & minor units on the server."""
    plan = _resolve_plan(plan_id)
    profile = _resolve_country(country_code)
    cycle = "annually" if (billing_cycle or "").strip().lower() in ("annual", "annually", "yearly") else "monthly"

    monthly_local = int(profile["monthly_prices"][plan["plan_id"]])
    base_amount = int(round(monthly_local * 12 * 0.8)) if cycle == "annually" else monthly_local
    tax_amount = int(round(base_amount * float(profile["tax_rate"])))
    total_amount = base_amount + tax_amount
    # JPY is a zero-decimal currency in Razorpay; all other supported currencies use x100 subunits
    minor_multiplier = 1 if profile["currency"] == "JPY" else 100
    amount_minor = max(minor_multiplier, int(total_amount * minor_multiplier))

    return {
        "plan": plan,
        "profile": profile,
        "billing_cycle": cycle,
        "currency": profile["currency"],
        "base_amount": float(base_amount),
        "tax_amount": float(tax_amount),
        "total_amount": float(total_amount),
        "amount_minor": amount_minor,
    }


def _get_razorpay_keys() -> Tuple[str, str]:
    return (
        (settings.RAZORPAY_KEY_ID or "").strip(),
        (settings.RAZORPAY_KEY_SECRET or "").strip(),
    )


def _is_razorpay_configured(key_id: str, key_secret: str) -> bool:
    return bool(settings.RAZORPAY_ENABLED and key_id and key_secret)


def _resolve_gateway_mode(key_id: str, key_secret: str) -> str:
    if not _is_razorpay_configured(key_id, key_secret):
        return "test"
    if key_id.startswith("rzp_live_") or settings.PAYMENT_MODE.strip().lower() == "live":
        return "live"
    return "test_key"


def _get_razorpay_client(key_id: str, key_secret: str) -> razorpay.Client:
    return razorpay.Client(auth=(key_id, key_secret))


async def _resolve_authenticated_tenant(
    requested_tenant_id: Optional[str], current_user: User
) -> str:
    role = (getattr(current_user, "role", None) or "").lower()
    if requested_tenant_id and role == "super_admin":
        return await ensure_valid_tenant_id(requested_tenant_id)
    user_tid = str(getattr(current_user, "tenant_id", "") or "").strip()
    if not user_tid:
        raise HTTPException(status_code=403, detail="No workspace tenant associated with this account.")
    return await ensure_valid_tenant_id(user_tid)


def _build_upi_uri(vpa: str, name: str, amount: float, note: str) -> str:
    params = urllib.parse.urlencode(
        {
            "pa": vpa or settings.UPI_MERCHANT_VPA,
            "pn": name or settings.UPI_MERCHANT_NAME,
            "am": f"{max(1.0, float(amount)):.2f}",
            "cu": "INR",
            "tn": note[:48],
        }
    )
    return f"upi://pay?{params}"


async def _activate_tenant_subscription(
    tenant_id: str,
    plan_cap: str,
    billing_cycle: str,
    order_id: Optional[str],
    payment_id: Optional[str],
) -> None:
    t_row = await fetch_tenant_by_id_async(tenant_id)
    wcfg = dict(t_row.get("widget_config") or {}) if (t_row and isinstance(t_row.get("widget_config"), dict)) else {}
    wcfg["subscription_activated"] = True
    wcfg["trial_revoked"] = False
    wcfg["activated_at"] = datetime.now(timezone.utc).isoformat()
    wcfg["billing_cycle"] = billing_cycle
    if order_id:
        wcfg["last_razorpay_order_id"] = order_id
    if payment_id:
        wcfg["last_razorpay_payment_id"] = payment_id
    await update_supabase_row("tenants", tenant_id, {"status": "Active", "plan": plan_cap, "widget_config": wcfg})


@router.get("/config")
async def get_payment_config(country_code: str = Query("IN")):
    """Return environment-driven public Razorpay & country capabilities (never returns secrets)."""
    profile = _resolve_country(country_code)
    key_id, key_secret = _get_razorpay_keys()
    configured = _is_razorpay_configured(key_id, key_secret)
    mode = _resolve_gateway_mode(key_id, key_secret)
    return {
        "country": profile,
        "countries": list(COUNTRY_PAYMENT_MATRIX.values()),
        "razorpay_enabled": bool(settings.RAZORPAY_ENABLED),
        "razorpay_configured": configured,
        "razorpay_key_id": key_id if configured else "",
        "razorpay_mode": mode,
        "upi_merchant_vpa": settings.UPI_MERCHANT_VPA,
        "upi_merchant_name": settings.UPI_MERCHANT_NAME,
        "stripe_enabled": bool((settings.STRIPE_PUBLISHABLE_KEY or "").strip()),
        "plans": {
            k: {
                "plan_id": v["plan_id"],
                "plan_name": v["plan_name"],
                "monthly_price": profile["monthly_prices"][k],
                "inr_monthly": v["inr_monthly"],
                "usd_monthly": v["usd_monthly"],
            }
            for k, v in PLAN_PRICING_MATRIX.items()
        },
    }


@router.get("/")
async def list_transactions(
    tenant_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
):
    valid_tid = await _resolve_authenticated_tenant(tenant_id, current_user)
    rows = await fetch_supabase_table("payment_transactions", valid_tid)
    rows = rows or []
    rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    return rows


@router.post("/create-order")
async def create_payment_order(
    req: CreateOrderRequest,
    current_user: User = Depends(get_current_user),
):
    """Create a server-priced Razorpay Order using official Razorpay Orders API."""
    pricing = _calculate_server_pricing(req.plan_id, req.billing_cycle, req.country_code)
    profile = pricing["profile"]
    plan = pricing["plan"]

    method = (req.payment_method or profile["default_method"]).strip().lower()
    if method not in profile["methods"]:
        raise HTTPException(
            status_code=400,
            detail=f"Payment method '{method}' is not available in {profile['country_name']}. Supported: {', '.join(profile['methods'])}",
        )

    tid = await _resolve_authenticated_tenant(req.tenant_id, current_user)
    t_row = await fetch_tenant_by_id_async(tid)
    tx_id = str(uuid.uuid4())
    invoice_no = f"INV-{datetime.now(timezone.utc).strftime('%y%m%d')}-{tx_id[:6].upper()}"

    rzp_key_id, rzp_secret = _get_razorpay_keys()
    configured = _is_razorpay_configured(rzp_key_id, rzp_secret)
    gateway_mode = _resolve_gateway_mode(rzp_key_id, rzp_secret)

    if settings.PAYMENT_MODE.strip().lower() == "live" and not configured:
        raise HTTPException(
            status_code=503,
            detail="Live Razorpay API credentials are not configured on the backend server.",
        )

    rzp_order_id = f"order_sandbox_{uuid.uuid4().hex[:14]}"
    if configured:
        try:
            client = _get_razorpay_client(rzp_key_id, rzp_secret)
            order_payload = {
                "amount": pricing["amount_minor"],
                "currency": pricing["currency"],
                "receipt": invoice_no,
                "notes": {
                    "transaction_id": tx_id,
                    "tenant_id": tid,
                    "user_id": str(current_user.id),
                    "plan_id": plan["plan_id"],
                    "billing_cycle": pricing["billing_cycle"],
                    "country_code": profile["country_code"],
                    "payment_method": method,
                },
            }
            rzp_data = await asyncio.to_thread(client.order.create, order_payload)
            rzp_order_id = rzp_data["id"]
        except (BadRequestError, GatewayError, ServerError) as exc:
            logger.error("[PAYMENTS] Razorpay order creation failed for tenant=%s: %s", tid, exc)
            raise HTTPException(status_code=502, detail="Unable to create Razorpay payment order. Please try again.")
        except Exception as exc:
            logger.error("[PAYMENTS] Unexpected Razorpay order creation error for tenant=%s: %s", tid, exc)
            raise HTTPException(status_code=502, detail="Payment gateway communication failed. Please retry.")

    cust_name = (req.customer_name or getattr(current_user, "name", None) or "Builder Admin").strip()
    cust_email = (req.customer_email or getattr(current_user, "email", None) or "admin@propos.ai").strip()

    await insert_supabase_row(
        "payment_transactions",
        {
            "id": tx_id,
            "tenant_id": tid,
            "invoice_no": invoice_no,
            "plan_id": plan["plan_id"],
            "plan_name": plan["plan_name"],
            "region": profile["region"],
            "amount": pricing["total_amount"],
            "base_amount": pricing["base_amount"],
            "tax_amount": pricing["tax_amount"],
            "currency": pricing["currency"],
            "payment_method": method,
            "status": "PENDING",
            "customer_name": cust_name,
            "customer_email": cust_email,
            "company_name": (t_row.get("name") if t_row else None) or "Builder Workspace",
            "gateway_transaction_id": rzp_order_id,
        },
    )

    upi_uri = (
        _build_upi_uri(
            settings.UPI_MERCHANT_VPA,
            settings.UPI_MERCHANT_NAME,
            pricing["total_amount"],
            f"{invoice_no} {plan['plan_name']}",
        )
        if profile["country_code"] == "IN" and not configured
        else None
    )

    logger.info(
        "[PAYMENTS] Created order=%s invoice=%s tenant=%s country=%s method=%s amount=%.2f %s mode=%s",
        rzp_order_id,
        invoice_no,
        tid,
        profile["country_code"],
        method,
        pricing["total_amount"],
        pricing["currency"],
        gateway_mode,
    )
    return {
        "status": "created",
        "transaction_id": tx_id,
        "invoice_no": invoice_no,
        "order_id": rzp_order_id,
        "key_id": rzp_key_id if configured else "",
        "amount_minor": pricing["amount_minor"],
        "base_amount": pricing["base_amount"],
        "tax_amount": pricing["tax_amount"],
        "total_amount": pricing["total_amount"],
        "currency": pricing["currency"],
        "country_code": profile["country_code"],
        "billing_cycle": pricing["billing_cycle"],
        "payment_method": method,
        "gateway_mode": gateway_mode,
        "upi_uri": upi_uri,
        "upi_merchant_vpa": settings.UPI_MERCHANT_VPA,
        "upi_merchant_name": settings.UPI_MERCHANT_NAME,
    }


@router.post("/verify")
async def verify_and_activate_payment(
    req: VerifyPaymentRequest,
    current_user: User = Depends(get_current_user),
):
    """Verify Razorpay HMAC signature + server-to-server payment capture, then activate subscription."""
    tid = await _resolve_authenticated_tenant(req.tenant_id, current_user)
    rzp_key_id, rzp_secret = _get_razorpay_keys()
    configured = _is_razorpay_configured(rzp_key_id, rzp_secret)
    is_live = settings.PAYMENT_MODE.strip().lower() == "live" or rzp_key_id.startswith("rzp_live_")

    # Look up server-persisted order row owned by this tenant
    tenant_txs = await fetch_supabase_table("payment_transactions", tid) or []
    existing_tx: Optional[Dict[str, Any]] = None
    for row in tenant_txs:
        if req.transaction_id and str(row.get("id")) == str(req.transaction_id):
            existing_tx = row
            break
        if req.razorpay_order_id and str(row.get("gateway_transaction_id") or "") in (
            req.razorpay_order_id,
            f"{req.razorpay_order_id}|{req.razorpay_payment_id or ''}",
        ):
            existing_tx = row
            break

    if configured or is_live:
        if not existing_tx:
            raise HTTPException(status_code=404, detail="Payment order was not found for your workspace.")

        if not (req.razorpay_order_id and req.razorpay_payment_id and req.razorpay_signature):
            raise HTTPException(
                status_code=400,
                detail="Missing Razorpay verification parameters (razorpay_order_id, razorpay_payment_id, razorpay_signature).",
            )

        stored_ref = str(existing_tx.get("gateway_transaction_id") or "")
        if str(existing_tx.get("status") or "").upper() == "SUCCESS":
            if stored_ref in (req.razorpay_payment_id, f"{req.razorpay_order_id}|{req.razorpay_payment_id}"):
                plan_info = _resolve_plan(existing_tx.get("plan_id") or req.plan_id)
                return {
                    "status": "success",
                    "tenant_id": tid,
                    "plan": plan_info["plan_cap"],
                    "trial_phase": "paid",
                    "transaction": existing_tx,
                }
            raise HTTPException(status_code=409, detail="This payment order has already been settled.")

        if stored_ref != req.razorpay_order_id:
            raise HTTPException(status_code=400, detail="Razorpay order ID does not match workspace order record.")

        client = _get_razorpay_client(rzp_key_id, rzp_secret)
        try:
            await asyncio.to_thread(
                client.utility.verify_payment_signature,
                {
                    "razorpay_order_id": req.razorpay_order_id.strip(),
                    "razorpay_payment_id": req.razorpay_payment_id.strip(),
                    "razorpay_signature": req.razorpay_signature.strip(),
                },
            )
        except SignatureVerificationError:
            logger.warning(
                "[PAYMENTS] Signature verification failed for order=%s tenant=%s",
                req.razorpay_order_id,
                tid,
            )
            raise HTTPException(status_code=400, detail="Razorpay payment signature verification failed.")

        # Server-to-server verification directly against Razorpay API
        try:
            rzp_payment = await asyncio.to_thread(client.payment.fetch, req.razorpay_payment_id.strip())
        except Exception as exc:
            logger.error("[PAYMENTS] Failed to fetch Razorpay payment=%s: %s", req.razorpay_payment_id, exc)
            raise HTTPException(status_code=502, detail="Could not verify payment status with Razorpay.")

        expected_currency = str(existing_tx.get("currency") or "INR").upper()
        minor_multiplier = 1 if expected_currency == "JPY" else 100
        expected_amount_minor = max(minor_multiplier, int(round(float(existing_tx.get("amount") or 0) * minor_multiplier)))

        if str(rzp_payment.get("order_id") or "") != req.razorpay_order_id.strip():
            logger.warning(
                "[PAYMENTS] Order mismatch from Razorpay payment=%s: got=%s expected=%s",
                req.razorpay_payment_id,
                rzp_payment.get("order_id"),
                req.razorpay_order_id,
            )
            raise HTTPException(status_code=400, detail="Razorpay payment order mismatch.")

        if int(rzp_payment.get("amount") or 0) != expected_amount_minor or str(rzp_payment.get("currency") or "").upper() != expected_currency:
            logger.warning(
                "[PAYMENTS] Amount/currency mismatch payment=%s: got=%s %s expected=%s %s",
                req.razorpay_payment_id,
                rzp_payment.get("amount"),
                rzp_payment.get("currency"),
                expected_amount_minor,
                expected_currency,
            )
            raise HTTPException(status_code=400, detail="Razorpay payment amount or currency mismatch.")

        pay_status = str(rzp_payment.get("status") or "").lower()
        if pay_status == "authorized":
            try:
                rzp_payment = await asyncio.to_thread(
                    client.payment.capture,
                    req.razorpay_payment_id.strip(),
                    expected_amount_minor,
                    {"currency": expected_currency},
                )
                pay_status = str(rzp_payment.get("status") or "").lower()
            except Exception as exc:
                logger.error("[PAYMENTS] Capture failed for payment=%s: %s", req.razorpay_payment_id, exc)
                raise HTTPException(status_code=502, detail="Razorpay payment capture failed.")

        if pay_status != "captured":
            raise HTTPException(status_code=400, detail=f"Payment is not captured yet (status: {pay_status or 'unknown'}).")

        actual_method = str(rzp_payment.get("method") or existing_tx.get("payment_method") or req.payment_method or "razorpay")
        tx_id = str(existing_tx["id"])
        invoice_no = str(existing_tx["invoice_no"])
        plan_info = _resolve_plan(existing_tx.get("plan_id") or req.plan_id)
        gateway_ref = f"{req.razorpay_order_id.strip()}|{req.razorpay_payment_id.strip()}"

        await update_supabase_row(
            "payment_transactions",
            tx_id,
            {
                "status": "SUCCESS",
                "gateway_transaction_id": gateway_ref,
                "payment_method": actual_method,
            },
        )
        await _activate_tenant_subscription(
            tid,
            plan_info["plan_cap"],
            req.billing_cycle,
            req.razorpay_order_id.strip(),
            req.razorpay_payment_id.strip(),
        )

        settled_tx = {
            **existing_tx,
            "status": "SUCCESS",
            "gateway_transaction_id": gateway_ref,
            "payment_method": actual_method,
        }
        logger.info(
            "[PAYMENTS] Verified live/test Razorpay payment tx=%s order=%s payment=%s tenant=%s plan=%s",
            tx_id,
            req.razorpay_order_id,
            req.razorpay_payment_id,
            tid,
            plan_info["plan_cap"],
        )
        return {
            "status": "success",
            "tenant_id": tid,
            "plan": plan_info["plan_cap"],
            "trial_phase": "paid",
            "transaction": settled_tx,
        }

    # Pure local sandbox mode (only when no Razorpay keys configured AND PAYMENT_MODE != live)
    pricing = _calculate_server_pricing(req.plan_id, req.billing_cycle, req.country_code)
    profile = pricing["profile"]
    plan_info = pricing["plan"]
    t_row = await fetch_tenant_by_id_async(tid)

    tx_id = str(existing_tx["id"]) if existing_tx else (req.transaction_id or str(uuid.uuid4()))
    invoice_no = (
        str(existing_tx["invoice_no"])
        if existing_tx
        else (req.invoice_no or f"INV-{datetime.now(timezone.utc).strftime('%y%m%d')}-{tx_id[:6].upper()}")
    )
    pay_ref = req.razorpay_payment_id or f"pay_sandbox_{uuid.uuid4().hex[:14]}"

    tx_payload = {
        "id": tx_id,
        "tenant_id": tid,
        "invoice_no": invoice_no,
        "plan_id": plan_info["plan_id"],
        "plan_name": plan_info["plan_name"],
        "region": profile["region"],
        "amount": pricing["total_amount"],
        "base_amount": pricing["base_amount"],
        "tax_amount": pricing["tax_amount"],
        "currency": pricing["currency"],
        "payment_method": req.payment_method,
        "status": "SUCCESS",
        "customer_name": req.customer_name or getattr(current_user, "name", None) or "Builder Admin",
        "customer_email": req.customer_email or getattr(current_user, "email", None) or "admin@propos.ai",
        "company_name": (t_row.get("name") if t_row else None) or "Builder Workspace",
        "gateway_transaction_id": pay_ref,
    }

    if existing_tx:
        await update_supabase_row(
            "payment_transactions",
            tx_id,
            {"status": "SUCCESS", "gateway_transaction_id": pay_ref, "payment_method": req.payment_method},
        )
    else:
        await insert_supabase_row("payment_transactions", tx_payload)

    await _activate_tenant_subscription(tid, plan_info["plan_cap"], pricing["billing_cycle"], req.razorpay_order_id, pay_ref)

    logger.info(
        "[PAYMENTS] Verified sandbox payment tx=%s invoice=%s method=%s tenant=%s plan=%s",
        tx_id,
        invoice_no,
        req.payment_method,
        tid,
        plan_info["plan_cap"],
    )
    return {
        "status": "success",
        "tenant_id": tid,
        "plan": plan_info["plan_cap"],
        "trial_phase": "paid",
        "transaction": tx_payload,
    }


@router.post("/webhook")
async def razorpay_webhook(request: Request):
    """Receive & verify signed Razorpay webhooks (payment.captured, order.paid, payment.failed)."""
    webhook_secret = (settings.RAZORPAY_WEBHOOK_SECRET or "").strip()
    if not webhook_secret:
        raise HTTPException(status_code=503, detail="RAZORPAY_WEBHOOK_SECRET is not configured.")

    signature = (request.headers.get("x-razorpay-signature") or "").strip()
    if not signature:
        raise HTTPException(status_code=400, detail="Missing X-Razorpay-Signature header.")

    raw_bytes = await request.body()
    raw_body = raw_bytes.decode("utf-8")

    expected_sig = hmac.new(webhook_secret.encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, signature):
        logger.warning("[PAYMENTS] Rejected Razorpay webhook with invalid signature.")
        raise HTTPException(status_code=400, detail="Invalid Razorpay webhook signature.")

    payload = await request.json()
    event = str(payload.get("event") or "")
    payment_entity = (payload.get("payload") or {}).get("payment", {}).get("entity", {}) or {}
    order_entity = (payload.get("payload") or {}).get("order", {}).get("entity", {}) or {}

    notes = payment_entity.get("notes") or order_entity.get("notes") or {}
    tx_id = notes.get("transaction_id")
    tenant_id = notes.get("tenant_id")
    plan_id = notes.get("plan_id") or "growth"
    billing_cycle = notes.get("billing_cycle") or "monthly"
    order_id = payment_entity.get("order_id") or order_entity.get("id")
    payment_id = payment_entity.get("id")

    if event in ("payment.captured", "order.paid") and tx_id and tenant_id:
        valid_tid = await ensure_valid_tenant_id(tenant_id)
        plan_info = _resolve_plan(plan_id)
        gateway_ref = f"{order_id}|{payment_id}" if (order_id and payment_id) else (payment_id or order_id or "")
        await update_supabase_row(
            "payment_transactions",
            str(tx_id),
            {
                "status": "SUCCESS",
                **({"gateway_transaction_id": gateway_ref} if gateway_ref else {}),
                **({"payment_method": payment_entity.get("method")} if payment_entity.get("method") else {}),
            },
        )
        await _activate_tenant_subscription(valid_tid, plan_info["plan_cap"], billing_cycle, order_id, payment_id)
        logger.info("[PAYMENTS] Webhook %s activated tenant=%s tx=%s", event, valid_tid, tx_id)
    elif event == "payment.failed" and tx_id:
        await update_supabase_row("payment_transactions", str(tx_id), {"status": "FAILED"})
        logger.warning("[PAYMENTS] Webhook payment.failed marked tx=%s FAILED", tx_id)

    return {"status": "ok", "event": event}


@router.post("/checkout")
async def create_checkout_session(
    payment_in: PaymentInitRequest,
    current_user: User = Depends(get_current_user),
):
    """Disabled in live/configured Razorpay mode; prevents unverified subscription activation."""
    key_id, key_secret = _get_razorpay_keys()
    if _is_razorpay_configured(key_id, key_secret) or settings.PAYMENT_MODE.strip().lower() == "live":
        raise HTTPException(
            status_code=400,
            detail="Direct checkout activation is disabled when Razorpay is configured. Use /payments/create-order and /payments/verify.",
        )

    return await verify_and_activate_payment(
        VerifyPaymentRequest(
            tenant_id=payment_in.tenant_id,
            plan_id=payment_in.plan_id,
            plan_name=payment_in.plan_name,
            country_code=payment_in.country_code,
            currency=payment_in.currency,
            payment_method=payment_in.payment_method,
            customer_name=getattr(current_user, "name", None),
            customer_email=getattr(current_user, "email", None),
        ),
        current_user=current_user,
    )
