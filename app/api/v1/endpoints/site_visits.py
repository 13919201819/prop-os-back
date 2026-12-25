import asyncio
import logging
from typing import List, Optional

logger = logging.getLogger(__name__)
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.db.session import get_db
from app.models.models import SiteVisitBooking, User
from app.core.deps import get_optional_current_user
from pydantic import BaseModel
from datetime import date
from uuid import UUID

router = APIRouter()

from pydantic import BaseModel, Field, field_validator
from app.core.validators import normalize_and_validate_email, normalize_and_validate_phone

class SiteVisitCreate(BaseModel):
    lead_id: Optional[str] = Field(None, alias="leadId")
    project_id: Optional[str] = Field(None, alias="projectId")
    buyer_name: Optional[str] = Field(None, alias="buyerName")
    buyer_phone: Optional[str] = Field(None, alias="buyerPhone")
    buyer_email: Optional[str] = Field("", alias="buyerEmail")
    visit_date: Optional[str] = Field(None, alias="visitDate")
    visit_time: Optional[str] = Field(None, alias="visitTime")
    visitors_count: Optional[int] = Field(1, alias="visitorsCount")
    preferred_config: Optional[str] = Field("3 BHK", alias="preferredConfig")
    booking_type: Optional[str] = Field("Manual", alias="bookingType")
    assigned_sales_exec_id: Optional[str] = Field(None, alias="assignedSalesExecId")
    assigned_sales_exec: Optional[str] = Field(None, alias="assignedSalesExec")
    notes: Optional[str] = ""

    @field_validator("buyer_phone")
    @classmethod
    def check_buyer_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return normalize_and_validate_phone(v, required=False, field_name="Buyer phone number")

    @field_validator("buyer_email")
    @classmethod
    def check_buyer_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return normalize_and_validate_email(v, required=False, field_name="Buyer email")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True

class AssignExecSchema(BaseModel):
    exec_id: Optional[str] = Field(None, alias="execId")
    exec_name: Optional[str] = Field(None, alias="execName")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True

class RescheduleSchema(BaseModel):
    new_date: str = Field(..., alias="newDate")
    new_time: str = Field(..., alias="newTime")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True

class CancelSchema(BaseModel):
    reason: Optional[str] = "Cancelled by User"


class AvailabilityUpdateSchema(BaseModel):
    tenant_id: Optional[str] = None
    exec_id: str = "ALL_TEAM"
    date: str
    time: str = "ALL"
    blocked: bool = True
    reason: Optional[str] = ""


@router.get("/availability")
async def get_site_visit_availability(
    tenant_id: Optional[str] = Query(None),
    visit_date: Optional[str] = Query(None, alias="date"),
):
    from app.core.supabase_rest import ensure_valid_tenant_id
    from app.services.availability_service import get_tenant_availability

    target_tenant_id = await ensure_valid_tenant_id(tenant_id)
    return get_tenant_availability(target_tenant_id, visit_date)


@router.post("/availability")
async def update_site_visit_availability(body: AvailabilityUpdateSchema):
    from app.core.supabase_rest import ensure_valid_tenant_id
    from app.services.availability_service import set_exec_availability

    target_tenant_id = await ensure_valid_tenant_id(body.tenant_id)
    return set_exec_availability(
        tenant_id=target_tenant_id,
        exec_id=body.exec_id or "ALL_TEAM",
        visit_date=body.date,
        visit_time=body.time or "ALL",
        blocked=body.blocked,
        reason=body.reason or "",
    )

async def ensure_valid_project_id(tenant_id: str, project_id: Optional[str] = None) -> str:
    from app.core.supabase_rest import fetch_supabase_table, insert_supabase_row
    import uuid

    if project_id and len(project_id) == 36:
        existing = await fetch_supabase_table("projects", tenant_id=None, extra_params={"id": f"eq.{project_id}"})
        if existing and len(existing) > 0:
            return project_id

    projects = await fetch_supabase_table("projects", tenant_id=tenant_id)
    if projects and len(projects) > 0:
        return projects[0].get("id")

    all_projects = await fetch_supabase_table("projects")
    if all_projects and len(all_projects) > 0:
        return all_projects[0].get("id")

    new_project_id = str(uuid.uuid4())
    project_payload = {
        "id": new_project_id,
        "tenant_id": tenant_id,
        "name": "Prestige Grand Pinnacle",
        "location": "Whitefield",
        "city": "Bengaluru",
        "min_price_lakhs": 95.0,
        "max_price_lakhs": 250.0,
        "status": "Under Construction"
    }
    await insert_supabase_row("projects", project_payload)
    return new_project_id


def format_visit_datetime_iso(visit_date_str: Optional[str], visit_time_str: Optional[str]) -> Optional[str]:
    if not visit_date_str:
        return None
    try:
        time_part = "10:00:00"
        if visit_time_str:
            clean_time = visit_time_str.strip().upper()
            from datetime import datetime
            parsed_time = datetime.strptime(clean_time, "%I:%M %p").strftime("%H:%M:%S")
            time_part = parsed_time
        return f"{visit_date_str}T{time_part}Z"
    except Exception:
        return f"{visit_date_str}T10:00:00Z"


async def ensure_valid_lead_id(
    tenant_id: str,
    project_id: str,
    lead_id: Optional[str] = None,
    buyer_name: str = "Valued Buyer",
    buyer_phone: str = "+91 98765 43210",
    buyer_email: str = "",
    visit_date: Optional[str] = None,
    visit_time: Optional[str] = None,
    preferred_config: Optional[str] = None,
    assigned_sales_exec_id: Optional[str] = None
) -> str:
    from app.core.supabase_rest import fetch_supabase_table, insert_supabase_row, update_supabase_row
    import uuid

    iso_visit_date = format_visit_datetime_iso(visit_date, visit_time)
    
    target_lead_id = None
    if lead_id and len(lead_id) == 36:
        existing = await fetch_supabase_table("leads", tenant_id=None, extra_params={"id": f"eq.{lead_id}"})
        if existing and len(existing) > 0:
            target_lead_id = lead_id

    if not target_lead_id and buyer_phone:
        existing_phone = await fetch_supabase_table("leads", tenant_id=tenant_id, extra_params={"phone": f"eq.{buyer_phone}"})
        if existing_phone and len(existing_phone) > 0:
            target_lead_id = existing_phone[0].get("id")

    if target_lead_id:
        update_data = {
            "status": "Site Visit Booked"
        }
        if iso_visit_date:
            update_data["visit_date"] = iso_visit_date
        if preferred_config:
            update_data["preferred_config"] = preferred_config
        if assigned_sales_exec_id:
            update_data["assigned_sales_exec_id"] = assigned_sales_exec_id
        await update_supabase_row("leads", target_lead_id, update_data)
        return target_lead_id

    new_lead_id = str(uuid.uuid4())
    lead_payload = {
        "id": new_lead_id,
        "tenant_id": tenant_id,
        "project_id": project_id,
        "name": buyer_name or "Valued Buyer",
        "phone": buyer_phone or "+91 98765 43210",
        "email": buyer_email or "",
        "status": "Site Visit Booked",
        "visit_date": iso_visit_date,
        "preferred_config": preferred_config or "3 BHK",
        "assigned_sales_exec_id": assigned_sales_exec_id,
        "lead_score": "HOT",
        "source": "Site Visit Booking"
    }
    await insert_supabase_row("leads", lead_payload)
    return new_lead_id


async def ensure_valid_sales_exec_id(
    tenant_id: str,
    exec_id: Optional[str] = None,
    exec_name: Optional[str] = None
) -> Optional[str]:
    from app.core.supabase_rest import fetch_supabase_table, insert_supabase_row
    import uuid

    if exec_id and len(exec_id) == 36:
        user_rows = await fetch_supabase_table("users", tenant_id=None, extra_params={"id": f"eq.{exec_id}"})
        if user_rows and len(user_rows) > 0:
            return exec_id

    exec_users = await fetch_supabase_table("users", tenant_id=tenant_id, extra_params={"role": "eq.sales_exec"})
    if exec_users and len(exec_users) > 0:
        if exec_name:
            for u in exec_users:
                if u.get("name", "").strip().lower() == exec_name.strip().lower():
                    return u.get("id")
        return exec_users[0].get("id")

    any_tenant_users = await fetch_supabase_table("users", tenant_id)
    if any_tenant_users and len(any_tenant_users) > 0:
        return any_tenant_users[0].get("id")

    all_users = await fetch_supabase_table("users")
    if all_users and len(all_users) > 0:
        return all_users[0].get("id")

    new_user_id = str(uuid.uuid4())
    target_name = exec_name or "Vikram Malhotra"
    user_payload = {
        "id": new_user_id,
        "tenant_id": tenant_id,
        "name": target_name,
        "email": f"sales.exec.{new_user_id[:8]}@propos.com",
        "password_hash": "$2b$12$eImiTXuWVxfM37uY4JANjO5E/805t87aH2.570z6nS2v2y87y87y87y",
        "role": "sales_exec",
        "is_active": True
    }
    await insert_supabase_row("users", user_payload)
    return new_user_id


@router.get("/")
@router.get("", include_in_schema=False)
async def list_site_visits(
    tenant_id: Optional[str] = Query(None)
):
    from app.core.supabase_rest import fetch_supabase_table
    if not tenant_id or not str(tenant_id).strip():
        logger.info("[BOOKING STEP] list_site_visits skipped: missing tenant_id")
        return []
    clean_tenant_id = str(tenant_id).strip()
    logger.info("[BOOKING STEP] list_site_visits tenant_id=%s", clean_tenant_id)
    rows = await fetch_supabase_table("site_visit_bookings", clean_tenant_id)
    logger.info("[BOOKING STEP] list_site_visits returned %d rows", len(rows or []))
    return rows if rows else []

@router.post("/")
@router.post("", include_in_schema=False)
async def create_site_visit(
    booking_in: SiteVisitCreate,
    tenant_id: Optional[str] = Query(None),
    db: Optional[AsyncSession] = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user)
):
    from app.core.supabase_rest import insert_supabase_row, ensure_valid_tenant_id
    import uuid

    target_tenant_id = await ensure_valid_tenant_id(tenant_id or (str(current_user.tenant_id) if current_user else None))
    target_project_id = await ensure_valid_project_id(target_tenant_id, booking_in.project_id)
    target_exec_id = await ensure_valid_sales_exec_id(
        tenant_id=target_tenant_id,
        exec_id=booking_in.assigned_sales_exec_id,
        exec_name=booking_in.assigned_sales_exec
    )
    target_lead_id = await ensure_valid_lead_id(
        tenant_id=target_tenant_id,
        project_id=target_project_id,
        lead_id=booking_in.lead_id,
        buyer_name=booking_in.buyer_name or "Valued Buyer",
        buyer_phone=booking_in.buyer_phone or "+91 98765 43210",
        buyer_email=booking_in.buyer_email or "",
        visit_date=booking_in.visit_date,
        visit_time=booking_in.visit_time,
        preferred_config=booking_in.preferred_config,
        assigned_sales_exec_id=target_exec_id
    )

    booking_id = str(uuid.uuid4())

    payload = {
        "id": booking_id,
        "tenant_id": target_tenant_id,
        "project_id": target_project_id,
        "lead_id": target_lead_id,
        "assigned_sales_exec_id": target_exec_id,
        "buyer_name": booking_in.buyer_name or "Valued Buyer",
        "buyer_phone": booking_in.buyer_phone or "+91 98765 43210",
        "buyer_email": booking_in.buyer_email or "",
        "visit_date": booking_in.visit_date or "2026-08-15",
        "visit_time": booking_in.visit_time or "03:00 PM",
        "visitors_count": int(booking_in.visitors_count or 1),
        "preferred_config": booking_in.preferred_config or "3 BHK",
        "notes": booking_in.notes or "",
        "status": "Confirmed"
    }

    inserted = await insert_supabase_row("site_visit_bookings", payload)
    return inserted or payload


class SiteVisitUpdate(BaseModel):
    buyer_name: Optional[str] = Field(None, alias="buyerName")
    buyer_phone: Optional[str] = Field(None, alias="buyerPhone")
    buyer_email: Optional[str] = Field(None, alias="buyerEmail")
    project_id: Optional[str] = Field(None, alias="projectId")
    visit_date: Optional[str] = Field(None, alias="visitDate")
    visit_time: Optional[str] = Field(None, alias="visitTime")
    visitors_count: Optional[int] = Field(None, alias="visitorsCount")
    preferred_config: Optional[str] = Field(None, alias="preferredConfig")
    assigned_sales_exec_id: Optional[str] = Field(None, alias="assignedSalesExecId")
    assigned_sales_exec: Optional[str] = Field(None, alias="assignedSalesExec")
    notes: Optional[str] = Field(None, alias="notes")
    status: Optional[str] = None

    @field_validator("buyer_phone")
    @classmethod
    def check_update_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return normalize_and_validate_phone(v, required=False, field_name="Buyer phone number")

    @field_validator("buyer_email")
    @classmethod
    def check_update_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return normalize_and_validate_email(v, required=False, field_name="Buyer email")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True


@router.put("/{booking_id}")
@router.patch("/{booking_id}")
async def update_site_visit(
    booking_id: str,
    booking_update: SiteVisitUpdate,
    db: AsyncSession = Depends(get_db)
):
    from app.core.supabase_rest import update_supabase_row, fetch_supabase_table, ensure_valid_tenant_id
    from datetime import datetime, timezone

    existing = await fetch_supabase_table("site_visit_bookings", extra_params={"id": f"eq.{booking_id}"})
    if not existing:
        raise HTTPException(status_code=404, detail="Site visit booking not found")

    booking_row = existing[0]
    target_tenant_id = booking_row.get("tenant_id") or await ensure_valid_tenant_id()

    update_payload: dict = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if booking_update.buyer_name is not None:
        update_payload["buyer_name"] = booking_update.buyer_name
    if booking_update.buyer_phone is not None:
        update_payload["buyer_phone"] = booking_update.buyer_phone
    if booking_update.buyer_email is not None:
        update_payload["buyer_email"] = booking_update.buyer_email
    if booking_update.project_id is not None:
        update_payload["project_id"] = await ensure_valid_project_id(target_tenant_id, booking_update.project_id)
    if booking_update.visit_date is not None:
        update_payload["visit_date"] = booking_update.visit_date
    if booking_update.visit_time is not None:
        update_payload["visit_time"] = booking_update.visit_time
    if booking_update.visitors_count is not None:
        update_payload["visitors_count"] = int(booking_update.visitors_count)
    if booking_update.preferred_config is not None:
        update_payload["preferred_config"] = booking_update.preferred_config
    if booking_update.notes is not None:
        update_payload["notes"] = booking_update.notes
    if booking_update.status is not None:
        update_payload["status"] = booking_update.status

    if booking_update.assigned_sales_exec_id or booking_update.assigned_sales_exec:
        target_exec_id = await ensure_valid_sales_exec_id(
            tenant_id=target_tenant_id,
            exec_id=booking_update.assigned_sales_exec_id,
            exec_name=booking_update.assigned_sales_exec
        )
        if target_exec_id:
            update_payload["assigned_sales_exec_id"] = target_exec_id

    updated = await update_supabase_row("site_visit_bookings", booking_id, update_payload)
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to persist site visit booking update to database.")

    lead_id = booking_row.get("lead_id")
    if lead_id:
        lead_update = {}
        if "visit_date" in update_payload or "visit_time" in update_payload:
            v_date = update_payload.get("visit_date", booking_row.get("visit_date"))
            v_time = update_payload.get("visit_time", booking_row.get("visit_time"))
            lead_update["visit_date"] = format_visit_datetime_iso(v_date, v_time)
        if "preferred_config" in update_payload:
            lead_update["preferred_config"] = update_payload["preferred_config"]
        if "assigned_sales_exec_id" in update_payload:
            lead_update["assigned_sales_exec_id"] = update_payload["assigned_sales_exec_id"]

        if lead_update:
            await update_supabase_row("leads", lead_id, lead_update)

    logger.info("[BOOKING STEP] updated booking_id=%s keys=%s", booking_id, list(update_payload.keys()))
    return updated


@router.patch("/{booking_id}/assign-exec")
async def assign_sales_exec(
    booking_id: str,
    body: AssignExecSchema,
    db: AsyncSession = Depends(get_db)
):
    from app.core.supabase_rest import update_supabase_row, fetch_supabase_table, ensure_valid_tenant_id
    from datetime import datetime, timezone

    existing = await fetch_supabase_table("site_visit_bookings", extra_params={"id": f"eq.{booking_id}"})
    if not existing:
        raise HTTPException(status_code=404, detail="Site visit booking not found")

    booking_row = existing[0]
    target_tenant_id = booking_row.get("tenant_id") or await ensure_valid_tenant_id()
    resolved_exec_id = await ensure_valid_sales_exec_id(
        tenant_id=target_tenant_id,
        exec_id=body.exec_id,
        exec_name=body.exec_name,
    )
    if not resolved_exec_id:
        raise HTTPException(status_code=400, detail="Could not resolve a valid sales executive user ID.")

    res = await update_supabase_row("site_visit_bookings", booking_id, {
        "assigned_sales_exec_id": resolved_exec_id,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    if not res:
        raise HTTPException(status_code=500, detail="Failed to persist executive assignment to database.")

    if booking_row.get("lead_id"):
        await update_supabase_row("leads", booking_row["lead_id"], {
            "assigned_sales_exec_id": resolved_exec_id
        })

    logger.info("[BOOKING STEP] assign_exec booking_id=%s exec_id=%s", booking_id, resolved_exec_id)
    return res


@router.patch("/{booking_id}/reschedule")
async def reschedule_site_visit(
    booking_id: str,
    body: RescheduleSchema,
    db: AsyncSession = Depends(get_db)
):
    from app.core.supabase_rest import update_supabase_row, fetch_supabase_table
    from datetime import datetime, timezone

    existing = await fetch_supabase_table("site_visit_bookings", extra_params={"id": f"eq.{booking_id}"})
    if not existing:
        raise HTTPException(status_code=404, detail="Site visit booking not found")

    booking_row = existing[0]
    res = await update_supabase_row("site_visit_bookings", booking_id, {
        "visit_date": body.new_date,
        "visit_time": body.new_time,
        "status": "Rescheduled",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    if not res:
        raise HTTPException(status_code=500, detail="Failed to persist reschedule update to database.")

    if booking_row.get("lead_id"):
        await update_supabase_row("leads", booking_row["lead_id"], {
            "visit_date": format_visit_datetime_iso(body.new_date, body.new_time),
            "status": "Site Visit Booked",
        })

    logger.info("[BOOKING STEP] rescheduled booking_id=%s date=%s time=%s", booking_id, body.new_date, body.new_time)
    return res


@router.patch("/{booking_id}/cancel")
async def cancel_site_visit(
    booking_id: str,
    body: CancelSchema,
    db: AsyncSession = Depends(get_db)
):
    from app.core.supabase_rest import update_supabase_row, fetch_supabase_table
    from datetime import datetime, timezone

    existing = await fetch_supabase_table("site_visit_bookings", extra_params={"id": f"eq.{booking_id}"})
    if not existing:
        raise HTTPException(status_code=404, detail="Site visit booking not found")

    booking_row = existing[0]
    existing_notes = str(booking_row.get("notes") or "").strip()
    reason_text = str(body.reason or "Cancelled by User").strip()
    next_notes = f"{existing_notes}\n[Cancelled]: {reason_text}".strip() if reason_text else existing_notes

    res = await update_supabase_row("site_visit_bookings", booking_id, {
        "status": "Cancelled",
        "notes": next_notes,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    if not res:
        raise HTTPException(status_code=500, detail="Failed to persist booking cancellation to database.")

    logger.info("[BOOKING STEP] cancelled booking_id=%s reason=%s", booking_id, reason_text)
    return res


@router.delete("/{booking_id}")
async def delete_site_visit(booking_id: str):
    from app.core.supabase_rest import delete_supabase_row, fetch_supabase_table

    existing = await fetch_supabase_table("site_visit_bookings", extra_params={"id": f"eq.{booking_id}"})
    if not existing:
        raise HTTPException(status_code=404, detail="Site visit booking not found")

    deleted = await delete_supabase_row("site_visit_bookings", booking_id)
    if not deleted:
        raise HTTPException(status_code=500, detail="Failed to delete site visit booking from database.")

    logger.info("[BOOKING STEP] deleted booking_id=%s", booking_id)
    return {"status": "success", "id": booking_id, "message": "Site visit booking deleted"}



