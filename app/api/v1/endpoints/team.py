from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from uuid import UUID
from app.db.session import get_db
from app.models.models import User, TenantSalesExecutive
from app.schemas.schemas import SalesExecCreate, SalesExecResponse

router = APIRouter()

from app.core.supabase_rest import (
    fetch_supabase_table,
    fetch_tenant_by_id_async,
    update_supabase_row,
    update_supabase_rows_filter,
    delete_supabase_row,
)


class SalesExecUpdate(BaseModel):
    tenant_id: Optional[str] = Field(None, alias="tenantId")
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    role: Optional[str] = None
    system_role: Optional[str] = Field(None, alias="systemRole")
    status: Optional[str] = None
    avatar_url: Optional[str] = Field(None, alias="avatar")
    badge: Optional[str] = None
    deals_closed: Optional[int] = Field(None, alias="dealsClosed")
    sales_revenue_cr: Optional[float] = Field(None, alias="salesRevenueCr")
    conversion_rate: Optional[str] = Field(None, alias="conversionRate")
    avg_response_time: Optional[str] = Field(None, alias="avgResponseTime")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True

@router.get("/", response_model=List[Dict[str, Any]])
@router.get("", response_model=List[Dict[str, Any]], include_in_schema=False)
@router.get("/executives", response_model=List[Dict[str, Any]])
async def get_team_executives(tenant_id: Optional[str] = Query(None)):
    """Fetch sales executive team members for builder tenant"""
    from app.api.v1.endpoints.analytics import get_executive_leaderboard
    if not tenant_id:
        return []
    return await get_executive_leaderboard(tenant_id)

@router.post("/", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
@router.post("", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED, include_in_schema=False)
@router.post("/executives", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
async def create_team_executive(
    exec_in: SalesExecCreate,
    tenant_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db)
):
    from app.core.supabase_rest import insert_supabase_row, ensure_valid_tenant_id
    import uuid

    target_tenant_id = await ensure_valid_tenant_id(tenant_id or exec_in.tenant_id)
    new_id = str(uuid.uuid4())
    exec_email = exec_in.email or f"{exec_in.name.lower().replace(' ', '.')}.{new_id[:6]}@builder.com"

    exec_payload = {
        "id": new_id,
        "tenant_id": target_tenant_id,
        "name": exec_in.name,
        "role": exec_in.role or "Sales Executive",
        "avatar_url": exec_in.avatar_url or "",
        "deals_closed": int(exec_in.deals_closed or 0),
        "sales_revenue_cr": float(exec_in.sales_revenue_cr or 0.0),
        "conversion_rate": exec_in.conversion_rate or "0%",
        "avg_response_time": exec_in.avg_response_time or "-",
        "badge": exec_in.badge or ""
    }

    user_payload = {
        "id": new_id,
        "tenant_id": target_tenant_id,
        "name": exec_in.name,
        "email": exec_email,
        "phone": exec_in.phone or "",
        "password_hash": "$2b$12$eImiTXuWVxfM37uY4JANjO5E/805t87aH2.570z6nS2v2y87y87y87y",
        "role": "sales_exec",
        "is_active": True,
        "avatar_url": exec_in.avatar_url or ""
    }

    # Dual-table insertion into tenant_sales_executives and users table
    inserted_exec = await insert_supabase_row("tenant_sales_executives", exec_payload)
    await insert_supabase_row("users", user_payload)

    out = dict(inserted_exec or exec_payload)
    out["email"] = exec_email
    out["phone"] = exec_in.phone or ""
    out["status"] = "Active"
    return out


@router.put("/{exec_id}")
@router.patch("/{exec_id}")
async def update_team_executive(exec_id: str, exec_in: SalesExecUpdate, db: AsyncSession = Depends(get_db)):
    update_payload: dict = {}
    if exec_in.name is not None:
        update_payload["name"] = exec_in.name.strip()
    if exec_in.role is not None:
        update_payload["role"] = exec_in.role
    if exec_in.avatar_url is not None:
        update_payload["avatar_url"] = exec_in.avatar_url
    if exec_in.deals_closed is not None:
        update_payload["deals_closed"] = int(exec_in.deals_closed)
    if exec_in.sales_revenue_cr is not None:
        update_payload["sales_revenue_cr"] = float(exec_in.sales_revenue_cr)
    if exec_in.conversion_rate is not None:
        update_payload["conversion_rate"] = exec_in.conversion_rate
    if exec_in.avg_response_time is not None:
        update_payload["avg_response_time"] = exec_in.avg_response_time

    if exec_in.status == "On Leave":
        update_payload["badge"] = "On Leave"
    elif exec_in.status == "Inactive":
        update_payload["badge"] = "Inactive"
    elif exec_in.badge is not None:
        update_payload["badge"] = exec_in.badge
    elif exec_in.status == "Active":
        update_payload["badge"] = "Active Executive"

    res = None
    if update_payload:
        res = await update_supabase_row("tenant_sales_executives", exec_id, update_payload)

    user_update: dict = {}
    if exec_in.name is not None:
        user_update["name"] = exec_in.name.strip()
    if exec_in.email is not None:
        user_update["email"] = exec_in.email.strip()
    if exec_in.phone is not None:
        user_update["phone"] = exec_in.phone.strip()
    if exec_in.avatar_url is not None:
        user_update["avatar_url"] = exec_in.avatar_url
    if exec_in.system_role is not None:
        user_update["role"] = exec_in.system_role
    if exec_in.status is not None:
        user_update["is_active"] = exec_in.status != "Inactive"

    if user_update:
        await update_supabase_row("users", exec_id, user_update)

    return res or {"id": exec_id, **update_payload, **user_update}


@router.delete("/{exec_id}")
async def delete_team_executive(exec_id: str, db: AsyncSession = Depends(get_db)):
    await update_supabase_rows_filter("leads", {"assigned_sales_exec_id": f"eq.{exec_id}"}, {"assigned_sales_exec_id": None})
    await update_supabase_rows_filter("site_visit_bookings", {"assigned_sales_exec_id": f"eq.{exec_id}"}, {"assigned_sales_exec_id": None})

    del_exec = await delete_supabase_row("tenant_sales_executives", exec_id)
    del_user = await delete_supabase_row("users", exec_id)
    if not del_exec and not del_user:
        raise HTTPException(status_code=500, detail=f"Failed to delete sales executive {exec_id} from database.")

    return {"status": "success", "id": exec_id, "message": f"Executive {exec_id} deleted from database"}


class DashboardAccessPayload(BaseModel):
    allowed: bool


@router.patch("/{exec_id}/dashboard-access")
async def set_executive_dashboard_access(
    exec_id: str,
    payload: DashboardAccessPayload,
    tenant_id: Optional[str] = Query(None),
):
    """Allow or revoke Admin Metrics Dashboard visibility for a specific sales executive."""
    from app.core.supabase_rest import ensure_valid_tenant_id

    target_tenant_id = await ensure_valid_tenant_id(tenant_id)
    tenant_row = await fetch_tenant_by_id_async(target_tenant_id)
    wcfg = dict(tenant_row.get("widget_config") or {}) if (tenant_row and isinstance(tenant_row.get("widget_config"), dict)) else {}
    allowed_ids = list(wcfg.get("dashboard_allowed_exec_ids") or [])
    if payload.allowed:
        if exec_id not in allowed_ids:
            allowed_ids.append(exec_id)
    else:
        allowed_ids = [x for x in allowed_ids if str(x) != str(exec_id)]
    wcfg["dashboard_allowed_exec_ids"] = allowed_ids
    await update_supabase_row("tenants", target_tenant_id, {"widget_config": wcfg})
    return {
        "status": "success",
        "exec_id": exec_id,
        "allowed": payload.allowed,
        "dashboard_allowed_exec_ids": allowed_ids,
    }
