import asyncio
import csv
import io
import json
import logging
import re
import uuid
from datetime import datetime

logger = logging.getLogger(__name__)
from typing import List, Optional, Dict, Any, Tuple
from fastapi import APIRouter, Depends, Query, HTTPException, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel
from app.db.session import get_db
from app.models.models import Lead, User
from app.core.deps import get_optional_current_user
from app.core.supabase_rest import (
    fetch_supabase_table,
    insert_supabase_row,
    insert_supabase_rows_bulk,
    update_supabase_row,
    update_supabase_rows_filter,
    delete_supabase_row,
    ensure_valid_tenant_id,
    ensure_valid_project_id,
)
from app.api.v1.endpoints.site_visits import (
    ensure_valid_sales_exec_id,
    format_visit_datetime_iso
)

router = APIRouter()

from pydantic import BaseModel, Field, field_validator
from app.core.validators import normalize_and_validate_email, normalize_and_validate_phone

class LeadStatusUpdate(BaseModel):
    status: str

class LeadAssignExecUpdate(BaseModel):
    assigned_sales_exec_id: str = Field(..., alias="assignedSalesExecId")
    assigned_sales_exec_name: Optional[str] = Field(None, alias="assignedSalesExecName")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True

class LeadFullInput(BaseModel):
    name: str
    phone: str
    email: Optional[str] = None
    project_id: Optional[str] = Field(None, alias="projectId")
    project_name: Optional[str] = Field(None, alias="projectName")
    budget: Optional[str] = None
    budget_range_str: Optional[str] = Field(None, alias="budgetRangeStr")
    preferred_config: Optional[str] = Field(None, alias="preferredConfig")
    lead_score: Optional[str] = Field("WARM", alias="leadScore")
    source: Optional[str] = "Walk-in / Office"
    status: Optional[str] = "New"
    score_reason: Optional[str] = Field(None, alias="scoreReason")
    conversation_summary: Optional[str] = Field(None, alias="conversationSummary")
    assigned_sales_exec_id: Optional[str] = Field(None, alias="assignedSalesExecId")
    assigned_sales_exec_name: Optional[str] = Field(None, alias="assignedSalesExecName")
    visit_date: Optional[str] = Field(None, alias="visitDate")
    visit_time: Optional[str] = Field(None, alias="visitTime")
    notes: Optional[str] = None

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: str) -> str:
        res = normalize_and_validate_phone(v, required=True, field_name="Lead phone number")
        return res or v

    @field_validator("email")
    @classmethod
    def check_email(cls, v: Optional[str]) -> Optional[str]:
        return normalize_and_validate_email(v, required=False, field_name="Lead email")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True

class LeadFullUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    project_id: Optional[str] = Field(None, alias="projectId")
    project_name: Optional[str] = Field(None, alias="projectName")
    budget: Optional[str] = None
    budget_range_str: Optional[str] = Field(None, alias="budgetRangeStr")
    preferred_config: Optional[str] = Field(None, alias="preferredConfig")
    lead_score: Optional[str] = Field(None, alias="leadScore")
    source: Optional[str] = None
    status: Optional[str] = None
    score_reason: Optional[str] = Field(None, alias="scoreReason")
    conversation_summary: Optional[str] = Field(None, alias="conversationSummary")
    assigned_sales_exec_id: Optional[str] = Field(None, alias="assignedSalesExecId")
    assigned_sales_exec_name: Optional[str] = Field(None, alias="assignedSalesExecName")
    visit_date: Optional[str] = Field(None, alias="visitDate")
    visit_time: Optional[str] = Field(None, alias="visitTime")
    notes: Optional[str] = None

    @field_validator("phone")
    @classmethod
    def check_phone_update(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return normalize_and_validate_phone(v, required=True, field_name="Lead phone number")

    @field_validator("email")
    @classmethod
    def check_email_update(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return normalize_and_validate_email(v, required=False, field_name="Lead email")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True

def _parse_budget_to_lakhs(budget_str: Optional[str], fallback: float = 100.0) -> float:
    text = str(budget_str or "").strip()
    if not text:
        return fallback
    nums = re.findall(r"[\d]+(?:\.\d+)?", text.replace(",", ""))
    if not nums:
        return fallback
    val = float(nums[0])
    lower = text.lower()
    if "cr" in lower or "crore" in lower:
        return round(val * 100.0, 2)
    return round(val, 2)


def _format_lakhs_display(lakhs: float) -> str:
    if lakhs >= 100:
        return f"₹{lakhs / 100.0:.2f} Cr"
    return f"₹{lakhs:.2f} L"


class LeadQuoteCreate(BaseModel):
    project_id: Optional[str] = Field(None, alias="projectId")
    unit_id: Optional[str] = Field(None, alias="unitId")
    unit_number: Optional[str] = Field(None, alias="unitNumber")
    config: Optional[str] = None
    quoted_price_lakhs: float = Field(..., alias="quotedPriceLakhs")
    discount_lakhs: float = Field(0.0, alias="discountLakhs")
    token_amount_lakhs: float = Field(0.0, alias="tokenAmountLakhs")
    payment_plan: Optional[str] = Field("10:80:10 Standard Milestone Plan", alias="paymentPlan")
    valid_until: Optional[str] = Field(None, alias="validUntil")
    notes: Optional[str] = None
    reserve_unit: bool = Field(False, alias="reserveUnit")
    next_status: Optional[str] = Field(None, alias="nextStatus")
    created_by: Optional[str] = Field("Builder Sales Desk", alias="createdBy")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True


class LeadConvertBuyerInput(BaseModel):
    deal_value_lakhs: Optional[float] = Field(None, alias="dealValueLakhs")
    unit_id: Optional[str] = Field(None, alias="unitId")
    unit_number: Optional[str] = Field(None, alias="unitNumber")
    token_amount_lakhs: float = Field(0.0, alias="tokenAmountLakhs")
    payment_mode: Optional[str] = Field("Bank Transfer / Cheque", alias="paymentMode")
    closing_notes: Optional[str] = Field(None, alias="closingNotes")
    mark_unit_sold: bool = Field(True, alias="markUnitSold")
    converted_by: Optional[str] = Field("Builder Admin", alias="convertedBy")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True


def _extract_quote_metadata(event_row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    desc = str(event_row.get("description") or "")
    match = re.search(r"<!--QUOTE_DATA:(.*?)-->", desc)
    if not match:
        return None
    try:
        meta = json.loads(match.group(1))
        if isinstance(meta, dict):
            return {
                "id": str(event_row.get("id") or meta.get("id") or uuid.uuid4()),
                "leadId": str(event_row.get("lead_id") or meta.get("leadId") or ""),
                "createdAt": event_row.get("created_at") or meta.get("createdAt") or datetime.utcnow().isoformat(),
                **meta,
            }
    except Exception:
        return None
    return None


def _to_db_lead_status(stage: str) -> str:
    """Map UI stage (including 'Quote Sent') onto Supabase leads_status_check values."""
    if stage == "Quote Sent":
        return "Negotiation"
    if stage in ("New", "Contacted", "Site Visit Booked", "Negotiation", "Closed Won", "Lost"):
        return stage
    return "New"


def _resolve_effective_status(db_status: Optional[str], events: List[Dict[str, Any]]) -> str:
    """Recover 'Quote Sent' vs 'Negotiation' from lead_timeline_events when DB stores 'Negotiation'."""
    st = db_status or "New"
    if st != "Negotiation":
        return st
    sorted_evs = sorted(events, key=lambda x: str(x.get("created_at") or ""), reverse=True)
    for ev in sorted_evs:
        desc = str(ev.get("description") or "")
        m_stage = re.search(r"<!--STAGE_DATA:(.*?)-->", desc)
        if m_stage:
            try:
                stage_val = json.loads(m_stage.group(1)).get("stage")
                if stage_val in ("Quote Sent", "Negotiation"):
                    return stage_val
            except Exception:
                pass
        m_quote = re.search(r"<!--QUOTE_DATA:(.*?)-->", desc)
        if m_quote:
            try:
                q_meta = json.loads(m_quote.group(1))
                q_stage = q_meta.get("stage") or q_meta.get("nextStatus")
                if q_stage in ("Quote Sent", "Negotiation"):
                    return q_stage
                return "Quote Sent" if q_meta.get("status") == "Sent" else "Negotiation"
            except Exception:
                return "Quote Sent"
    return st


@router.get("/quotes", response_model=Dict[str, Any])
async def list_lead_quotes(
    tenant_id: Optional[str] = Query(None)
):
    """Fetch all quotes and conversion timeline milestones persisted for a tenant's leads."""
    if not tenant_id or not str(tenant_id).strip():
        return {"quotes": [], "timelineByLead": {}}
    clean_tenant_id = str(tenant_id).strip()
    leads_rows = await fetch_supabase_table("leads", clean_tenant_id, select_cols="id")
    if not leads_rows:
        return {"quotes": [], "timelineByLead": {}}

    lead_ids = [str(l["id"]) for l in leads_rows if l.get("id")]
    if not lead_ids:
        return {"quotes": [], "timelineByLead": {}}

    in_clause = f"in.({','.join(lead_ids)})"
    events = await fetch_supabase_table(
        "lead_timeline_events",
        tenant_id=None,
        extra_params={"lead_id": in_clause, "order": "created_at.desc"},
    )

    quotes: List[Dict[str, Any]] = []
    timeline_by_lead: Dict[str, List[Dict[str, Any]]] = {}
    quote_shares_by_lead: Dict[str, List[Dict[str, Any]]] = {}
    for ev in (events or []):
        lid = str(ev.get("lead_id") or "")
        raw_desc = str(ev.get("description") or "")
        clean_desc = re.sub(r"\s*<!--(?:QUOTE_DATA|CONVERSION_DATA|STAGE_DATA|QUOTE_SHARED):.*?-->", "", raw_desc).strip()
        ev_type = ev.get("event_type") or "status_change"
        if "<!--QUOTE_DATA:" in raw_desc:
            ev_type = "quote_created"
        elif "<!--CONVERSION_DATA:" in raw_desc:
            ev_type = "buyer_converted"

        timeline_by_lead.setdefault(lid, []).append({
            "id": str(ev.get("id") or uuid.uuid4()),
            "title": ev.get("title") or "Pipeline Update",
            "description": clean_desc,
            "timestamp": ev.get("created_at") or "",
            "type": ev_type,
        })
        if "<!--QUOTE_DATA:" in raw_desc:
            parsed = _extract_quote_metadata(ev)
            if parsed:
                quotes.append(parsed)
        elif "<!--SHARE_DATA:" in raw_desc:
            m_sh = re.search(r"<!--SHARE_DATA:(.*?)-->", raw_desc)
            if m_sh:
                try:
                    sh_meta = json.loads(m_sh.group(1))
                    qid = sh_meta.get("quoteId") or sh_meta.get("quoteRef")
                    for q_obj in quotes:
                        if q_obj.get("id") == qid or q_obj.get("quoteRef") == qid:
                            q_obj["sharedCount"] = int(q_obj.get("sharedCount") or 0) + 1
                            q_obj["lastSharedChannel"] = sh_meta.get("channel") or "WhatsApp"
                            q_obj["lastSharedAt"] = ev.get("created_at") or sh_meta.get("sharedAt")
                except Exception:
                    pass
        m_share = re.search(r"<!--QUOTE_SHARED:(.*?)-->", raw_desc)
        if m_share:
            try:
                share_meta = json.loads(m_share.group(1))
                quote_shares_by_lead.setdefault(lid, []).append({
                    "id": str(ev.get("id") or ""),
                    "createdAt": ev.get("created_at") or "",
                    **share_meta,
                })
            except Exception:
                pass

    return {"quotes": quotes, "timelineByLead": timeline_by_lead, "quoteSharesByLead": quote_shares_by_lead}


@router.get("/", response_model=List[Dict[str, Any]])
@router.get("", response_model=List[Dict[str, Any]], include_in_schema=False)
async def list_leads(
    tenant_id: Optional[str] = Query(None)
):
    if not tenant_id or not str(tenant_id).strip():
        logger.info("[LEAD STEP] list_leads skipped: missing tenant_id")
        return []
    clean_tenant_id = str(tenant_id).strip()
    logger.info("[LEAD STEP] list_leads tenant_id=%s", clean_tenant_id)
    rows = await fetch_supabase_table("leads", clean_tenant_id)
    if rows:
        lead_ids = [str(r["id"]) for r in rows if r.get("id")]
        if lead_ids:
            evs = await fetch_supabase_table(
                "lead_timeline_events",
                tenant_id=None,
                extra_params={"lead_id": f"in.({','.join(lead_ids)})", "order": "created_at.desc"},
            ) or []
            evs_by_lead: Dict[str, List[Dict[str, Any]]] = {}
            for ev in evs:
                evs_by_lead.setdefault(str(ev.get("lead_id") or ""), []).append(ev)
            for r in rows:
                r["status"] = _resolve_effective_status(r.get("status"), evs_by_lead.get(str(r.get("id") or ""), []))
    logger.info("[LEAD STEP] list_leads returned %d rows for tenant_id=%s", len(rows or []), clean_tenant_id)
    return rows if rows else []

@router.post("/", response_model=Dict[str, Any])
@router.post("", response_model=Dict[str, Any], include_in_schema=False)
async def create_lead(
    lead_in: LeadFullInput,
    tenant_id: Optional[str] = Query(None),
    current_user: User | None = Depends(get_optional_current_user)
):
    from app.api.v1.endpoints.site_visits import ensure_valid_project_id

    target_tenant_id = await ensure_valid_tenant_id(
        tenant_id or (str(current_user.tenant_id) if current_user else None)
    )
    
    # Ensure valid project_id UUID in DB
    target_project_id = await ensure_valid_project_id(target_tenant_id, lead_in.project_id)

    # Always resolve / auto-assign an executive
    exec_id = await ensure_valid_sales_exec_id(
        target_tenant_id,
        lead_in.assigned_sales_exec_id,
        lead_in.assigned_sales_exec_name
    )

    iso_visit = format_visit_datetime_iso(lead_in.visit_date, lead_in.visit_time) if lead_in.visit_date else None

    budget_str = lead_in.budget or lead_in.budget_range_str or "₹1.20 Crore"
    budget_lakhs = _parse_budget_to_lakhs(budget_str, fallback=120.0)

    new_id = str(uuid.uuid4())
    requested_status = lead_in.status or "New"
    payload = {
        "id": new_id,
        "tenant_id": target_tenant_id,
        "name": lead_in.name,
        "phone": lead_in.phone,
        "email": lead_in.email or f"{lead_in.name.lower().replace(' ', '.')}@lead.com",
        "project_id": target_project_id,
        "budget_range_str": budget_str,
        "budget_lakhs": budget_lakhs,
        "preferred_config": lead_in.preferred_config or "3 BHK",
        "lead_score": lead_in.lead_score or "WARM",
        "score_reason": lead_in.score_reason or "Inquired via PropSales Workspace",
        "source": lead_in.source or "Walk-in / Office",
        "status": _to_db_lead_status(requested_status),
        "conversation_summary": lead_in.conversation_summary or lead_in.notes or "Manual inquiry entry",
        "assigned_sales_exec_id": exec_id,
        "visit_date": iso_visit
    }

    inserted = await insert_supabase_row("leads", payload)
    if requested_status == "Quote Sent":
        await insert_supabase_row("lead_timeline_events", {
            "id": str(uuid.uuid4()),
            "lead_id": (inserted or payload)["id"],
            "title": "Stage Set to Quote Sent",
            "description": f"Lead placed at stage: Quote Sent <!--STAGE_DATA:{json.dumps({'stage': 'Quote Sent'})}-->",
            "event_type": "status_change",
        })
    res_row = inserted or payload
    res_row["status"] = requested_status
    return res_row

@router.put("/{lead_id}", response_model=Dict[str, Any])
@router.patch("/{lead_id}", response_model=Dict[str, Any])
async def update_lead(
    lead_id: str,
    lead_in: LeadFullUpdate,
    tenant_id: Optional[str] = Query(None),
    current_user: User | None = Depends(get_optional_current_user)
):
    from app.api.v1.endpoints.site_visits import ensure_valid_project_id

    target_tenant_id = await ensure_valid_tenant_id(
        tenant_id or (str(current_user.tenant_id) if current_user else None)
    )

    update_payload: Dict[str, Any] = {}
    
    if lead_in.name is not None:
        update_payload["name"] = lead_in.name
    if lead_in.phone is not None:
        update_payload["phone"] = lead_in.phone
    if lead_in.email is not None:
        update_payload["email"] = lead_in.email
    if lead_in.project_id is not None and str(lead_in.project_id).strip():
        update_payload["project_id"] = await ensure_valid_project_id(target_tenant_id, lead_in.project_id)
    if lead_in.budget is not None or lead_in.budget_range_str is not None:
        b_str = lead_in.budget or lead_in.budget_range_str
        update_payload["budget_range_str"] = b_str
        update_payload["budget_lakhs"] = _parse_budget_to_lakhs(b_str, fallback=120.0)
    if lead_in.preferred_config is not None:
        update_payload["preferred_config"] = lead_in.preferred_config
    if lead_in.lead_score is not None:
        update_payload["lead_score"] = lead_in.lead_score
    if lead_in.source is not None:
        update_payload["source"] = lead_in.source
    requested_update_status = lead_in.status
    if lead_in.status is not None:
        update_payload["status"] = _to_db_lead_status(lead_in.status)
    if lead_in.score_reason is not None:
        update_payload["score_reason"] = lead_in.score_reason
    if lead_in.conversation_summary is not None:
        update_payload["conversation_summary"] = lead_in.conversation_summary

    if lead_in.assigned_sales_exec_id is not None:
        raw_eid = str(lead_in.assigned_sales_exec_id).strip()
        if not raw_eid:
            update_payload["assigned_sales_exec_id"] = None
        else:
            exec_id = await ensure_valid_sales_exec_id(
                target_tenant_id,
                raw_eid,
                lead_in.assigned_sales_exec_name
            )
            if exec_id:
                update_payload["assigned_sales_exec_id"] = exec_id
    elif lead_in.assigned_sales_exec_name:
        exec_id = await ensure_valid_sales_exec_id(target_tenant_id, None, lead_in.assigned_sales_exec_name)
        if exec_id:
            update_payload["assigned_sales_exec_id"] = exec_id

    if lead_in.visit_date is not None:
        iso_visit = format_visit_datetime_iso(lead_in.visit_date, lead_in.visit_time) if str(lead_in.visit_date).strip() else None
        update_payload["visit_date"] = iso_visit

    logger.info("[LEAD STEP] update_lead id=%s keys=%s", lead_id, list(update_payload.keys()))
    updated = await update_supabase_row("leads", lead_id, update_payload)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Lead {lead_id} could not be updated in database.")
    if requested_update_status in ("Quote Sent", "Negotiation"):
        await insert_supabase_row("lead_timeline_events", {
            "id": str(uuid.uuid4()),
            "lead_id": lead_id,
            "title": f"Stage Updated to {requested_update_status}",
            "description": f"Lead moved to {requested_update_status} <!--STAGE_DATA:{json.dumps({'stage': requested_update_status})}-->",
            "event_type": "status_change",
        })
        updated["status"] = requested_update_status
    return updated


@router.delete("/{lead_id}")
async def delete_lead(
    lead_id: str,
    db: AsyncSession = Depends(get_db)
):
    logger.info("[LEAD STEP] delete_lead id=%s", lead_id)
    # Clear FK links from site_visit_bookings before deleting lead row
    await update_supabase_rows_filter(
        "site_visit_bookings",
        {"lead_id": f"eq.{lead_id}"},
        {"lead_id": None},
    )
    deleted = await delete_supabase_row("leads", lead_id)
    try:
        result = await asyncio.wait_for(db.execute(select(Lead).where(Lead.id == lead_id)), timeout=1.5)
        lead_obj = result.scalars().first()
        if lead_obj:
            await db.delete(lead_obj)
            await db.commit()
    except BaseException:
        pass
    if not deleted:
        raise HTTPException(status_code=500, detail=f"Failed to delete lead {lead_id} from database.")
    logger.info("[LEAD STEP] delete_lead complete id=%s", lead_id)
    return {"status": "success", "id": lead_id, "message": "Lead deleted successfully"}

@router.patch("/{lead_id}/status")
async def update_lead_status(
    lead_id: str,
    status_in: LeadStatusUpdate,
    db: AsyncSession = Depends(get_db)
):
    db_status = _to_db_lead_status(status_in.status)
    update_data = {"status": db_status}
    await update_supabase_row("leads", lead_id, update_data)
    await insert_supabase_row("lead_timeline_events", {
        "id": str(uuid.uuid4()),
        "lead_id": lead_id,
        "title": f"Stage Updated to {status_in.status}",
        "description": f"Lead moved to pipeline stage: {status_in.status} <!--STAGE_DATA:{json.dumps({'stage': status_in.status})}-->",
        "event_type": "status_change",
    })
    try:
        result = await asyncio.wait_for(db.execute(select(Lead).where(Lead.id == lead_id)), timeout=1.5)
        lead = result.scalars().first()
        if lead:
            lead.status = db_status
            await db.commit()
    except BaseException:
        pass
    return {"id": lead_id, "status": status_in.status, "message": "Lead status updated"}


@router.post("/{lead_id}/quote", response_model=Dict[str, Any])
async def create_lead_quote(
    lead_id: str,
    quote_in: LeadQuoteCreate,
    tenant_id: Optional[str] = Query(None),
    current_user: User | None = Depends(get_optional_current_user),
):
    """Create & persist an official buyer Quote for a lead and advance its pipeline stage."""
    if quote_in.quoted_price_lakhs <= 0:
        raise HTTPException(status_code=400, detail="Quoted price must be greater than zero.")
    if quote_in.discount_lakhs < 0:
        raise HTTPException(status_code=400, detail="Discount cannot be negative.")

    final_lakhs = round(max(0.0, quote_in.quoted_price_lakhs - quote_in.discount_lakhs), 2)
    quote_ref = f"QT-{datetime.utcnow().strftime('%y%m')}-{uuid.uuid4().hex[:4].upper()}"
    event_id = str(uuid.uuid4())
    created_at = datetime.utcnow().isoformat()

    quote_meta = {
        "id": event_id,
        "leadId": lead_id,
        "projectId": quote_in.project_id or "",
        "quoteRef": quote_ref,
        "unitId": quote_in.unit_id or "",
        "unitNumber": quote_in.unit_number or "",
        "config": quote_in.config or "3 BHK",
        "quotedPriceLakhs": round(quote_in.quoted_price_lakhs, 2),
        "discountLakhs": round(quote_in.discount_lakhs, 2),
        "finalPriceLakhs": final_lakhs,
        "tokenAmountLakhs": round(quote_in.token_amount_lakhs or 0.0, 2),
        "paymentPlan": quote_in.payment_plan or "10:80:10 Standard Milestone Plan",
        "validUntil": quote_in.valid_until or "",
        "notes": quote_in.notes or "",
        "status": "Negotiating" if quote_in.next_status == "Negotiation" else "Sent",
        "createdBy": quote_in.created_by or (current_user.name if current_user else "Builder Sales Desk"),
        "createdAt": created_at,
    }

    unit_tag = f"Unit {quote_meta['unitNumber']} ({quote_meta['config']})" if quote_meta["unitNumber"] else quote_meta["config"]
    summary_line = (
        f"Quote {quote_ref} issued for {unit_tag}: Quoted {_format_lakhs_display(quote_meta['quotedPriceLakhs'])}, "
        f"Discount {_format_lakhs_display(quote_meta['discountLakhs'])}, Net {_format_lakhs_display(final_lakhs)}"
    )
    if quote_meta["validUntil"]:
        summary_line += f" • Valid until {quote_meta['validUntil']}"

    next_status = quote_in.next_status or "Quote Sent"
    quote_meta["stage"] = next_status
    event_row = {
        "id": event_id,
        "lead_id": lead_id,
        "title": f"Quote Issued ({quote_ref})",
        "description": f"{summary_line} <!--QUOTE_DATA:{json.dumps(quote_meta)}-->",
        "event_type": "status_change",
    }
    ev_saved = await insert_supabase_row("lead_timeline_events", event_row)
    if ev_saved is None:
        raise HTTPException(status_code=500, detail="Failed to persist quote record in timeline events.")

    lead_updates: Dict[str, Any] = {
        "status": _to_db_lead_status(next_status),
        "budget_lakhs": final_lakhs,
        "budget_range_str": _format_lakhs_display(final_lakhs),
    }
    if quote_in.config:
        lead_updates["preferred_config"] = quote_in.config
    if quote_in.project_id:
        target_tenant_id = await ensure_valid_tenant_id(tenant_id or (str(current_user.tenant_id) if current_user else None))
        lead_updates["project_id"] = await ensure_valid_project_id(target_tenant_id, quote_in.project_id)

    updated_lead = await update_supabase_row("leads", lead_id, lead_updates)
    resolved_lead = dict(updated_lead) if isinstance(updated_lead, dict) else {"id": lead_id, **lead_updates}
    resolved_lead["status"] = next_status

    unit_updated = False
    if quote_in.reserve_unit and quote_in.unit_id:
        flat_res = await update_supabase_row("flats", quote_in.unit_id, {"status": "Reserved"})
        unit_updated = flat_res is not None

    logger.info(
        "[LEAD QUOTE] lead_id=%s ref=%s quoted=%.2fL final=%.2fL status=%s",
        lead_id,
        quote_ref,
        quote_meta["quotedPriceLakhs"],
        final_lakhs,
        next_status,
    )
    return {
        "status": "success",
        "quote": quote_meta,
        "lead": resolved_lead,
        "unit_updated": unit_updated,
    }


@router.post("/{lead_id}/convert-buyer", response_model=Dict[str, Any])
async def convert_lead_to_buyer(
    lead_id: str,
    conv_in: LeadConvertBuyerInput,
):
    """Convert a lead/quote into a confirmed Buyer (Closed Won) and optionally mark unit Sold."""
    lead_updates: Dict[str, Any] = {"status": "Closed Won"}
    if conv_in.deal_value_lakhs is not None and conv_in.deal_value_lakhs > 0:
        lead_updates["budget_lakhs"] = round(conv_in.deal_value_lakhs, 2)
        lead_updates["budget_range_str"] = _format_lakhs_display(conv_in.deal_value_lakhs)

    updated_lead = await update_supabase_row("leads", lead_id, lead_updates)
    if updated_lead is None:
        raise HTTPException(status_code=404, detail=f"Lead {lead_id} not found.")

    deal_display = _format_lakhs_display(conv_in.deal_value_lakhs) if conv_in.deal_value_lakhs else (updated_lead.get("budget_range_str") or "Agreed Deal")
    unit_info = f" for Unit {conv_in.unit_number}" if conv_in.unit_number else ""
    conv_meta = {
        "unitId": conv_in.unit_id or "",
        "unitNumber": conv_in.unit_number or "",
        "dealValueLakhs": conv_in.deal_value_lakhs,
        "tokenAmountLakhs": conv_in.token_amount_lakhs,
        "paymentMode": conv_in.payment_mode,
        "convertedBy": conv_in.converted_by,
        "convertedAt": datetime.utcnow().isoformat(),
    }
    event_row = {
        "id": str(uuid.uuid4()),
        "lead_id": lead_id,
        "title": "Converted to Buyer (Closed Won)",
        "description": (
            f"Lead officially converted to Buyer{unit_info} at {deal_display}"
            f"{f' (Token: {_format_lakhs_display(conv_in.token_amount_lakhs)})' if conv_in.token_amount_lakhs else ''}. "
            f"{conv_in.closing_notes or ''} <!--CONVERSION_DATA:{json.dumps(conv_meta)}-->"
        ).strip(),
        "event_type": "status_change",
    }
    await insert_supabase_row("lead_timeline_events", event_row)

    unit_updated = False
    if conv_in.mark_unit_sold and conv_in.unit_id:
        flat_res = await update_supabase_row("flats", conv_in.unit_id, {"status": "Sold"})
        unit_updated = flat_res is not None

    logger.info(
        "[LEAD BUYER CONVERT] lead_id=%s deal_value=%s unit=%s unit_sold=%s",
        lead_id,
        deal_display,
        conv_in.unit_number,
        unit_updated,
    )
    return {
        "status": "success",
        "lead": updated_lead,
        "conversion": conv_meta,
        "unit_updated": unit_updated,
    }


@router.post("/{lead_id}/contacted", response_model=Dict[str, Any])
async def mark_lead_contacted(
    lead_id: str,
    payload: Dict[str, Any],
):
    """Mark a lead as Contacted and log outreach channel & call note in DB."""
    channel = str(payload.get("channel") or "Phone Call").strip()
    note = str(payload.get("note") or "").strip()
    actor = str(payload.get("contactedBy") or "Sales Team").strip()

    updated = await update_supabase_row("leads", lead_id, {"status": "Contacted"})
    ev_row = {
        "id": str(uuid.uuid4()),
        "lead_id": lead_id,
        "title": f"Contacted via {channel}",
        "description": (
            f"Lead contacted via {channel} by {actor}."
            f"{f' Note: {note}' if note else ''} "
            f"<!--CONTACT_DATA:{json.dumps({'channel': channel, 'actor': actor, 'contactedAt': datetime.utcnow().isoformat()})}-->"
        ).strip(),
        "event_type": "status_change",
    }
    await insert_supabase_row("lead_timeline_events", ev_row)
    return {"status": "success", "lead": updated or {"id": lead_id, "status": "Contacted"}}


@router.post("/{lead_id}/quote-shared", response_model=Dict[str, Any])
async def log_quote_shared(
    lead_id: str,
    payload: Dict[str, Any],
):
    """Persist a quote sharing event (WhatsApp / Email / Copy) in lead_timeline_events."""
    channel = str(payload.get("channel") or "WhatsApp").strip()
    quote_ref = str(payload.get("quoteRef") or "Quote").strip()
    quote_id = str(payload.get("quoteId") or quote_ref).strip()
    actor = str(payload.get("sharedBy") or "Sales Team").strip()
    shared_at = datetime.utcnow().isoformat()

    share_meta = {"quoteId": quote_id, "quoteRef": quote_ref, "channel": channel, "sharedBy": actor, "sharedAt": shared_at}
    ev_row = {
        "id": str(uuid.uuid4()),
        "lead_id": lead_id,
        "title": f"Quote Shared ({quote_ref})",
        "description": f"Shared {quote_ref} with buyer via {channel} ({actor}). <!--SHARE_DATA:{json.dumps(share_meta)}-->",
        "event_type": "status_change",
    }
    await insert_supabase_row("lead_timeline_events", ev_row)
    return {"status": "success", "share": share_meta}


class QuoteShareInput(BaseModel):
    quote_ref: str = Field(..., alias="quoteRef")
    channel: str = "WhatsApp"
    recipient: Optional[str] = None
    notes: Optional[str] = None

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True


@router.post("/{lead_id}/quote-shared", response_model=Dict[str, Any])
async def log_quote_shared(lead_id: str, share_in: QuoteShareInput):
    """Persist a Quote Shared event (WhatsApp, Email, Copy, PDF) to lead_timeline_events."""
    share_meta = {
        "quoteRef": share_in.quote_ref,
        "channel": share_in.channel,
        "recipient": share_in.recipient or "",
        "sharedAt": datetime.utcnow().isoformat(),
    }
    ev_row = {
        "id": str(uuid.uuid4()),
        "lead_id": lead_id,
        "title": f"Quote {share_in.quote_ref} Shared ({share_in.channel})",
        "description": (
            f"Shared quote {share_in.quote_ref} via {share_in.channel}"
            f"{f' to {share_in.recipient}' if share_in.recipient else ''}. "
            f"{share_in.notes or ''} <!--QUOTE_SHARED:{json.dumps(share_meta)}-->"
        ).strip(),
        "event_type": "status_change",
    }
    await insert_supabase_row("lead_timeline_events", ev_row)
    return {"status": "success", "share": share_meta}


class LeadContactedInput(BaseModel):
    channel: str = "Phone Call"
    summary: Optional[str] = "Initial buyer contact completed"

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True


@router.post("/{lead_id}/contacted", response_model=Dict[str, Any])
async def mark_lead_contacted(lead_id: str, contact_in: LeadContactedInput):
    """Move a lead to 'Contacted' and log outreach channel & summary in DB."""
    await update_supabase_row("leads", lead_id, {"status": "Contacted"})
    ev_row = {
        "id": str(uuid.uuid4()),
        "lead_id": lead_id,
        "title": f"Contacted via {contact_in.channel}",
        "description": f"{contact_in.summary or 'Buyer outreach completed'} <!--STAGE_DATA:{json.dumps({'stage': 'Contacted'})}-->",
        "event_type": "status_change",
    }
    await insert_supabase_row("lead_timeline_events", ev_row)
    return {"status": "success", "id": lead_id, "status_value": "Contacted"}

@router.patch("/{lead_id}/assign-exec")
async def assign_sales_exec_to_lead(
    lead_id: str,
    assign_in: LeadAssignExecUpdate,
    tenant_id: Optional[str] = Query(None),
    current_user: User | None = Depends(get_optional_current_user)
):
    target_tenant_id = await ensure_valid_tenant_id(
        tenant_id or (str(current_user.tenant_id) if current_user else None)
    )
    exec_id = await ensure_valid_sales_exec_id(
        target_tenant_id,
        assign_in.assigned_sales_exec_id,
        assign_in.assigned_sales_exec_name
    )
    update_data = {"assigned_sales_exec_id": exec_id}
    await update_supabase_row("leads", lead_id, update_data)
    return {"id": lead_id, "assigned_sales_exec_id": exec_id, "message": "Executive assigned successfully"}


MAX_BULK_LEADS_BYTES = 5 * 1024 * 1024

LEAD_TEMPLATE_HEADERS = [
    "Name",
    "Phone",
    "Email",
    "Preferred Config",
    "Budget",
    "Lead Score",
    "Source",
    "Status",
    "Timeline",
    "Project Name",
    "Notes",
]

LEAD_TEMPLATE_SAMPLE_ROWS = [
    ["Ananya Sharma", "9876543210", "ananya@example.com", "3 BHK", "₹1.25 Crore", "HOT", "Walk-in / Office", "New", "Immediate", "", "Looking for east-facing 3 BHK unit with parking."],
    ["Rohan Verma", "9812345678", "rohan@example.com", "2 BHK", "₹85 Lakhs", "WARM", "Channel Partner", "Contacted", "1-3 Months", "", "Requested floor plan brochure and payment schedule."],
    ["Meera Patel", "9988776655", "meera@example.com", "4 BHK Bungalow", "₹2.40 Crore", "HOT", "Direct Referral", "New", "Immediate", "", "Interested in weekend family site tour."],
]

LEAD_HEADER_ALIASES: Dict[str, Tuple[str, ...]] = {
    "name": ("name", "fullname", "buyername", "clientname", "leadname", "customername", "contactname"),
    "phone": ("phone", "phonenumber", "mobile", "mobilenumber", "contact", "contactnumber", "whatsapp", "tel"),
    "email": ("email", "emailaddress", "mail", "emailid"),
    "preferred_config": ("preferredconfig", "config", "configuration", "requirement", "unittype", "bhk", "layout"),
    "budget": ("budget", "budgetrange", "budgetrangestr", "pricerange", "price", "estimatedbudget"),
    "lead_score": ("leadscore", "score", "priority", "temperature", "intent"),
    "source": ("source", "leadsource", "channel", "origin"),
    "status": ("status", "pipelinestatus", "stage", "leadstatus"),
    "timeline": ("timeline", "purchasetimeline", "possessiontimeline", "timeframe"),
    "project_name": ("projectname", "project", "propertyname", "site"),
    "notes": ("notes", "conversationsummary", "summary", "comments", "remarks", "description"),
}


def _match_lead_header(norm_col: str) -> Optional[str]:
    if not norm_col:
        return None
    for field, aliases in LEAD_HEADER_ALIASES.items():
        if norm_col in aliases:
            return field
    for field, aliases in LEAD_HEADER_ALIASES.items():
        for alias in aliases:
            if len(alias) >= 4 and alias in norm_col:
                return field
    return None


def _normalize_bulk_phone_10(raw: Any) -> Optional[str]:
    text = str(raw or "").strip()
    if not text or re.search(r"[a-zA-Z]", text):
        return None
    digits = re.sub(r"\D", "", text)
    if text.startswith("+91") and len(digits) == 12:
        digits = digits[2:]
    elif len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10 or len(set(digits)) == 1:
        return None
    return digits


def _normalize_lead_score(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if "HOT" in s or "HIGH" in s:
        return "HOT"
    if "COLD" in s or "LOW" in s:
        return "COLD"
    return "WARM"


def _normalize_lead_status(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    if "quote" in s:
        return "Quote Sent"
    if "book" in s or "visit" in s:
        return "Site Visit Booked"
    if "negot" in s:
        return "Negotiation"
    if "won" in s or "closed" in s or "buyer" in s:
        return "Closed Won"
    if "lost" in s:
        return "Lost"
    if "contact" in s or "follow" in s:
        return "Contacted"
    return "New"


@router.get("/bulk-template")
async def download_bulk_leads_template(
    format: str = Query("xlsx", description="Template file format: xlsx or csv")
):
    """Download a ready-to-fill Excel (.xlsx) or CSV (.csv) template for bulk lead import."""
    fmt = (format or "xlsx").strip().lower()
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(LEAD_TEMPLATE_HEADERS)
        for row in LEAD_TEMPLATE_SAMPLE_ROWS:
            writer.writerow(row)
        csv_bytes = buf.getvalue().encode("utf-8-sig")
        return StreamingResponse(
            io.BytesIO(csv_bytes),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="leads_import_template.csv"'},
        )

    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Leads Import"
    ws.append(LEAD_TEMPLATE_HEADERS)

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(bold=True, color="00E5FF", size=11)
    for col_idx in range(1, len(LEAD_TEMPLATE_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row in LEAD_TEMPLATE_SAMPLE_ROWS:
        ws.append(row)

    col_widths = [20, 14, 24, 18, 16, 12, 18, 18, 14, 20, 34]
    for idx, width in enumerate(col_widths, start=1):
        col_letter = openpyxl.utils.get_column_letter(idx)
        ws.column_dimensions[col_letter].width = width

    ws.freeze_panes = "A2"

    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    wb.close()
    xlsx_buf.seek(0)

    return StreamingResponse(
        xlsx_buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="leads_import_template.xlsx"'},
    )


@router.post("/bulk-upload")
async def bulk_upload_leads(
    file: UploadFile = File(...),
    project_id: Optional[str] = Form(None),
    tenant_id: Optional[str] = Form(None),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """
    Bulk-import buyer leads from an Excel (.xlsx) or CSV (.csv) spreadsheet.
    Validates 10-digit phone numbers & emails, deduplicates against existing tenant leads,
    and performs batched upsert into Supabase with zero N+1 queries.
    """
    from app.api.v1.endpoints.flats import _read_spreadsheet_rows, _norm_header

    filename = file.filename or "leads.csv"
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(raw_bytes) > MAX_BULK_LEADS_BYTES:
        size_mb = len(raw_bytes) / (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"File '{filename}' ({size_mb:.2f} MB) exceeds the 5 MB upload limit."
        )

    raw_tenant = str(current_user.tenant_id) if current_user and getattr(current_user, "tenant_id", None) else tenant_id
    target_tenant_id = await ensure_valid_tenant_id(raw_tenant)
    default_project_id = await ensure_valid_project_id(target_tenant_id, project_id)

    rows = _read_spreadsheet_rows(raw_bytes, filename)
    non_empty_rows = [
        (idx + 1, row)
        for idx, row in enumerate(rows)
        if any(cell is not None and str(cell).strip() != "" for cell in row)
    ]
    if len(non_empty_rows) < 2:
        raise HTTPException(
            status_code=400,
            detail="Sheet must include a header row and at least 1 buyer lead row."
        )

    header_idx_in_list = 0
    col_map: Dict[int, str] = {}
    for list_i, (_, candidate_row) in enumerate(non_empty_rows[:5]):
        temp_map: Dict[int, str] = {}
        for col_i, cell in enumerate(candidate_row):
            matched = _match_lead_header(_norm_header(cell))
            if matched and matched not in temp_map.values():
                temp_map[col_i] = matched
        if "name" in temp_map.values() and "phone" in temp_map.values():
            header_idx_in_list = list_i
            col_map = temp_map
            break

    if not col_map or "name" not in col_map.values() or "phone" not in col_map.values():
        raise HTTPException(
            status_code=400,
            detail="Could not detect required 'Name' and 'Phone' columns in the uploaded sheet."
        )

    # Single-query fetch of existing leads and projects (no N+1 queries)
    existing_leads = await fetch_supabase_table(
        "leads",
        target_tenant_id,
        select_cols="id,phone,email"
    )
    phone_to_id: Dict[str, str] = {}
    email_to_id: Dict[str, str] = {}
    for ex in existing_leads or []:
        ex_id = str(ex.get("id") or "")
        if not ex_id:
            continue
        ex_phone = _normalize_bulk_phone_10(ex.get("phone"))
        if ex_phone:
            phone_to_id[ex_phone] = ex_id
        ex_email = str(ex.get("email") or "").strip().lower()
        if ex_email:
            email_to_id[ex_email] = ex_id

    project_rows = await fetch_supabase_table(
        "projects",
        target_tenant_id,
        select_cols="id,name"
    )
    project_name_to_id: Dict[str, str] = {
        str(p.get("name") or "").strip().lower(): str(p["id"])
        for p in (project_rows or [])
        if p.get("id") and p.get("name")
    }

    dedup_payloads: Dict[str, Dict[str, Any]] = {}
    errors: List[Dict[str, Any]] = []
    inserted_count = 0
    updated_count = 0
    skipped_count = 0

    for sheet_row_num, row in non_empty_rows[header_idx_in_list + 1:]:
        record: Dict[str, Any] = {}
        for col_i, field_name in col_map.items():
            record[field_name] = row[col_i] if col_i < len(row) else None

        lead_name = str(record.get("name") or "").strip()
        if not lead_name:
            skipped_count += 1
            if len(errors) < 50:
                errors.append({"row": sheet_row_num, "name": "", "reason": "Missing buyer name"})
            continue

        norm_phone = _normalize_bulk_phone_10(record.get("phone"))
        if not norm_phone:
            skipped_count += 1
            if len(errors) < 50:
                errors.append({"row": sheet_row_num, "name": lead_name, "reason": "Phone must be a valid 10-digit number"})
            continue

        raw_email = str(record.get("email") or "").strip()
        try:
            norm_email = normalize_and_validate_email(raw_email, required=False, field_name="Email")
        except ValueError as err:
            skipped_count += 1
            if len(errors) < 50:
                errors.append({"row": sheet_row_num, "name": lead_name, "reason": str(err)})
            continue

        proj_name_raw = str(record.get("project_name") or "").strip()
        resolved_proj_id = project_name_to_id.get(proj_name_raw.lower(), default_project_id)

        existing_id = phone_to_id.get(norm_phone) or (email_to_id.get(norm_email) if norm_email else None)
        is_update = existing_id is not None
        row_id = existing_id or str(uuid.uuid4())
        phone_to_id[norm_phone] = row_id
        if norm_email:
            email_to_id[norm_email] = row_id

        if norm_phone not in dedup_payloads:
            if is_update:
                updated_count += 1
            else:
                inserted_count += 1

        notes_str = str(record.get("notes") or "").strip()
        dedup_payloads[norm_phone] = {
            "id": row_id,
            "tenant_id": target_tenant_id,
            "project_id": resolved_proj_id,
            "name": lead_name,
            "phone": norm_phone,
            "email": norm_email or "",
            "budget_range_str": str(record.get("budget") or "").strip() or "₹1.00 Crore",
            "preferred_config": str(record.get("preferred_config") or "").strip() or "3 BHK",
            "lead_score": _normalize_lead_score(record.get("lead_score")),
            "score_reason": notes_str or "Imported via Excel/CSV bulk lead uploader.",
            "source": str(record.get("source") or "").strip() or "Walk-in / Office",
            "status": _normalize_lead_status(record.get("status")),
            "timeline": str(record.get("timeline") or "").strip() or "Immediate",
            "conversation_summary": notes_str or "Bulk imported buyer lead record.",
        }

    upsert_list = list(dedup_payloads.values())
    if not upsert_list:
        raise HTTPException(
            status_code=400,
            detail="No valid buyer lead rows found. Check Name, 10-digit Phone, and Email columns."
        )

    persisted_count = await insert_supabase_rows_bulk("leads", upsert_list, batch_size=100)
    logger.info(
        "[LEAD BULK] complete filename=%s total=%d inserted=%d updated=%d skipped=%d persisted=%d",
        filename,
        len(upsert_list),
        inserted_count,
        updated_count,
        skipped_count,
        persisted_count,
    )

    return {
        "status": "success",
        "filename": filename,
        "uploaded_count": len(upsert_list),
        "inserted_count": inserted_count,
        "updated_count": updated_count,
        "skipped_count": skipped_count,
        "persisted_count": persisted_count,
        "errors": errors,
        "leads": upsert_list,
    }



