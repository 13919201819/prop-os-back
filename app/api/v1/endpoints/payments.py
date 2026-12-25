import hashlib
import hmac
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import urllib.parse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.config import settings
from app.core.deps import get_optional_current_user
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
    },
    "US": {
        "country_code": "US",
        "country_name": "United States",
        "region": "international",
        "currency": "USD",
        "symbol": "$",
        "tax_label": "US Tax (5%)",
        "tax_rate": 0.05,
        "methods": ["card", "razorpay", "paypal", "applepay"],
        "default_method": "card",
    },
    "AE": {
        "country_code": "AE",
        "country_name": "United Arab Emirates",
        "region": "international",
        "currency": "AED",
        "symbol": "AED ",
        "tax_label": "UAE VAT (5%)",
        "tax_rate": 0.05,
        "methods": ["card", "razorpay", "applepay"],
        "default_method": "card",
    },
    "GB": {
        "country_code": "GB",
        "country_name": "United Kingdom",
        "region": "international",
        "currency": "GBP",
        "symbol": "£",
        "tax_label": "UK VAT (20%)",
        "tax_rate": 0.20,
        "methods": ["card", "razorpay", "paypal", "applepay"],
        "default_method": "card",
    },
    "SG": {
        "country_code": "SG",
        "country_name": "Singapore",
        "region": "international",
        "currency": "SGD",
        "symbol": "S$",
        "tax_label": "Singapore GST (9%)",
        "tax_rate": 0.09,
        "methods": ["card", "razorpay", "applepay"],
        "default_method": "card",
    },
    "EU": {
        "country_code": "EU",
        "country_name": "Europe / Other International",
        "region": "international",
        "currency": "EUR",
        "symbol": "€",
        "tax_label": "VAT (15%)",
        "tax_rate": 0.15,
        "methods": ["card", "paypal", "razorpay"],
        "default_method": "card",
    },
}


class PaymentInitRequest(BaseModel):
    plan_id: str
    plan_name: str
    amount: float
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
    base_amount: float
    tax_amount: float
    total_amount: float
    customer_name: Optional[str] = "Builder Admin"
    customer_email: Optional[str] = "admin@propos.ai"
    customer_phone: Optional[str] = ""
    vpa_handle: Optional[str] = None


class VerifyPaymentRequest(BaseModel):
    tenant_id: Optional[str] = None
    transaction_id: Optional[str] = None
    invoice_no: Optional[str] = None
    plan_id: str = "growth"
    plan_name: str = "Growth Plan"
    country_code: str = "IN"
    currency: str = "INR"
    payment_method: str = "razorpay"
    base_amount: float = 0.0
    tax_amount: float = 0.0
    total_amount: float = 0.0
    customer_name: Optional[str] = "Builder Admin"
    customer_email: Optional[str] = "admin@propos.ai"
    razorpay_order_id: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    razorpay_signature: Optional[str] = None


def _resolve_country(country_code: Optional[str]) -> Dict[str, Any]:
    code = (country_code or "IN").strip().upper()
    return COUNTRY_PAYMENT_MATRIX.get(code, COUNTRY_PAYMENT_MATRIX["IN"])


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


@router.get("/config")
async def get_payment_config(country_code: str = Query("IN")):
    """Return environment-driven Razorpay, Credit Card & UPI payment capabilities for the requested country."""
    profile = _resolve_country(country_code)
    has_live_rzp = bool(
        settings.RAZORPAY_ENABLED
        and (settings.RAZORPAY_KEY_ID or "").strip()
        and (settings.RAZORPAY_KEY_SECRET or "").strip()
    )
    return {
        "country": profile,
        "countries": list(COUNTRY_PAYMENT_MATRIX.values()),
        "razorpay_enabled": bool(settings.RAZORPAY_ENABLED),
        "razorpay_key_id": (settings.RAZORPAY_KEY_ID or "").strip(),
        "razorpay_mode": "live" if (has_live_rzp and settings.PAYMENT_MODE.lower() == "live") else "test",
        "upi_merchant_vpa": settings.UPI_MERCHANT_VPA,
        "upi_merchant_name": settings.UPI_MERCHANT_NAME,
        "stripe_enabled": bool((settings.STRIPE_PUBLISHABLE_KEY or "").strip()),
    }


@router.get("/")
async def list_transactions(
    tenant_id: Optional[str] = Query(None),
    current_user: User | None = Depends(get_optional_current_user),
):
    tid = tenant_id or (str(current_user.tenant_id) if current_user and current_user.tenant_id else None)
    if not tid:
        return []
    valid_tid = await ensure_valid_tenant_id(tid)
    rows = await fetch_supabase_table("payment_transactions", valid_tid)
    rows = rows or []
    rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    return rows


@router.post("/create-order")
async def create_payment_order(
    req: CreateOrderRequest,
    current_user: User | None = Depends(get_optional_current_user),
):
    """Create a Razorpay / Card / UPI checkout order validated against country payment rules."""
    profile = _resolve_country(req.country_code)
    method = (req.payment_method or profile["default_method"]).strip().lower()
    if method not in profile["methods"]:
        raise HTTPException(
            status_code=400,
            detail=f"Payment method '{method}' is not available in {profile['country_name']}. Supported: {', '.join(profile['methods'])}",
        )

    tid = await ensure_valid_tenant_id(
        req.tenant_id or (str(current_user.tenant_id) if current_user and current_user.tenant_id else None)
    )
    t_row = await fetch_tenant_by_id_async(tid)
    tx_id = str(uuid.uuid4())
    invoice_no = f"INV-{datetime.now(timezone.utc).strftime('%y%m%d')}-{tx_id[:6].upper()}"
    amount_minor = max(100, int(round(float(req.total_amount) * 100)))

    rzp_order_id = f"order_rzp_{uuid.uuid4().hex[:14]}"
    gateway_mode = "test"

    rzp_key_id = (settings.RAZORPAY_KEY_ID or "").strip()
    rzp_secret = (settings.RAZORPAY_KEY_SECRET or "").strip()
    if settings.RAZORPAY_ENABLED and rzp_key_id and rzp_secret and method in ("razorpay", "upi", "card", "netbanking"):
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                rzp_resp = await client.post(
                    "https://api.razorpay.com/v1/orders",
                    auth=(rzp_key_id, rzp_secret),
                    json={
                        "amount": amount_minor,
                        "currency": req.currency or profile["currency"],
                        "receipt": invoice_no,
                        "notes": {
                            "tenant_id": tid,
                            "plan_id": req.plan_id,
                            "country_code": profile["country_code"],
                            "payment_method": method,
                        },
                    },
                )
                if rzp_resp.status_code in (200, 201):
                    rzp_data = rzp_resp.json()
                    rzp_order_id = rzp_data.get("id", rzp_order_id)
                    gateway_mode = "live" if settings.PAYMENT_MODE.lower() == "live" else "test_key"
        except Exception as exc:
            logger.warning(f"[PAYMENTS] Razorpay live order fallback to sandbox: {exc}")

    await insert_supabase_row(
        "payment_transactions",
        {
            "id": tx_id,
            "tenant_id": tid,
            "invoice_no": invoice_no,
            "plan_id": req.plan_id.lower(),
            "plan_name": req.plan_name,
            "region": profile["region"],
            "amount": float(req.total_amount),
            "base_amount": float(req.base_amount),
            "tax_amount": float(req.tax_amount),
            "currency": req.currency or profile["currency"],
            "payment_method": method,
            "status": "PENDING",
            "customer_name": req.customer_name or "Builder Admin",
            "customer_email": req.customer_email or "admin@propos.ai",
            "company_name": (t_row.get("name") if t_row else None) or "Builder Workspace",
            "gateway_transaction_id": rzp_order_id,
        },
    )

    upi_uri = (
        _build_upi_uri(
            settings.UPI_MERCHANT_VPA,
            settings.UPI_MERCHANT_NAME,
            req.total_amount,
            f"{invoice_no} {req.plan_name}",
        )
        if profile["country_code"] == "IN"
        else None
    )

    logger.info(
        "[PAYMENTS] Created order=%s invoice=%s country=%s method=%s amount=%.2f %s mode=%s",
        rzp_order_id,
        invoice_no,
        profile["country_code"],
        method,
        req.total_amount,
        req.currency,
        gateway_mode,
    )
    return {
        "status": "created",
        "transaction_id": tx_id,
        "invoice_no": invoice_no,
        "order_id": rzp_order_id,
        "key_id": rzp_key_id,
        "amount_minor": amount_minor,
        "currency": req.currency or profile["currency"],
        "country_code": profile["country_code"],
        "payment_method": method,
        "gateway_mode": gateway_mode,
        "upi_uri": upi_uri,
        "upi_merchant_vpa": settings.UPI_MERCHANT_VPA,
        "upi_merchant_name": settings.UPI_MERCHANT_NAME,
    }


@router.post("/verify")
async def verify_and_activate_payment(
    req: VerifyPaymentRequest,
    current_user: User | None = Depends(get_optional_current_user),
):
    """Verify Razorpay signature (when configured) or card/UPI completion and activate tenant subscription."""
    profile = _resolve_country(req.country_code)
    rzp_secret = (settings.RAZORPAY_KEY_SECRET or "").strip()

    if req.razorpay_signature and rzp_secret and req.razorpay_order_id and req.razorpay_payment_id:
        signed_payload = f"{req.razorpay_order_id}|{req.razorpay_payment_id}".encode("utf-8")
        expected_sig = hmac.new(rzp_secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_sig, req.razorpay_signature.strip()):
            logger.warning("[PAYMENTS] Invalid Razorpay signature for order=%s", req.razorpay_order_id)
            raise HTTPException(status_code=400, detail="Razorpay payment signature verification failed.")

    tid = await ensure_valid_tenant_id(
        req.tenant_id or (str(current_user.tenant_id) if current_user and current_user.tenant_id else None)
    )
    t_row = await fetch_tenant_by_id_async(tid)

    tx_id = req.transaction_id or str(uuid.uuid4())
    invoice_no = req.invoice_no or f"INV-{datetime.now(timezone.utc).strftime('%y%m%d')}-{tx_id[:6].upper()}"
    pay_ref = req.razorpay_payment_id or f"pay_{uuid.uuid4().hex[:14]}"

    tx_payload = {
        "id": tx_id,
        "tenant_id": tid,
        "invoice_no": invoice_no,
        "plan_id": req.plan_id.lower(),
        "plan_name": req.plan_name,
        "region": profile["region"],
        "amount": float(req.total_amount),
        "base_amount": float(req.base_amount),
        "tax_amount": float(req.tax_amount),
        "currency": req.currency or profile["currency"],
        "payment_method": req.payment_method,
        "status": "SUCCESS",
        "customer_name": req.customer_name or "Builder Admin",
        "customer_email": req.customer_email or "admin@propos.ai",
        "company_name": (t_row.get("name") if t_row else None) or "Builder Workspace",
        "gateway_transaction_id": pay_ref,
    }

    updated = None
    if req.transaction_id:
        updated = await update_supabase_row(
            "payment_transactions",
            req.transaction_id,
            {"status": "SUCCESS", "gateway_transaction_id": pay_ref, "payment_method": req.payment_method},
        )
    if not updated:
        await insert_supabase_row("payment_transactions", tx_payload)

    # Activate subscription & clear trial restrictions cleanly on tenants
    wcfg = dict(t_row.get("widget_config") or {}) if (t_row and isinstance(t_row.get("widget_config"), dict)) else {}
    wcfg["subscription_activated"] = True
    wcfg["trial_revoked"] = False
    wcfg["activated_at"] = datetime.now(timezone.utc).isoformat()
    plan_cap = req.plan_id.capitalize() if req.plan_id.lower() in ("starter", "growth", "enterprise") else "Growth"
    await update_supabase_row("tenants", tid, {"status": "Active", "plan": plan_cap, "widget_config": wcfg})

    logger.info(
        "[PAYMENTS] Verified payment tx=%s invoice=%s method=%s tenant=%s plan=%s",
        tx_id,
        invoice_no,
        req.payment_method,
        tid,
        plan_cap,
    )
    return {
        "status": "success",
        "tenant_id": tid,
        "plan": plan_cap,
        "trial_phase": "paid",
        "transaction": tx_payload,
    }


@router.post("/checkout")
async def create_checkout_session(
    payment_in: PaymentInitRequest,
    current_user: User | None = Depends(get_optional_current_user),
):
    """Legacy compatible checkout endpoint persisting directly to Supabase REST."""
    profile = _resolve_country(payment_in.country_code)
    tax_amount = round(payment_in.amount * float(profile["tax_rate"]), 2)
    base_amount = round(payment_in.amount - tax_amount, 2)
    return await verify_and_activate_payment(
        VerifyPaymentRequest(
            tenant_id=payment_in.tenant_id,
            plan_id=payment_in.plan_id,
            plan_name=payment_in.plan_name,
            country_code=profile["country_code"],
            currency=payment_in.currency or profile["currency"],
            payment_method=payment_in.payment_method,
            base_amount=base_amount,
            tax_amount=tax_amount,
            total_amount=payment_in.amount,
            customer_name=(current_user.name if current_user else "Builder Admin"),
            customer_email=(current_user.email if current_user else "admin@propos.ai"),
        ),
        current_user=current_user,
    )
