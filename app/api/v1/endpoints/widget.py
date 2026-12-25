import logging
import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from pydantic import BaseModel
from typing import Dict, Any, Optional

logger = logging.getLogger("propos.widget")
router = APIRouter()

DEFAULT_WIDGET_CONFIG = {
    "themeColor": "brand",
    "position": "bottom-right",
    "agentName": "PropOS AI",
    "greetingText": "Hello! Looking for your dream property?",
    "primaryHex": "#0284c7",
    "enabledFeatures": {
        "chat": True, "voice": True, "recommend": True, "compare": True, "booking": True
    }
}


class WidgetConfigSchema(BaseModel):
    theme_color: Optional[str] = None
    themeColor: Optional[str] = None
    position: Optional[str] = "bottom-right"
    agent_name: Optional[str] = None
    agentName: Optional[str] = None
    greeting_text: Optional[str] = None
    greetingText: Optional[str] = None
    primary_hex: Optional[str] = None
    primaryHex: Optional[str] = None
    enabled_features: Optional[Dict[str, bool]] = None
    enabledFeatures: Optional[Dict[str, bool]] = None


def _format_widget_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "themeColor": row.get("theme_color") or row.get("themeColor") or "brand",
        "position": row.get("position") or "bottom-right",
        "agentName": row.get("agent_name") or row.get("agentName") or "PropOS AI",
        "greetingText": row.get("greeting_text") or row.get("greetingText") or "Hello! Looking for your dream property?",
        "primaryHex": row.get("primary_hex") or row.get("primaryHex") or "#0284c7",
        "enabledFeatures": row.get("enabled_features") or row.get("enabledFeatures") or DEFAULT_WIDGET_CONFIG["enabledFeatures"],
    }


@router.get("/")
async def get_widget_config(
    tenant_id: Optional[str] = None
):
    from app.core.supabase_rest import fetch_supabase_table

    clean_tenant = str(tenant_id).strip() if tenant_id and str(tenant_id).strip() else None
    logger.info("[WIDGET STEP] Fetching widget configuration tenant_id=%s", clean_tenant)

    rows = await fetch_supabase_table("widget_configs", clean_tenant)
    if (not rows or len(rows) == 0) and clean_tenant:
        # Fallback if a single global widget config row exists
        rows = await fetch_supabase_table("widget_configs", None)

    if rows and isinstance(rows, list) and len(rows) > 0:
        matched = next(
            (r for r in rows if clean_tenant and str(r.get("tenant_id")) == clean_tenant),
            rows[0],
        )
        return _format_widget_row(matched)

    return DEFAULT_WIDGET_CONFIG


@router.put("/")
@router.post("/")
async def update_widget_config(
    config_in: WidgetConfigSchema,
    tenant_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db)
):
    from app.core.supabase_rest import fetch_supabase_table, insert_supabase_row, update_supabase_row, ensure_valid_tenant_id

    target_tenant_id = await ensure_valid_tenant_id(tenant_id)
    logger.info("[WIDGET STEP] Updating widget configuration tenant_id=%s payload=%s", target_tenant_id, config_in)

    resolved_theme = config_in.theme_color or config_in.themeColor or "brand"
    resolved_agent = config_in.agent_name or config_in.agentName or "PropOS AI"
    resolved_greeting = config_in.greeting_text or config_in.greetingText or "Hello! Looking for your dream property?"
    resolved_hex = config_in.primary_hex or config_in.primaryHex or "#0284c7"
    resolved_features = config_in.enabled_features or config_in.enabledFeatures or DEFAULT_WIDGET_CONFIG["enabledFeatures"]

    payload = {
        "tenant_id": target_tenant_id,
        "theme_color": resolved_theme,
        "position": config_in.position or "bottom-right",
        "agent_name": resolved_agent,
        "greeting_text": resolved_greeting,
        "primary_hex": resolved_hex,
        "enabled_features": resolved_features,
    }

    existing = await fetch_supabase_table("widget_configs", target_tenant_id)
    saved = None
    if existing and isinstance(existing, list) and len(existing) > 0:
        row_id = existing[0].get("id")
        if row_id:
            saved = await update_supabase_row("widget_configs", str(row_id), payload, id_column="id")
        if not saved:
            saved = await update_supabase_row("widget_configs", target_tenant_id, payload, id_column="tenant_id")

    if not saved:
        insert_payload = {"id": str(uuid.uuid4()), **payload}
        saved = await insert_supabase_row("widget_configs", insert_payload)

    if not saved:
        logger.error("[WIDGET STEP] Failed to persist widget configuration tenant_id=%s", target_tenant_id)
        raise HTTPException(status_code=500, detail="Failed to save widget configuration to database.")

    formatted = _format_widget_row(saved if isinstance(saved, dict) else payload)
    logger.info("[WIDGET STEP] Saved widget configuration tenant_id=%s theme=%s agent=%s", target_tenant_id, formatted["themeColor"], formatted["agentName"])
    return {
        "status": "success",
        "tenant_id": target_tenant_id,
        "config": formatted,
    }
