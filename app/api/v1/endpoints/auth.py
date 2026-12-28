import time
import random
import uuid
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, Any, Dict
from pydantic import BaseModel, EmailStr
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_
from sqlalchemy.orm import joinedload
from app.db.session import get_db, mark_db_unavailable
from app.models.models import User, Tenant
from app.schemas.schemas import UserCreate, UserResponse, ForgotPasswordSchema, ResetPasswordSchema
from app.core.config import settings
from app.core.security import verify_password, get_password_hash, create_access_token
from app.core.deps import get_current_user
from app.core.supabase_rest import (
    fetch_user_from_supabase_rest_async,
    fetch_tenant_by_id_async,
    fetch_supabase_table,
    update_supabase_row,
    insert_supabase_row,
    update_supabase_user_by_email_async,
    insert_supabase_user_async,
    ensure_valid_tenant_id,
)
from app.services.email_service import send_brevo_otp_email, send_trial_expiry_email, OTP_STORE

logger = logging.getLogger("propos.auth")
router = APIRouter()

# High-Performance In-Memory User Cache (TTL 30s)
_USER_CACHE: dict = {}
_USER_CACHE_TTL_SEC: int = 30


def invalidate_user_cache(email: str) -> None:
    clean = email.strip().lower()
    _USER_CACHE.pop(clean, None)


def _is_otp_not_expired(expires_val: Any) -> bool:
    if not expires_val:
        return False
    now_utc = datetime.now(timezone.utc)
    if isinstance(expires_val, datetime):
        dt = expires_val if expires_val.tzinfo else expires_val.replace(tzinfo=timezone.utc)
        return dt > now_utc
    if isinstance(expires_val, (int, float)):
        return float(expires_val) > time.time()
    if isinstance(expires_val, str):
        try:
            dt = datetime.fromisoformat(expires_val.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt > now_utc
        except ValueError:
            return False
    return False


def _resolve_tenant_name(raw_name: Optional[str]) -> str:
    if raw_name and raw_name.strip() and "'s Workspace" not in raw_name:
        return raw_name.strip()
    return "Builder Workspace"


def _parse_dt_utc(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


async def evaluate_tenant_trial_status(
    tenant_id: str,
    notify_email: Optional[str] = None,
    notify_name: Optional[str] = None,
    tenant_row: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluate 30-day Free Trial + 7-day Export Grace Window + Permanent Revocation:
      - Paid plan (verified SUCCESS payment_transaction OR Active Growth/Enterprise with tx): full access ('paid')
      - Days 0..30: 'active' free trial
      - Days 31..37: 'grace_export' (operations blocked; data download/export allowed)
      - Day > 37 or status == 'Suspended': 'revoked' (account locked, cannot reuse email for free trial)
    """
    row = tenant_row or await fetch_tenant_by_id_async(tenant_id)
    if not row:
        return {
            "tenant_id": tenant_id,
            "is_paid": False,
            "trial_phase": "active",
            "trial_days_remaining": settings.FREE_TRIAL_DAYS,
            "grace_days_remaining": settings.TRIAL_EXPORT_GRACE_DAYS,
            "days_elapsed": 0,
            "status": "Trialing",
        }

    txs = await fetch_supabase_table("payment_transactions", tenant_id, select_cols="id,status,plan_id") or []
    has_paid_tx = any(str(t.get("status") or "").upper() in ("SUCCESS", "COMPLETED", "PAID") for t in txs)
    tenant_status = str(row.get("status") or "Trialing")
    wcfg = dict(row.get("widget_config") or {}) if isinstance(row.get("widget_config"), dict) else {}

    if has_paid_tx or wcfg.get("subscription_activated") is True:
        return {
            "tenant_id": tenant_id,
            "is_paid": True,
            "trial_phase": "paid",
            "trial_days_remaining": 0,
            "grace_days_remaining": 0,
            "days_elapsed": 0,
            "status": "Active",
            "plan": row.get("plan") or "Growth",
        }

    joined_dt = _parse_dt_utc(row.get("joined_date")) or datetime.now(timezone.utc)
    days_elapsed = max(0, (datetime.now(timezone.utc) - joined_dt).days)
    trial_len = settings.FREE_TRIAL_DAYS
    grace_len = settings.TRIAL_EXPORT_GRACE_DAYS

    if tenant_status == "Suspended" or wcfg.get("trial_revoked") is True or days_elapsed > (trial_len + grace_len):
        phase = "revoked"
        trial_rem = 0
        grace_rem = 0
        if tenant_status != "Suspended" or wcfg.get("trial_revoked") is not True:
            wcfg["trial_revoked"] = True
            await update_supabase_row("tenants", tenant_id, {"status": "Suspended", "widget_config": wcfg})
    elif days_elapsed >= trial_len:
        phase = "grace_export"
        trial_rem = 0
        grace_rem = max(1, (trial_len + grace_len) - days_elapsed)
    else:
        phase = "active"
        trial_rem = max(1, trial_len - days_elapsed)
        grace_rem = grace_len

    # Dispatch warning/expiry email once per phase threshold (<=3 days left, grace_export, or revoked)
    should_mail = (phase == "active" and trial_rem <= 3) or phase in ("grace_export", "revoked")
    if notify_email and should_mail and wcfg.get("trial_notice_sent_phase") != phase:
        days_for_mail = trial_rem if phase == "active" else grace_rem
        await send_trial_expiry_email(
            to_email=notify_email,
            user_name=notify_name or "",
            tenant_name=_resolve_tenant_name(row.get("name")),
            phase=phase,
            days_remaining=days_for_mail,
        )
        wcfg["trial_notice_sent_phase"] = phase
        wcfg["trial_notice_sent_at"] = datetime.now(timezone.utc).isoformat()
        await update_supabase_row("tenants", tenant_id, {"widget_config": wcfg})

    return {
        "tenant_id": tenant_id,
        "is_paid": False,
        "trial_phase": phase,
        "trial_days_remaining": trial_rem,
        "grace_days_remaining": grace_rem,
        "days_elapsed": days_elapsed,
        "status": "Suspended" if phase == "revoked" else ("Trialing" if phase == "active" else tenant_status),
        "plan": row.get("plan") or "Starter",
    }


async def get_user_record(
    email: str,
    db: Optional[AsyncSession] = None,
    bypass_cache: bool = False
) -> Optional[Dict[str, Any]]:
    """
    Single-pass indexed user lookup (with eager-loaded Tenant to avoid N+1 queries)
    across PostgreSQL and Supabase REST API, backed by a short-TTL cache.
    """
    clean_email = email.strip().lower()
    if not clean_email or "@" not in clean_email:
        return None

    now = time.time()
    if not bypass_cache and clean_email in _USER_CACHE:
        cached_entry, expiry = _USER_CACHE[clean_email]
        if now < expiry:
            logger.info(f"[AUTH STEP] get_user_record cache HIT for {clean_email}")
            return cached_entry

    logger.info(f"[AUTH STEP] get_user_record lookup started for {clean_email} (bypass_cache={bypass_cache})")

    user_record: Optional[Dict[str, Any]] = None

    # 1. Primary indexed lookup via PostgreSQL / SQLite (joinedload Tenant in 1 query)
    if db:
        try:
            res = await db.execute(
                select(User)
                .options(joinedload(User.tenant))
                .where(
                    or_(
                        User.email == clean_email,
                        func.lower(User.email) == clean_email
                    )
                )
            )
            db_user = res.scalars().first()
            if db_user:
                user_record = {
                    "id": str(db_user.id),
                    "tenant_id": str(db_user.tenant_id),
                    "tenant_name": _resolve_tenant_name(db_user.tenant.name if db_user.tenant else None),
                    "name": db_user.name,
                    "email": clean_email,
                    "password_hash": db_user.password_hash or "",
                    "role": db_user.role or "builder_admin",
                    "is_active": db_user.is_active if db_user.is_active is not None else True,
                    "otp_code": db_user.otp_code,
                    "otp_expires_at": db_user.otp_expires_at,
                    "_db_user": db_user,
                }
        except BaseException as err:
            mark_db_unavailable(str(err) or type(err).__name__)
            logger.info(f"Auth DB lookup notice for {clean_email}: {type(err).__name__} {err}")

    # 2. Secondary lookup via Pooled Async Supabase REST API
    if not user_record:
        sup_u = await fetch_user_from_supabase_rest_async(clean_email)
        if sup_u:
            raw_tid = sup_u.get("tenant_id")
            resolved_tenant_id = await ensure_valid_tenant_id(raw_tid)
            tenant_row = await fetch_tenant_by_id_async(resolved_tenant_id)
            user_record = {
                "id": str(sup_u.get("id") or uuid.uuid4()),
                "tenant_id": resolved_tenant_id,
                "tenant_name": _resolve_tenant_name(tenant_row.get("name") if tenant_row else None),
                "name": sup_u.get("name") or clean_email.split("@")[0],
                "email": clean_email,
                "password_hash": sup_u.get("password_hash") or "",
                "role": sup_u.get("role") or "builder_admin",
                "is_active": sup_u.get("is_active") if sup_u.get("is_active") is not None else True,
                "otp_code": sup_u.get("otp_code"),
                "otp_expires_at": sup_u.get("otp_expires_at"),
            }

    if user_record:
        cacheable = {k: v for k, v in user_record.items() if k != "_db_user"}
        _USER_CACHE[clean_email] = (cacheable, now + _USER_CACHE_TTL_SEC)

    return user_record


class LoginRequest(BaseModel):
    username: Optional[str] = None
    email: Optional[str] = None
    password: str


class OtpRequestSchema(BaseModel):
    email: EmailStr
    name: Optional[str] = ""


class OtpVerifySchema(BaseModel):
    email: EmailStr
    otp_code: str
    clear_otp: bool = True


@router.get("/check-email")
async def check_email(email: str, db: Optional[AsyncSession] = Depends(get_db)):
    clean_email = email.strip().lower()
    user = await get_user_record(clean_email, db, bypass_cache=True)
    logger.info(f"[AUTH STEP] check-email for {clean_email} -> exists={bool(user)}")
    return {"exists": bool(user), "email": clean_email}


@router.post("/register", response_model=UserResponse)
async def register(user_in: UserCreate, db: Optional[AsyncSession] = Depends(get_db)):
    clean_email = user_in.email.strip().lower()
    logger.info(f"[AUTH STEP] register started for {clean_email}, role={user_in.role}")
    pw_hash = get_password_hash(user_in.password)
    user_id = str(uuid.uuid4())
    tenant_id = str(uuid.uuid4())
    role = user_in.role or "builder_admin"

    # Strict check: duplicate user check across DB & Supabase REST
    existing_user = await get_user_record(clean_email, db, bypass_cache=True)
    if existing_user:
        trial_info = await evaluate_tenant_trial_status(
            existing_user["tenant_id"], notify_email=clean_email, notify_name=existing_user.get("name")
        )
        if trial_info["trial_phase"] == "revoked":
            logger.warning(f"[AUTH STEP] register blocked revoked trial email={clean_email}")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"You have ended your free trial for '{clean_email}' and the export grace window has expired. Please activate a paid plan to restore your account."
            )
        logger.warning(f"[AUTH STEP] register rejected duplicate email={clean_email}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"An account with mail id '{clean_email}' already exists. Please sign in instead."
        )

    actual_tenant_name = user_in.tenant_name or f"{user_in.name}'s Organization"

    # Save asynchronously to Supabase REST
    await insert_supabase_user_async(
        user_id=user_id,
        tenant_id=tenant_id,
        name=user_in.name,
        email=clean_email,
        password_hash=pw_hash,
        role=role,
        tenant_name=actual_tenant_name,
    )

    # Save to local Database if available
    if db:
        try:
            new_tenant = Tenant(id=uuid.UUID(tenant_id), name=actual_tenant_name)
            db.add(new_tenant)
            await db.flush()

            new_user = User(
                id=uuid.UUID(user_id),
                tenant_id=new_tenant.id,
                name=user_in.name,
                email=clean_email,
                password_hash=pw_hash,
                role=role,
                last_login=datetime.now(timezone.utc)
            )
            db.add(new_user)
            await db.commit()
        except BaseException as err:
            mark_db_unavailable(str(err) or type(err).__name__)
            logger.info(f"Register DB notice for {clean_email}: {type(err).__name__} {err}")

    invalidate_user_cache(clean_email)
    logger.info(f"[AUTH STEP] register completed for {clean_email} user_id={user_id} tenant_id={tenant_id}")
    return {
        "id": user_id,
        "tenant_id": tenant_id,
        "tenant_name": actual_tenant_name,
        "name": user_in.name,
        "email": clean_email,
        "role": role,
        "password_hash": pw_hash,
        "last_login": datetime.now(timezone.utc)
    }


@router.post("/login")
async def login(req: LoginRequest, db: Optional[AsyncSession] = Depends(get_db)):
    raw_email = req.email or req.username or ""
    clean_email = raw_email.strip().lower()
    logger.info(f"[AUTH STEP] login attempt for {clean_email}")
    if not clean_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email address is required."
        )

    # 1. Single-pass user + tenant lookup
    user = await get_user_record(clean_email, db)

    if not user:
        logger.warning(f"[AUTH STEP] login failed: user not found for {clean_email}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"The entered email ID '{clean_email}' does not exist. Please check your email or create a new account."
        )

    if user.get("is_active") is False:
        logger.warning(f"[AUTH STEP] login blocked: inactive user {clean_email}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Account '{clean_email}' is inactive. Please verify your email or contact support."
        )

    stored_hash = user.get("password_hash") or ""
    if not stored_hash or not verify_password(req.password, stored_hash):
        logger.warning(f"[AUTH STEP] login failed: invalid password for {clean_email}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid password for '{clean_email}'. Please check your password and try again.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    trial_info = await evaluate_tenant_trial_status(
        user["tenant_id"], notify_email=clean_email, notify_name=user.get("name")
    )
    if trial_info["trial_phase"] == "revoked":
        logger.warning(f"[AUTH STEP] login blocked: free trial revoked for {clean_email}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Your free trial for '{clean_email}' has ended and account access has been revoked. Activate a paid plan to restore your account."
        )

    user_id = user["id"]
    tenant_id = user["tenant_id"]
    role = user["role"]
    tenant_name = user.get("tenant_name") or "Builder Workspace"

    # Update last_login without blocking on slow queries
    now_utc = datetime.now(timezone.utc)
    if db and "_db_user" in user:
        try:
            user["_db_user"].last_login = now_utc
            await db.commit()
        except BaseException:
            pass
    await update_supabase_user_by_email_async(clean_email, {"last_login": now_utc.isoformat()})

    access_token = create_access_token(subject=user_id, tenant_id=tenant_id, role=role)
    logger.info(f"[AUTH STEP] login succeeded for {clean_email} user_id={user_id} tenant_id={tenant_id} role={role}")
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "email_valid": True,
        "password_valid": True,
        "user": {
            "id": user_id,
            "email": clean_email,
            "name": user.get("name") or clean_email.split("@")[0],
            "role": role,
            "tenant_id": tenant_id,
            "tenant_name": tenant_name
        },
        "message": "Authentication successful"
    }


@router.post("/request-otp")
async def request_otp(otp_in: OtpRequestSchema, db: Optional[AsyncSession] = Depends(get_db)):
    clean_email = otp_in.email.strip().lower()
    logger.info(f"[AUTH STEP] request-otp started for {clean_email}")
    otp_code = str(random.randint(100000, 999999))
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    expires_iso = expires_at.isoformat()

    OTP_STORE[clean_email] = {
        "code": otp_code,
        "expires_at": time.time() + 300
    }

    existing_user = await get_user_record(clean_email, db, bypass_cache=True)
    if existing_user:
        trial_info = await evaluate_tenant_trial_status(
            existing_user["tenant_id"], notify_email=clean_email, notify_name=existing_user.get("name")
        )
        if trial_info["trial_phase"] == "revoked":
            logger.warning(f"[AUTH STEP] request-otp blocked: free trial ended for {clean_email}")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"You have ended your free trial for '{clean_email}'. Re-creating a free trial with the same email is not allowed — please activate a paid plan."
            )
    display_name = (otp_in.name or "").strip() or (existing_user.get("name") if existing_user else "") or clean_email.split("@")[0].capitalize()

    if not existing_user:
        tenant_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())
        org_name = f"{display_name}'s Organization"
        await insert_supabase_user_async(
            user_id=user_id,
            tenant_id=tenant_id,
            name=display_name,
            email=clean_email,
            password_hash="",
            role="builder_admin",
            tenant_name=org_name,
            otp_code=otp_code,
            otp_expires_at=expires_iso,
        )
        if db:
            try:
                new_tenant = Tenant(id=uuid.UUID(tenant_id), name=org_name)
                db.add(new_tenant)
                await db.flush()
                new_user = User(
                    id=uuid.UUID(user_id),
                    tenant_id=new_tenant.id,
                    name=display_name,
                    email=clean_email,
                    role="builder_admin",
                    password_hash="",
                    otp_code=otp_code,
                    otp_expires_at=expires_at,
                    last_login=datetime.now(timezone.utc)
                )
                db.add(new_user)
                await db.commit()
            except BaseException as err:
                mark_db_unavailable(str(err) or type(err).__name__)
                logger.info(f"Request OTP DB insert notice: {err}")
    else:
        await update_supabase_user_by_email_async(
            clean_email,
            {"otp_code": otp_code, "otp_expires_at": expires_iso}
        )
        if db and "_db_user" in existing_user:
            try:
                db_user = existing_user["_db_user"]
                db_user.otp_code = otp_code
                db_user.otp_expires_at = expires_at
                await db.commit()
            except BaseException as err:
                mark_db_unavailable(str(err) or type(err).__name__)
                logger.info(f"Request OTP DB update notice: {err}")

    invalidate_user_cache(clean_email)

    # Await email dispatch so caller gets real delivery status
    email_result = await send_brevo_otp_email(clean_email, otp_code, display_name)
    email_sent = bool(email_result.get("sent"))
    logger.info(f"[AUTH STEP] request-otp email dispatch for {clean_email}: sent={email_sent}, provider={email_result.get('provider')}, error={email_result.get('error')}")

    response_payload: Dict[str, Any] = {
        "status": "success",
        "email_sent": email_sent,
        "provider": email_result.get("provider"),
        "message": (
            f"Verification OTP sent to '{clean_email}'."
            if email_sent
            else "OTP generated and stored, but email delivery failed."
        ),
    }
    if not email_sent:
        response_payload["email_error"] = email_result.get("error")
        if settings.ALLOW_DEV_OTP_FALLBACK:
            response_payload["fallback_otp"] = otp_code

    return response_payload


@router.post("/verify-otp")
async def verify_otp(verify_in: OtpVerifySchema, db: Optional[AsyncSession] = Depends(get_db)):
    clean_email = verify_in.email.strip().lower()
    entered_code = verify_in.otp_code.strip()
    logger.info(f"[AUTH STEP] verify-otp started for {clean_email} (clear_otp={verify_in.clear_otp})")

    is_valid = False
    record = OTP_STORE.get(clean_email)
    if record and record.get("code") == entered_code and time.time() < record.get("expires_at", 0):
        is_valid = True

    # Single lookup across DB / Supabase REST (also used for activation below)
    user = await get_user_record(clean_email, db, bypass_cache=True)

    if not is_valid and user:
        if user.get("otp_code") == entered_code and _is_otp_not_expired(user.get("otp_expires_at")):
            is_valid = True

    if not is_valid:
        logger.warning(f"[AUTH STEP] verify-otp rejected invalid/expired OTP for {clean_email}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code. Please check your email inbox and enter the 6-digit OTP code."
        )

    if verify_in.clear_otp:
        OTP_STORE.pop(clean_email, None)

    user_id = user["id"] if user else str(uuid.uuid4())
    tenant_id = user["tenant_id"] if user else await ensure_valid_tenant_id(None)
    tenant_name = user.get("tenant_name", "Builder Workspace") if user else "Builder Workspace"
    role = user["role"] if user else "builder_admin"
    user_name = user.get("name") if user else clean_email.split("@")[0]

    now_utc = datetime.now(timezone.utc)
    if verify_in.clear_otp:
        if db and user and "_db_user" in user:
            try:
                db_user = user["_db_user"]
                db_user.is_active = True
                db_user.last_login = now_utc
                db_user.otp_code = None
                db_user.otp_expires_at = None
                await db.commit()
            except BaseException as err:
                mark_db_unavailable(str(err) or type(err).__name__)

        await update_supabase_user_by_email_async(
            clean_email,
            {
                "is_active": True,
                "last_login": now_utc.isoformat(),
                "otp_code": None,
                "otp_expires_at": None,
            },
        )
        invalidate_user_cache(clean_email)

    access_token = create_access_token(subject=user_id, tenant_id=tenant_id, role=role)
    logger.info(f"[AUTH STEP] verify-otp succeeded for {clean_email} user_id={user_id} tenant_id={tenant_id}")
    return {
        "status": "success",
        "verified": True,
        "email": clean_email,
        "access_token": access_token,
        "user": {
            "id": user_id,
            "email": clean_email,
            "name": user_name,
            "role": role,
            "tenant_id": tenant_id,
            "tenant_name": tenant_name,
        },
        "message": "Email verified and account activated successfully."
    }


@router.post("/forgot-password")
async def forgot_password(req: ForgotPasswordSchema, db: Optional[AsyncSession] = Depends(get_db)):
    clean_email = req.email.strip().lower()
    logger.info(f"[AUTH STEP] forgot-password started for {clean_email}")

    user = await get_user_record(clean_email, db, bypass_cache=True)
    if not user:
        logger.warning(f"[AUTH STEP] forgot-password user not found for {clean_email}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"The entered email ID '{clean_email}' does not exist. Please check your email or create a new account."
        )

    user_name = user.get("name") or clean_email.split("@")[0].capitalize()
    otp_code = str(random.randint(100000, 999999))
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    expires_iso = expires_at.isoformat()

    OTP_STORE[clean_email] = {
        "code": otp_code,
        "expires_at": time.time() + 600
    }

    if db and "_db_user" in user:
        try:
            db_user = user["_db_user"]
            db_user.otp_code = otp_code
            db_user.otp_expires_at = expires_at
            await db.commit()
        except BaseException as err:
            mark_db_unavailable(str(err) or type(err).__name__)

    await update_supabase_user_by_email_async(
        clean_email,
        {"otp_code": otp_code, "otp_expires_at": expires_iso}
    )
    invalidate_user_cache(clean_email)

    email_result = await send_brevo_otp_email(clean_email, otp_code, user_name, is_password_reset=True)
    email_sent = bool(email_result.get("sent"))

    response_payload: Dict[str, Any] = {
        "status": "success",
        "email_sent": email_sent,
        "provider": email_result.get("provider"),
        "message": (
            f"Password reset verification code sent to '{clean_email}'."
            if email_sent
            else "Password reset OTP generated, but email delivery failed."
        ),
    }
    if not email_sent:
        response_payload["email_error"] = email_result.get("error")
        if settings.ALLOW_DEV_OTP_FALLBACK:
            response_payload["fallback_otp"] = otp_code

    return response_payload


@router.post("/reset-password")
async def reset_password(req: ResetPasswordSchema, db: Optional[AsyncSession] = Depends(get_db)):
    clean_email = req.email.strip().lower()
    entered_code = req.otp_code.strip()
    logger.info(f"[AUTH STEP] reset-password started for {clean_email}")

    is_valid = False
    record = OTP_STORE.get(clean_email)
    if record and record.get("code") == entered_code and time.time() < record.get("expires_at", 0):
        is_valid = True

    user = await get_user_record(clean_email, db, bypass_cache=True)
    if not is_valid and user:
        if user.get("otp_code") == entered_code and _is_otp_not_expired(user.get("otp_expires_at")):
            is_valid = True

    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code. Please check your email inbox and try again."
        )

    new_hash = get_password_hash(req.new_password)
    OTP_STORE.pop(clean_email, None)

    await update_supabase_user_by_email_async(
        clean_email,
        {
            "password_hash": new_hash,
            "otp_code": None,
            "otp_expires_at": None,
        },
    )

    if db and user and "_db_user" in user:
        try:
            db_user = user["_db_user"]
            db_user.password_hash = new_hash
            db_user.otp_code = None
            db_user.otp_expires_at = None
            await db.commit()
        except BaseException as err:
            mark_db_unavailable(str(err) or type(err).__name__)

    invalidate_user_cache(clean_email)
    logger.info(f"[AUTH STEP] reset-password succeeded for {clean_email}")
    return {
        "status": "success",
        "message": "Password reset successfully. You can now sign in with your new password."
    }


@router.get("/me", response_model=UserResponse)
async def read_current_user(current_user: User = Depends(get_current_user)):
    logger.info(f"[AUTH STEP] /auth/me resolved user={current_user.email} tenant={current_user.tenant_id}")
    return current_user


@router.post("/logout")
async def logout():
    logger.info("[AUTH STEP] /auth/logout processed")
    return {"status": "success", "message": "Successfully logged out"}


@router.get("/trial-status")
async def get_trial_status(tenant_id: str, email: Optional[str] = None):
    """Return real-time trial phase ('paid' | 'active' | 'grace_export' | 'revoked')."""
    valid_tid = await ensure_valid_tenant_id(tenant_id)
    return await evaluate_tenant_trial_status(valid_tid, notify_email=email)


class TrialReminderSchema(BaseModel):
    tenant_id: str
    email: EmailStr
    name: Optional[str] = ""
    phase: Optional[str] = None
    days_remaining: int = 0


@router.post("/trial-reminder")
async def send_trial_reminder_endpoint(payload: TrialReminderSchema):
    """Send trial expiry / grace export warning email to workspace admin."""
    valid_tid = await ensure_valid_tenant_id(payload.tenant_id)
    t_row = await fetch_tenant_by_id_async(valid_tid)
    t_name = _resolve_tenant_name(t_row.get("name") if t_row else None)
    status_info = await evaluate_tenant_trial_status(valid_tid, tenant_row=t_row)
    res = await send_trial_expiry_email(
        to_email=payload.email.strip().lower(),
        user_name=payload.name or "",
        tenant_name=t_name,
        phase=payload.phase or status_info["trial_phase"],
        days_remaining=payload.days_remaining if payload.days_remaining > 0 else status_info["grace_days_remaining"],
    )
    return {"status": "success", "email_result": res, "trial": status_info}


class TrialActivateSchema(BaseModel):
    tenant_id: Optional[str] = None
    email: Optional[EmailStr] = None
    plan_id: str = "growth"
    plan_name: str = "Growth Plan"
    amount: float = 29999.0
    currency: str = "INR"
    payment_method: str = "online"


@router.post("/trial-activate")
async def activate_subscription_after_trial(
    payload: TrialActivateSchema,
    current_user: User = Depends(get_current_user),
    db: Optional[AsyncSession] = Depends(get_db),
):
    """Super-admin / dev-only activation; live subscriptions must verify through /payments/verify."""
    role = (getattr(current_user, "role", None) or "").lower()
    if role != "super_admin" and (
        settings.PAYMENT_MODE.strip().lower() == "live"
        or bool((settings.RAZORPAY_KEY_ID or "").strip() and (settings.RAZORPAY_KEY_SECRET or "").strip())
    ):
        raise HTTPException(
            status_code=403,
            detail="Subscriptions must be activated via verified Razorpay payment (/payments/create-order & /payments/verify).",
        )
    target_tid = payload.tenant_id if role == "super_admin" else getattr(current_user, "tenant_id", None)
    if not target_tid and payload.email and role == "super_admin":
        u = await get_user_record(str(payload.email), db, bypass_cache=True)
        if u:
            target_tid = u["tenant_id"]
    valid_tid = await ensure_valid_tenant_id(target_tid)
    t_row = await fetch_tenant_by_id_async(valid_tid)
    wcfg = dict(t_row.get("widget_config") or {}) if (t_row and isinstance(t_row.get("widget_config"), dict)) else {}
    wcfg["subscription_activated"] = True
    wcfg["trial_revoked"] = False
    wcfg["activated_at"] = datetime.now(timezone.utc).isoformat()

    plan_cap = payload.plan_id.capitalize() if payload.plan_id.lower() in ("starter", "growth", "enterprise") else "Growth"
    await update_supabase_row("tenants", valid_tid, {"status": "Active", "plan": plan_cap, "widget_config": wcfg})

    tx_id = str(uuid.uuid4())
    await insert_supabase_row("payment_transactions", {
        "id": tx_id,
        "tenant_id": valid_tid,
        "invoice_no": f"INV-{datetime.now(timezone.utc).strftime('%y%m%d')}-{tx_id[:6].upper()}",
        "plan_id": payload.plan_id.lower(),
        "plan_name": payload.plan_name,
        "region": "india" if payload.currency == "INR" else "global",
        "amount": payload.amount,
        "base_amount": payload.amount,
        "tax_amount": 0.0,
        "currency": payload.currency,
        "payment_method": payload.payment_method,
        "status": "SUCCESS",
        "customer_name": (t_row.get("name") if t_row else None) or "Builder Admin",
        "customer_email": str(payload.email or "admin@propos.ai"),
        "company_name": (t_row.get("name") if t_row else None) or "Builder Workspace",
        "gateway_transaction_id": f"pay_{tx_id[:12]}",
    })

    return {"status": "success", "tenant_id": valid_tid, "trial_phase": "paid", "plan": plan_cap}


@router.get("/export-workspace")
async def export_workspace_data(tenant_id: str):
    """Export all workspace data during active trial, grace export window, or paid plan; blocked once revoked."""
    import asyncio
    valid_tid = await ensure_valid_tenant_id(tenant_id)
    trial_info = await evaluate_tenant_trial_status(valid_tid)
    if trial_info["trial_phase"] == "revoked":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your export grace period has ended and account access is revoked. Activate a paid plan to restore your data."
        )

    projects, flats, leads, visits = await asyncio.gather(
        fetch_supabase_table("projects", valid_tid),
        fetch_supabase_table("flats", valid_tid),
        fetch_supabase_table("leads", valid_tid),
        fetch_supabase_table("site_visit_bookings", valid_tid),
    )
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tenant_id": valid_tid,
        "trial_phase": trial_info["trial_phase"],
        "projects": projects or [],
        "units": flats or [],
        "leads": leads or [],
        "site_visit_bookings": visits or [],
    }
