import logging
import uuid

logger = logging.getLogger(__name__)
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field
from app.db.session import get_db
from app.models.models import User
from app.core.deps import get_optional_current_user

router = APIRouter()

class NotificationCreateSchema(BaseModel):
    title: str
    message: str
    type: Optional[str] = "system_auth"
    target_id: Optional[str] = Field(None, alias="targetId")
    link_path: Optional[str] = Field(None, alias="linkPath")
    metadata_json: Optional[dict] = Field(default_factory=dict, alias="metadata")

    class Config:
        populate_by_name = True
        allow_population_by_field_name = True

class NotificationReadSchema(BaseModel):
    read: Optional[bool] = True

@router.get("/")
async def list_notifications(
    tenant_id: Optional[str] = Query(None),
    unread_only: Optional[bool] = Query(False)
):
    from app.core.supabase_rest import fetch_supabase_table
    if not tenant_id or not str(tenant_id).strip():
        logger.info("[NOTIF STEP] list_notifications skipped: missing tenant_id")
        return []
    target_tenant_id = str(tenant_id).strip()
    logger.info("[NOTIF STEP] list_notifications tenant_id=%s unread_only=%s", target_tenant_id, unread_only)
    
    extra_params = {}
    if unread_only:
        extra_params["read"] = "eq.false"

    rows = await fetch_supabase_table("notifications", target_tenant_id, extra_params=extra_params)

    # Sort descending by created_at
    sorted_rows = sorted(
        rows or [],
        key=lambda x: x.get("created_at") or "",
        reverse=True
    )
    logger.info("[NOTIF STEP] list_notifications returned %d rows", len(sorted_rows))
    return sorted_rows

@router.post("/")
async def create_notification(
    notif_in: NotificationCreateSchema,
    tenant_id: Optional[str] = Query(None),
    current_user: User | None = Depends(get_optional_current_user)
):
    from app.core.supabase_rest import insert_supabase_row, ensure_valid_tenant_id
    target_tenant_id = await ensure_valid_tenant_id(tenant_id or (str(current_user.tenant_id) if current_user else None))

    notif_id = str(uuid.uuid4())
    payload = {
        "id": notif_id,
        "tenant_id": target_tenant_id,
        "title": notif_in.title,
        "message": notif_in.message,
        "type": notif_in.type or "system_auth",
        "read": False,
        "target_id": notif_in.target_id or "",
        "link_path": notif_in.link_path or "",
        "created_at": datetime.utcnow().isoformat() + "Z"
    }

    inserted = await insert_supabase_row("notifications", payload)
    return inserted or payload

@router.put("/{notification_id}/read")
async def mark_notification_read(
    notification_id: str,
    body: Optional[NotificationReadSchema] = None
):
    from app.core.supabase_rest import update_supabase_row
    is_read = body.read if body and body.read is not None else True
    res = await update_supabase_row("notifications", notification_id, {"read": is_read})
    return res or {"id": notification_id, "read": is_read}

@router.put("/mark-all-read")
async def mark_all_notifications_read(
    tenant_id: Optional[str] = Query(None)
):
    from app.core.supabase_rest import update_supabase_rows_filter, ensure_valid_tenant_id
    target_tenant_id = await ensure_valid_tenant_id(tenant_id)
    updated_count = await update_supabase_rows_filter(
        "notifications",
        {"tenant_id": f"eq.{target_tenant_id}", "read": "eq.false"},
        {"read": True}
    )

    return {"message": "All notifications marked as read", "count": updated_count}

@router.delete("/{notification_id}")
async def delete_notification(notification_id: str):
    from app.core.supabase_rest import delete_supabase_row
    await delete_supabase_row("notifications", notification_id)
    return {"message": "Notification deleted", "id": notification_id}
