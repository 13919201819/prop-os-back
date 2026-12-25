import uuid
import base64
import logging
from collections import OrderedDict
from typing import Optional
import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import settings
from app.db.session import get_db
from app.models.models import StoredImage, Tenant, User, TenantSalesExecutive, Project, Flat
from app.core.supabase_rest import (
    insert_supabase_row,
    update_supabase_row,
    fetch_supabase_table,
    ensure_valid_tenant_id
)

logger = logging.getLogger("propos.uploads")

router = APIRouter()

# High-speed In-Memory Edge/CDN Asset Cache (max 250 images -> instant 0ms hits + ETag 304)
_CDN_IMAGE_CACHE: "OrderedDict[str, tuple[str, bytes]]" = OrderedDict()
_CDN_IMAGE_CACHE_MAX = 250


def _cache_cdn_asset(image_id: str, mime_type: str, raw_bytes: bytes) -> None:
    if not raw_bytes:
        return
    _CDN_IMAGE_CACHE[image_id] = (mime_type, raw_bytes)
    _CDN_IMAGE_CACHE.move_to_end(image_id)
    while len(_CDN_IMAGE_CACHE) > _CDN_IMAGE_CACHE_MAX:
        _CDN_IMAGE_CACHE.popitem(last=False)


def _build_cdn_url(image_id: str) -> str:
    rel = f"{settings.API_V1_STR}/uploads/cdn/{image_id}"
    cdn_base = (settings.CDN_BASE_URL or "").strip().rstrip("/")
    return f"{cdn_base}{rel}" if cdn_base else rel


async def _try_upload_supabase_cdn(image_id: str, file_name: str, mime_type: str, raw_bytes: bytes) -> Optional[str]:
    bucket = (settings.SUPABASE_CDN_BUCKET or "").strip()
    if not bucket or not raw_bytes or not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return None
    ext = (file_name.rsplit(".", 1)[-1] if "." in file_name else "png")[:8]
    obj_path = f"assets/{image_id}.{ext}"
    upload_url = f"{settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/{bucket}/{obj_path}"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                upload_url,
                headers={
                    "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
                    "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
                    "Content-Type": mime_type,
                    "Cache-Control": "31536000",
                    "x-upsert": "true",
                },
                content=raw_bytes,
            )
            if resp.status_code in (200, 201):
                return f"{settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/public/{bucket}/{obj_path}"
    except Exception as err:
        logger.warning(f"Supabase storage CDN upload skipped: {err}")
    return None

class ImageBase64Payload(BaseModel):
    category: Optional[str] = "general"
    entity_id: Optional[str] = None
    file_name: Optional[str] = "uploaded_image.png"
    mime_type: Optional[str] = "image/png"
    image_data: str # Base64 Data URI or raw Base64 string
    tenant_id: Optional[str] = None


def decode_base64_image(data_uri: str):
    """Parses base64 data URI and returns (mime_type, raw_bytes)."""
    if "," in data_uri:
        header, encoded = data_uri.split(",", 1)
        mime_type = header.split(";")[0].replace("data:", "") if "data:" in header else "image/png"
    else:
        mime_type = "image/png"
        encoded = data_uri
    try:
        raw_bytes = base64.b64decode(encoded)
        return mime_type, raw_bytes
    except Exception as e:
        logger.error(f"Error decoding base64 image: {e}")
        return mime_type, b""


@router.post("/image")
async def upload_image(
    file: Optional[UploadFile] = File(None),
    data_uri: Optional[str] = Form(None),
    category: str = Form("general"),
    entity_id: Optional[str] = Form(None),
    tenant_id: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db)
):
    """Upload an image to database (accepts multipart file or base64 data uri)."""
    target_tenant_id = await ensure_valid_tenant_id(tenant_id)
    image_id = str(uuid.uuid4())

    if file:
        content = await file.read()
        file_name = file.filename or f"image_{image_id[:8]}.png"
        mime_type = file.content_type or "image/png"
        encoded_str = f"data:{mime_type};base64,{base64.b64encode(content).decode('utf-8')}"
        file_size = len(content)
    elif data_uri:
        file_name = f"image_{image_id[:8]}.png"
        mime_type, raw_bytes = decode_base64_image(data_uri)
        encoded_str = data_uri if data_uri.startswith("data:") else f"data:{mime_type};base64,{data_uri}"
        file_size = len(raw_bytes)
    else:
        raise HTTPException(status_code=400, detail="Either file or data_uri must be provided")

    payload = {
        "id": image_id,
        "tenant_id": target_tenant_id,
        "category": category,
        "entity_id": entity_id or "",
        "file_name": file_name,
        "mime_type": mime_type,
        "file_size_bytes": file_size,
        "image_data": encoded_str
    }

    # Store in database via Supabase REST & Local DB Session fallback
    inserted = await insert_supabase_row("stored_images", payload)
    
    # Also save to local DB session if available
    try:
        new_img = StoredImage(
            id=uuid.UUID(image_id),
            tenant_id=uuid.UUID(target_tenant_id),
            category=category,
            entity_id=entity_id,
            file_name=file_name,
            mime_type=mime_type,
            file_size_bytes=file_size,
            image_data=encoded_str
        )
        db.add(new_img)
        await db.commit()
    except Exception as e:
        logger.warning(f"Local DB save for stored_images: {e}")

    # Decode bytes & populate hot CDN cache + optional external object CDN
    resolved_mime, raw_bytes_val = decode_base64_image(encoded_str)
    _cache_cdn_asset(image_id, resolved_mime or mime_type, raw_bytes_val)
    external_cdn_url = await _try_upload_supabase_cdn(image_id, file_name, resolved_mime or mime_type, raw_bytes_val)
    image_url = external_cdn_url or _build_cdn_url(image_id)

    return {
        "status": "success",
        "id": image_id,
        "image_url": image_url,
        "cdn_url": image_url,
        "data_uri": encoded_str,
        "file_name": file_name,
        "mime_type": mime_type,
        "file_size_bytes": file_size
    }


@router.post("/image/base64")
async def upload_image_base64(
    payload_in: ImageBase64Payload,
    db: AsyncSession = Depends(get_db)
):
    """Upload an image as JSON base64 string."""
    target_tenant_id = await ensure_valid_tenant_id(payload_in.tenant_id)
    image_id = str(uuid.uuid4())
    mime_type, raw_bytes = decode_base64_image(payload_in.image_data)
    
    data_uri = payload_in.image_data if payload_in.image_data.startswith("data:") else f"data:{mime_type};base64,{payload_in.image_data}"

    db_payload = {
        "id": image_id,
        "tenant_id": target_tenant_id,
        "category": payload_in.category or "general",
        "entity_id": payload_in.entity_id or "",
        "file_name": payload_in.file_name or f"image_{image_id[:8]}.png",
        "mime_type": mime_type,
        "file_size_bytes": len(raw_bytes),
        "image_data": data_uri
    }

    await insert_supabase_row("stored_images", db_payload)
    _cache_cdn_asset(image_id, mime_type, raw_bytes)
    external_cdn_url = await _try_upload_supabase_cdn(image_id, db_payload["file_name"], mime_type, raw_bytes)
    cdn_url = external_cdn_url or _build_cdn_url(image_id)

    return {
        "status": "success",
        "id": image_id,
        "image_url": cdn_url,
        "cdn_url": cdn_url,
        "data_uri": data_uri,
        "file_name": payload_in.file_name,
        "mime_type": mime_type
    }


@router.get("/cdn/{image_id}")
@router.get("/image/{image_id}")
async def get_image(image_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Fetch stored image binary with CDN edge caching, ETag 304 support, and immutable cache headers."""
    etag = f'"{image_id}"'
    cdn_headers = {
        "Cache-Control": "public, max-age=31536000, immutable",
        "ETag": etag,
        "X-Content-Type-Options": "nosniff",
    }

    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={**cdn_headers, "X-CDN-Cache": "HIT-304"})

    if image_id in _CDN_IMAGE_CACHE:
        mime_type, raw_bytes = _CDN_IMAGE_CACHE[image_id]
        _CDN_IMAGE_CACHE.move_to_end(image_id)
        return Response(content=raw_bytes, media_type=mime_type, headers={**cdn_headers, "X-CDN-Cache": "HIT"})

    # 1. Fetch from Supabase REST stored_images table
    rows = await fetch_supabase_table("stored_images", extra_params={"id": f"eq.{image_id}"})
    if rows and len(rows) > 0:
        img_row = rows[0]
        mime_type, raw_bytes = decode_base64_image(img_row.get("image_data", ""))
        if raw_bytes:
            _cache_cdn_asset(image_id, mime_type, raw_bytes)
            return Response(content=raw_bytes, media_type=mime_type, headers={**cdn_headers, "X-CDN-Cache": "MISS-DB"})

    # 2. Fetch from local DB session if available
    try:
        result = await db.execute(select(StoredImage).where(StoredImage.id == uuid.UUID(image_id)))
        img_obj = result.scalars().first()
        if img_obj and img_obj.image_data:
            mime_type, raw_bytes = decode_base64_image(img_obj.image_data)
            if raw_bytes:
                _cache_cdn_asset(image_id, mime_type, raw_bytes)
                return Response(content=raw_bytes, media_type=mime_type, headers={**cdn_headers, "X-CDN-Cache": "MISS-LOCAL"})
    except Exception as e:
        logger.warning(f"Error reading local DB stored image {image_id}: {e}")

    raise HTTPException(status_code=404, detail="Image not found in database")


@router.post("/organization-logo")
async def upload_organization_logo(
    file: Optional[UploadFile] = File(None),
    data_uri: Optional[str] = Form(None),
    tenant_id: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db)
):
    """Upload and update Organization Logo in Database (stored_images + lightweight CDN URL on tenants)."""
    target_tenant_id = await ensure_valid_tenant_id(tenant_id)
    up_res = await upload_image(file=file, data_uri=data_uri, category="logo", entity_id=target_tenant_id, tenant_id=target_tenant_id, db=db)

    logo_url = up_res["cdn_url"]
    await update_supabase_row("tenants", target_tenant_id, {"logo_url": logo_url})

    return {
        "status": "success",
        "tenant_id": target_tenant_id,
        "logo_url": logo_url,
        "data_uri": up_res["data_uri"],
        "image_id": up_res["id"],
        "message": "Organization logo successfully stored in DB and served via CDN"
    }


@router.post("/sales-exec-photo/{exec_id}")
async def upload_sales_exec_photo(
    exec_id: str,
    file: Optional[UploadFile] = File(None),
    data_uri: Optional[str] = Form(None),
    tenant_id: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db)
):
    """Upload and update Sales Executive Profile Photo in Database with CDN URL."""
    target_tenant_id = await ensure_valid_tenant_id(tenant_id)
    up_res = await upload_image(file=file, data_uri=data_uri, category="sales_exec", entity_id=exec_id, tenant_id=target_tenant_id, db=db)

    avatar_url = up_res["cdn_url"]
    await update_supabase_row("tenant_sales_executives", exec_id, {"avatar_url": avatar_url})
    await update_supabase_row("users", exec_id, {"avatar_url": avatar_url})

    return {
        "status": "success",
        "exec_id": exec_id,
        "avatar_url": avatar_url,
        "data_uri": up_res["data_uri"],
        "image_id": up_res["id"],
        "message": "Sales executive photo successfully stored in DB and served via CDN"
    }


@router.post("/project-image/{project_id}")
async def upload_project_image(
    project_id: str,
    file: Optional[UploadFile] = File(None),
    data_uri: Optional[str] = Form(None),
    tenant_id: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db)
):
    """Upload project gallery image to Database and append CDN URL to projects.gallery_images."""
    target_tenant_id = await ensure_valid_tenant_id(tenant_id)
    up_res = await upload_image(file=file, data_uri=data_uri, category="project", entity_id=project_id, tenant_id=target_tenant_id, db=db)

    image_url = up_res["cdn_url"]
    projs = await fetch_supabase_table("projects", extra_params={"id": f"eq.{project_id}"})
    current_gallery = projs[0].get("gallery_images", []) if projs else []
    if not isinstance(current_gallery, list):
        current_gallery = []
    current_gallery.append(image_url)

    await update_supabase_row("projects", project_id, {"gallery_images": current_gallery})

    return {
        "status": "success",
        "project_id": project_id,
        "image_url": image_url,
        "data_uri": up_res["data_uri"],
        "gallery_images": current_gallery,
        "message": "Project image successfully stored in DB and served via CDN"
    }


@router.post("/flat-photo/{flat_id}")
async def upload_flat_photo(
    flat_id: str,
    file: Optional[UploadFile] = File(None),
    data_uri: Optional[str] = Form(None),
    tenant_id: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db)
):
    """Upload unit inventory photo to DB stored_images & return CDN URL."""
    target_tenant_id = await ensure_valid_tenant_id(tenant_id)
    up_res = await upload_image(file=file, data_uri=data_uri, category="flat_photo", entity_id=flat_id, tenant_id=target_tenant_id, db=db)
    image_url = up_res["cdn_url"]
    flat_rows = await fetch_supabase_table("flats", extra_params={"id": f"eq.{flat_id}"})
    if flat_rows:
        imgs = flat_rows[0].get("images") or []
        if not isinstance(imgs, list):
            imgs = []
        imgs.append(image_url)
        await update_supabase_row("flats", flat_id, {"images": imgs})
    return {
        "status": "success",
        "flat_id": flat_id,
        "image_url": image_url,
        "data_uri": up_res["data_uri"],
        "image_id": up_res["id"],
    }


@router.post("/flat-floor-plan/{flat_id}")
async def upload_flat_floor_plan(
    flat_id: str,
    file: Optional[UploadFile] = File(None),
    data_uri: Optional[str] = Form(None),
    tenant_id: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db)
):
    """Upload unit floor plan image to Database and update flats.floor_plan_url with CDN URL."""
    target_tenant_id = await ensure_valid_tenant_id(tenant_id)
    up_res = await upload_image(file=file, data_uri=data_uri, category="flat_floorplan", entity_id=flat_id, tenant_id=target_tenant_id, db=db)

    floor_plan_url = up_res["cdn_url"]
    await update_supabase_row("flats", flat_id, {"floor_plan_url": floor_plan_url})

    return {
        "status": "success",
        "flat_id": flat_id,
        "floor_plan_url": floor_plan_url,
        "data_uri": up_res["data_uri"],
        "message": "Floor plan image successfully stored in DB and served via CDN"
    }
