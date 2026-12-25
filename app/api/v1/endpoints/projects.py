import asyncio
import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, HTTPException

logger = logging.getLogger(__name__)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.db.session import get_db
from app.models.models import Project, User
from app.schemas.schemas import ProjectCreate, ProjectResponse
from app.core.deps import get_optional_current_user

router = APIRouter()

@router.get("/", response_model=List[ProjectResponse])
@router.get("", response_model=List[ProjectResponse], include_in_schema=False)
async def list_projects(
    tenant_id: Optional[str] = Query(None)
):
    from app.core.supabase_rest import fetch_supabase_table
    if not tenant_id or not str(tenant_id).strip():
        logger.info("[PROJECT STEP] list_projects skipped: missing tenant_id")
        return []

    clean_tenant_id = str(tenant_id).strip()
    logger.info("[PROJECT STEP] list_projects tenant_id=%s", clean_tenant_id)
    rows = await fetch_supabase_table("projects", clean_tenant_id)
    logger.info("[PROJECT STEP] list_projects returned %d rows for tenant_id=%s", len(rows or []), clean_tenant_id)
    return rows if rows else []


@router.post("/", response_model=ProjectResponse)
@router.post("", response_model=ProjectResponse, include_in_schema=False)
async def create_project(
    project_in: ProjectCreate,
    tenant_id: Optional[str] = Query(None)
):
    from app.core.supabase_rest import insert_supabase_row, ensure_valid_tenant_id
    import re
    import uuid
    target_tenant_id = await ensure_valid_tenant_id(tenant_id)

    highlights: dict = dict(project_in.nearby_highlights or {})
    if project_in.property_type:
        highlights["propertyType"] = project_in.property_type
    if project_in.characteristics:
        highlights["characteristics"] = project_in.characteristics

    parsed_date = None
    if project_in.possession_date:
        raw_poss = str(project_in.possession_date).strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", raw_poss):
            parsed_date = raw_poss
        elif raw_poss:
            highlights["possessionLabel"] = raw_poss

    min_p = float(project_in.min_price_lakhs or 0.0)
    max_p = float(project_in.max_price_lakhs or 0.0)
    price_str = project_in.price_range_str or (f"₹{min_p:g}L - ₹{max_p:g}L" if (min_p > 0 or max_p > 0) else "")

    payload = {
        "id": str(uuid.uuid4()),
        "tenant_id": target_tenant_id,
        "name": project_in.name,
        "tagline": project_in.tagline or "",
        "location": project_in.location or "Prime Location",
        "city": project_in.city or "Metropolitan City",
        "rera_id": project_in.rera_id or f"RERA-{uuid.uuid4().hex[:8].upper()}",
        "status": project_in.status or "Under Construction",
        "total_units": int(project_in.total_units or 0),
        "available_units": int(project_in.available_units or 0),
        "price_range_str": price_str,
        "min_price_lakhs": min_p,
        "max_price_lakhs": max_p,
        "amenities": project_in.amenities or [],
        "nearby_highlights": highlights,
        "banks": project_in.banks or [],
        "gallery_images": project_in.gallery_images or [],
    }
    if parsed_date:
        payload["possession_date"] = parsed_date

    logger.info(
        "[PROJECT STEP] create_project tenant_id=%s name=%s property_type=%s",
        target_tenant_id,
        project_in.name,
        highlights.get("propertyType"),
    )
    inserted = await insert_supabase_row("projects", payload)
    logger.info("[PROJECT STEP] create_project complete id=%s", (inserted or payload).get("id"))
    return inserted or payload


@router.put("/{project_id}")
@router.patch("/{project_id}")
async def update_project(
    project_id: str,
    project_in: dict
):
    from app.core.supabase_rest import update_supabase_row
    import re

    alias_map = {
        "reraId": "rera_id",
        "priceRange": "price_range_str",
        "minPriceLakhs": "min_price_lakhs",
        "maxPriceLakhs": "max_price_lakhs",
        "totalUnits": "total_units",
        "availableUnits": "available_units",
        "possessionDate": "possession_date",
        "nearbyHighlights": "nearby_highlights",
        "galleryImages": "gallery_images",
    }
    allowed_cols = {
        "name", "tagline", "location", "city", "pincode", "rera_id", "status",
        "total_units", "available_units", "price_range_str", "min_price_lakhs",
        "max_price_lakhs", "possession_date", "amenities", "nearby_highlights", "banks", "gallery_images",
    }

    update_data: dict = {}
    for k, v in project_in.items():
        if v is None:
            continue
        col = alias_map.get(k, k)
        if col in allowed_cols:
            update_data[col] = v

    if "propertyType" in project_in or "characteristics" in project_in:
        nh = dict(update_data.get("nearby_highlights") or {})
        if project_in.get("propertyType") is not None:
            nh["propertyType"] = project_in["propertyType"]
        if project_in.get("characteristics") is not None:
            nh["characteristics"] = project_in["characteristics"]
        update_data["nearby_highlights"] = nh

    if "possession_date" in update_data:
        raw_poss = str(update_data["possession_date"]).strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", raw_poss):
            update_data.pop("possession_date", None)
            if raw_poss:
                nh = dict(update_data.get("nearby_highlights") or {})
                nh["possessionLabel"] = raw_poss
                update_data["nearby_highlights"] = nh

    logger.info("[PROJECT STEP] update_project id=%s keys=%s", project_id, list(update_data.keys()))
    res = await update_supabase_row("projects", project_id, update_data)
    if res is None:
        raise HTTPException(status_code=404, detail=f"Project {project_id} could not be updated in database.")
    logger.info("[PROJECT STEP] update_project complete id=%s", project_id)
    return {"status": "success", "message": f"Project {project_id} updated successfully", "project": res}


@router.delete("/{project_id}")
async def delete_project(
    project_id: str
):
    from app.core.supabase_rest import delete_supabase_row, update_supabase_rows_filter

    logger.info("[PROJECT STEP] delete_project id=%s", project_id)
    # Clean up or unlink all child foreign keys before deleting project
    await delete_supabase_row("flats", project_id, id_column="project_id")
    await delete_supabase_row("project_documents", project_id, id_column="project_id")
    await delete_supabase_row("site_visit_bookings", project_id, id_column="project_id")
    await update_supabase_rows_filter("leads", {"project_id": f"eq.{project_id}"}, {"project_id": None})

    success = await delete_supabase_row("projects", project_id)
    if not success:
        raise HTTPException(status_code=500, detail=f"Could not delete project {project_id} from database.")
    logger.info("[PROJECT STEP] delete_project complete id=%s", project_id)
    return {"status": "success", "message": f"Project {project_id} deleted successfully"}





