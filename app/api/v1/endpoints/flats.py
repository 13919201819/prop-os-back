import asyncio
import csv
import io
import logging
import re
import uuid

logger = logging.getLogger("propos.flats")
from typing import List, Optional, Any, Dict, Tuple
from fastapi import APIRouter, Depends, HTTPException, Query, Body, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from app.db.session import get_db
from app.core.deps import get_optional_current_user
from app.core.supabase_rest import (
    fetch_supabase_table,
    insert_supabase_row,
    insert_supabase_rows_bulk,
    update_supabase_row,
    delete_supabase_row,
    ensure_valid_tenant_id,
    ensure_valid_project_id
)

router = APIRouter()

UUID_REGEX_STR = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
uuid_pattern = re.compile(UUID_REGEX_STR)
MAX_BULK_FLATS_BYTES = 5 * 1024 * 1024  # 5 MB max sheet size

def is_valid_uuid(val: Any) -> bool:
    return bool(val and isinstance(val, str) and uuid_pattern.match(val))

@router.get("/", response_model=List[Dict[str, Any]])
async def list_flats(
    tenant_id: Optional[str] = Query(None),
    project_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None)
):
    if not tenant_id or not str(tenant_id).strip():
        logger.info("[FLAT STEP] list_flats skipped: missing tenant_id")
        return []
    target_tenant_id = str(tenant_id).strip()
    logger.info("[FLAT STEP] list_flats tenant_id=%s project_id=%s status=%s", target_tenant_id, project_id, status)
    
    extra_params = {}
    if project_id:
        extra_params["project_id"] = f"eq.{project_id}"
    if status:
        extra_params["status"] = f"eq.{status}"

    rows = await fetch_supabase_table("flats", target_tenant_id, extra_params=extra_params)
    logger.info("[FLAT STEP] list_flats returned %d rows", len(rows or []))
    return rows if rows else []

@router.post("/")
async def create_flat(
    flat_in: Dict[str, Any] = Body(...),
    tenant_id: Optional[str] = Query(None)
):
    try:
        raw_tenant_id = flat_in.get("tenant_id") or flat_in.get("tenantId") or tenant_id
        target_tenant_id = await ensure_valid_tenant_id(raw_tenant_id)

        raw_project_id = flat_in.get("project_id") or flat_in.get("projectId") or "proj-default"
        target_project_id = str(raw_project_id)
        flat_id = str(flat_in.get("id") or uuid.uuid4())

        unit_number = flat_in.get("unit_number") or flat_in.get("unitNumber") or "A-101"
        tower = flat_in.get("tower") or "Tower A"
        floor_val = flat_in.get("floor") if flat_in.get("floor") is not None else 1
        config_val = flat_in.get("config") or "3 BHK"
        area_val = flat_in.get("area_sq_ft") or flat_in.get("areaSqFt") or 1500.0
        price_val = flat_in.get("price_lakhs") or flat_in.get("priceLakhs") or 120.0
        facing_val = flat_in.get("facing") or "East"
        balconies_val = flat_in.get("balconies") if flat_in.get("balconies") is not None else 2
        parking_val = flat_in.get("parking_spots") or flat_in.get("parkingSpots") or 1
        view_val = flat_in.get("view_type") or flat_in.get("view") or "Garden View"
        status_val = flat_in.get("status") or "Available"
        images_val = flat_in.get("images") or []
        floor_plan = flat_in.get("floor_plan_url") or flat_in.get("floorPlanUrl") or ""

        # Check if matching unit_number, tower, and config already exists to prevent duplicate DB rows
        all_flats = await fetch_supabase_table("flats", target_tenant_id)
        for f in all_flats:
            f_unit = str(f.get("unit_number") or f.get("unitNumber") or "").strip().lower()
            f_tower = str(f.get("tower") or "").strip().lower()
            f_config = str(f.get("config") or "").strip().lower()
            if (f_unit == str(unit_number).strip().lower() and 
                f_tower == str(tower).strip().lower() and 
                f_config == str(config_val).strip().lower()):
                print(f"⚠️ [Create Flat]: Unit {unit_number} in {tower} ({config_val}) already exists in DB (ID: {f.get('id')}). Updating existing row...")
                flat_id = str(f.get("id"))
                break

        payload = {
            "id": flat_id,
            "tenant_id": target_tenant_id,
            "project_id": target_project_id,
            "unit_number": str(unit_number),
            "tower": str(tower),
            "floor": int(floor_val),
            "config": str(config_val),
            "area_sq_ft": float(area_val),
            "price_lakhs": float(price_val),
            "facing": str(facing_val),
            "balconies": int(balconies_val),
            "parking_spots": int(parking_val),
            "view_type": str(view_val),
            "status": str(status_val),
            "images": images_val if isinstance(images_val, list) else [],
            "floor_plan_url": str(floor_plan)
        }

        print(f"🏢 [Create Flat Payload]: {payload}")
        inserted = await insert_supabase_row("flats", payload)
        if inserted and isinstance(inserted, dict):
            print(f"✅ [Create Flat Success]: {inserted.get('id')}")
            return inserted
        print("⚠️ [Create Flat Warning]: insert_supabase_row returned non-dict, returning payload")
        return payload
    except Exception as e:
        print("❌ [Create flat exception]:", e)
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/{flat_id}")
@router.patch("/{flat_id}")
async def update_flat(
    flat_id: str,
    flat_in: Dict[str, Any] = Body(...)
):
    try:
        raw_tenant = flat_in.get("tenant_id") or flat_in.get("tenantId")
        target_tenant_id = await ensure_valid_tenant_id(raw_tenant)

        raw_project = flat_in.get("project_id") or flat_in.get("projectId")
        target_project_id = await ensure_valid_project_id(target_tenant_id, raw_project)

        from datetime import datetime, timezone
        updated_at_str = datetime.now(timezone.utc).isoformat()

        raw_floor = flat_in.get("floor")
        floor_int = int(raw_floor) if raw_floor is not None else 1
        raw_area = flat_in.get("areaSqFt") if flat_in.get("areaSqFt") is not None else flat_in.get("area_sq_ft")
        area_float = float(raw_area) if raw_area is not None else 1200.0
        raw_price = flat_in.get("priceLakhs") if flat_in.get("priceLakhs") is not None else flat_in.get("price_lakhs")
        price_float = float(raw_price) if raw_price is not None else 95.0
        raw_bal = flat_in.get("balconies")
        bal_int = int(raw_bal) if raw_bal is not None else 2
        raw_park = flat_in.get("parkingSpots") if flat_in.get("parkingSpots") is not None else flat_in.get("parking_spots")
        park_int = int(raw_park) if raw_park is not None else 1

        # Build full payload for atomic UPSERT (Insert/Update on duplicate key)
        full_payload = {
            "id": str(flat_id),
            "tenant_id": target_tenant_id,
            "project_id": target_project_id,
            "unit_number": str(flat_in.get("unitNumber") or flat_in.get("unit_number") or flat_id),
            "tower": str(flat_in.get("tower") or "Tower A"),
            "floor": floor_int,
            "config": str(flat_in.get("config") or "2 BHK"),
            "area_sq_ft": area_float,
            "price_lakhs": price_float,
            "facing": str(flat_in.get("facing") or "East"),
            "balconies": bal_int,
            "parking_spots": park_int,
            "view_type": str(flat_in.get("view") or flat_in.get("view_type") or "Garden View"),
            "status": str(flat_in.get("status") or "Available"),
            "images": flat_in.get("images") if isinstance(flat_in.get("images"), list) else [],
            "floor_plan_url": str(flat_in.get("floorPlanUrl") or flat_in.get("floor_plan_url") or ""),
            "updated_at": updated_at_str
        }

        logger.info("[FLAT STEP] upsert_flat id=%s status=%s", flat_id, full_payload["status"])
        res = await insert_supabase_row("flats", full_payload)
        if not res:
            raise HTTPException(status_code=500, detail="Failed to persist unit changes to database.")
        return {"status": "success", "message": f"Flat {flat_id} updated successfully", "flat": res}
    except HTTPException:
        raise
    except Exception as e:
        logger.error("[FLAT STEP] update_flat failed id=%s error=%s", flat_id, e)
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/{flat_id}/status")
async def update_flat_status(
    flat_id: str,
    status: str = Body(..., embed=True)
):
    allowed = {"Available", "Reserved", "Sold"}
    clean_status = str(status).strip()
    if clean_status not in allowed:
        raise HTTPException(status_code=400, detail=f"Invalid unit status '{status}'. Must be Available, Reserved, or Sold.")

    from datetime import datetime, timezone
    update_data = {
        "status": clean_status,
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    res = await update_supabase_row("flats", flat_id, update_data)
    if not res:
        raise HTTPException(status_code=404, detail=f"Unit {flat_id} not found or could not be updated in database.")
    logger.info("[FLAT STEP] status_updated flat_id=%s status=%s", flat_id, clean_status)
    return {"status": "success", "message": f"Flat status updated to {clean_status}", "flat": res}


@router.delete("/{flat_id}")
async def delete_flat(
    flat_id: str
):
    print(f"🗑️ [Delete Flat Request]: flat_id={flat_id}")
    success = await delete_supabase_row("flats", flat_id)
    print(f"🗑️ [Delete Flat Result]: {success}")
    return {"status": "success", "message": f"Flat {flat_id} deleted successfully", "deleted": success}


HEADER_ALIASES: Dict[str, Tuple[str, ...]] = {
    "unit_number": (
        "unitnumber", "unitno", "unit", "flatnumber", "flatno", "flat",
        "shopnumber", "shopno", "shop", "showroomno", "showroom",
        "villano", "villanumber", "bungalowno", "bungalownumber", "bungalow",
        "tenementno", "tenementnumber", "tenement", "rowhouseno", "officeno",
        "plotno", "plotnumber", "unitid", "unitname", "unitplotshopno"
    ),
    "tower": (
        "tower", "block", "wing", "building", "phase", "sector", "cluster",
        "complex", "lane", "street", "zone", "enclave", "towercomplexblock"
    ),
    "floor": ("floor", "floorno", "floornumber", "level"),
    "config": (
        "config", "configuration", "unittype", "configunittype", "layout",
        "type", "bhk", "category", "propertytype", "unittypecategory"
    ),
    "area_sq_ft": (
        "areasqft", "area", "sqft", "superarea", "carpetarea", "builtuparea",
        "builduparea", "saleablearea", "plotarea", "size", "plotsqft"
    ),
    "price_lakhs": ("pricelakhs", "priceinlakhs", "price", "baseprice", "cost", "amount", "rate", "pricecr"),
    "facing": ("facing", "direction", "orientation"),
    "balconies": ("balconies", "balcony", "balconycount"),
    "parking_spots": ("parkingspots", "parking", "carparking", "parkingslots"),
    "view_type": ("viewtype", "view", "viewaspect", "aspect", "frontage", "viewfrontage"),
    "status": ("status", "availability", "avail", "state"),
    "floor_plan_url": ("floorplanurl", "floorplan", "planurl"),
}


def _norm_header(raw: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(raw or "").lower())


def _match_header_field(norm_col: str) -> Optional[str]:
    if not norm_col:
        return None
    for field, aliases in HEADER_ALIASES.items():
        if norm_col in aliases:
            return field
    best_field: Optional[str] = None
    best_len = 0
    for field, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            if len(alias) >= 4 and alias in norm_col and len(alias) > best_len:
                best_field = field
                best_len = len(alias)
    return best_field


def _parse_int_val(raw: Any, default: int) -> int:
    if raw is None:
        return default
    if isinstance(raw, (int, float)):
        return int(raw)
    s = str(raw).strip().lower()
    if not s:
        return default
    if s in ("g", "ground", "gf", "groundfloor"):
        return 0
    cleaned = re.sub(r"[^0-9\-]", "", s)
    if not cleaned or cleaned == "-":
        return default
    try:
        return int(cleaned)
    except ValueError:
        return default


def _parse_float_val(raw: Any, default: Optional[float] = None, is_crore: bool = False) -> Optional[float]:
    if raw is None:
        return default
    if isinstance(raw, (int, float)):
        val = float(raw)
        return round(val * 100.0, 2) if is_crore else val
    s = str(raw).strip().lower().replace(",", "")
    if not s:
        return default
    multiplier = 100.0 if (is_crore or "cr" in s) else 1.0
    match = re.search(r"-?\d+(?:\.\d+)?", s)
    if not match:
        return default
    try:
        return round(float(match.group(0)) * multiplier, 2)
    except ValueError:
        return default


def _normalize_status_val(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    if any(k in s for k in ("sold", "booked", "allot", "closed")):
        return "Sold"
    if any(k in s for k in ("reserv", "hold", "block", "lock")):
        return "Reserved"
    return "Available"


def _read_spreadsheet_rows(raw_bytes: bytes, filename: str) -> List[List[Any]]:
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if ext == "csv":
        decoded: Optional[str] = None
        for enc in ("utf-8-sig", "utf-8", "latin-1"):
            try:
                decoded = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if decoded is None:
            raise HTTPException(status_code=400, detail="Could not decode CSV file text encoding.")
        reader = csv.reader(io.StringIO(decoded))
        return [list(row) for row in reader]

    if ext in ("xlsx", "xlsm"):
        import openpyxl
        wb = None
        try:
            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
            ws = wb.active
            if ws is None:
                return []
            return [list(row) for row in ws.iter_rows(values_only=True)]
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid Excel workbook: {exc}")
        finally:
            if wb is not None:
                wb.close()

    if ext == "xls":
        raise HTTPException(
            status_code=400,
            detail="Legacy .xls binary format is not supported. Please save as .xlsx or .csv and upload again."
        )
    raise HTTPException(
        status_code=400,
        detail="Unsupported file format. Please upload an Excel (.xlsx) or CSV (.csv) file."
    )


TEMPLATE_HEADERS = [
    "Unit Number",
    "Tower / Complex / Block",
    "Floor",
    "Config / Unit Type",
    "Area Sq Ft",
    "Price Lakhs",
    "Facing",
    "Balconies",
    "Parking Spots",
    "View / Frontage",
    "Status",
]

TEMPLATE_SAMPLE_ROWS = [
    ["A-101", "Tower A", 1, "2 BHK Flat", 1180, 82, "East", 2, 1, "Garden View", "Available"],
    ["B-04", "Emerald Bungalows", 0, "4 BHK Bungalow", 2850, 245, "North-East", 2, 2, "Park Facing", "Available"],
    ["T-12", "Sunrise Tenements", 0, "3 BHK Tenement", 1720, 118, "East", 1, 1, "Main Lane", "Available"],
    ["S-05", "Skyline Complex", 0, "Ground Floor Shop", 520, 74, "Main Road Facing", 0, 1, "High Street Frontage", "Reserved"],
    ["O-302", "Commerce Wing", 3, "Office Suite", 980, 95, "North", 0, 1, "Cityscape", "Available"],
]


@router.get("/bulk-template")
async def download_bulk_units_template(
    format: str = Query("xlsx", description="Template file format: xlsx or csv")
):
    """
    Download a ready-to-fill Excel (.xlsx) or CSV (.csv) unit inventory template
    supporting flats, bungalows, tenements, shops, offices, and commercial complexes.
    """
    fmt = (format or "xlsx").strip().lower()
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(TEMPLATE_HEADERS)
        for row in TEMPLATE_SAMPLE_ROWS:
            writer.writerow(row)
        csv_bytes = buf.getvalue().encode("utf-8-sig")
        return StreamingResponse(
            io.BytesIO(csv_bytes),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="unit_inventory_template.csv"'},
        )

    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Unit Inventory"
    ws.append(TEMPLATE_HEADERS)

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(bold=True, color="00E5FF", size=11)
    for col_idx in range(1, len(TEMPLATE_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row in TEMPLATE_SAMPLE_ROWS:
        ws.append(row)

    col_widths = [16, 24, 10, 22, 14, 14, 18, 12, 15, 22, 14]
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
        headers={"Content-Disposition": 'attachment; filename="unit_inventory_template.xlsx"'},
    )


@router.post("/bulk-upload")
async def bulk_upload_flats(
    file: UploadFile = File(...),
    project_id: Optional[str] = Form(None),
    tenant_id: Optional[str] = Form(None),
    current_user: Optional[Any] = Depends(get_optional_current_user),
):
    """
    Bulk-upload inventory units (flats, villas, shops, plots) from a CSV or Excel (.xlsx) file.
    Performs batched upsert into Supabase flats table with duplicate detection and zero N+1 queries.
    """
    filename = file.filename or "inventory.csv"
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(raw_bytes) > MAX_BULK_FLATS_BYTES:
        size_mb = len(raw_bytes) / (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"File '{filename}' ({size_mb:.2f} MB) exceeds the 5 MB upload limit."
        )

    raw_tenant = str(current_user.tenant_id) if current_user and getattr(current_user, "tenant_id", None) else tenant_id
    target_tenant_id = await ensure_valid_tenant_id(raw_tenant)
    target_project_id = await ensure_valid_project_id(target_tenant_id, project_id)

    logger.info(
        "[FLAT BULK] start filename=%s size_bytes=%d tenant_id=%s project_id=%s",
        filename,
        len(raw_bytes),
        target_tenant_id,
        target_project_id,
    )

    rows = _read_spreadsheet_rows(raw_bytes, filename)
    non_empty_rows = [
        (idx + 1, row)
        for idx, row in enumerate(rows)
        if any(cell is not None and str(cell).strip() != "" for cell in row)
    ]
    if len(non_empty_rows) < 2:
        raise HTTPException(
            status_code=400,
            detail="Sheet must include a header row and at least 1 unit data row."
        )

    # Locate the header row among the first 5 non-empty rows
    header_idx_in_list = 0
    col_map: Dict[int, str] = {}
    col_is_crore: Dict[int, bool] = {}
    for list_i, (_, candidate_row) in enumerate(non_empty_rows[:5]):
        temp_map: Dict[int, str] = {}
        temp_crore: Dict[int, bool] = {}
        for col_i, cell in enumerate(candidate_row):
            norm = _norm_header(cell)
            matched = _match_header_field(norm)
            if matched and matched not in temp_map.values():
                temp_map[col_i] = matched
                temp_crore[col_i] = "cr" in norm
        if "unit_number" in temp_map.values() or len(temp_map) >= 2:
            header_idx_in_list = list_i
            col_map = temp_map
            col_is_crore = temp_crore
            break

    if not col_map or "unit_number" not in col_map.values():
        raise HTTPException(
            status_code=400,
            detail="Could not detect a 'Unit Number' (or Flat No / Shop No / Unit) column in the sheet header."
        )

    # Single query fetch of existing project units to preserve IDs on re-upload (no N+1)
    existing_rows = await fetch_supabase_table(
        "flats",
        target_tenant_id,
        extra_params={"project_id": f"eq.{target_project_id}"},
        select_cols="id,unit_number,tower,config"
    )
    existing_index: Dict[Tuple[str, str, str], str] = {}
    for ex in existing_rows or []:
        key = (
            str(ex.get("unit_number") or "").strip().lower(),
            str(ex.get("tower") or "tower a").strip().lower(),
            str(ex.get("config") or "2 bhk").strip().lower(),
        )
        if ex.get("id"):
            existing_index[key] = str(ex["id"])

    dedup_payloads: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    errors: List[Dict[str, Any]] = []
    inserted_count = 0
    updated_count = 0
    skipped_count = 0

    for sheet_row_num, row in non_empty_rows[header_idx_in_list + 1:]:
        record: Dict[str, Any] = {}
        price_in_crore = False
        for col_i, field_name in col_map.items():
            val = row[col_i] if col_i < len(row) else None
            record[field_name] = val
            if field_name == "price_lakhs" and col_is_crore.get(col_i):
                price_in_crore = True

        unit_raw = str(record.get("unit_number") or "").strip()
        if not unit_raw:
            skipped_count += 1
            if len(errors) < 50:
                errors.append({"row": sheet_row_num, "unit": "", "reason": "Missing unit number"})
            continue

        tower_val = str(record.get("tower") or "").strip() or "Tower A"
        config_val = str(record.get("config") or "").strip() or "2 BHK"
        floor_val = _parse_int_val(record.get("floor"), 1)
        area_val = _parse_float_val(record.get("area_sq_ft"), 1200.0)
        price_val = _parse_float_val(record.get("price_lakhs"), None, is_crore=price_in_crore)

        if price_val is None or price_val <= 0:
            skipped_count += 1
            if len(errors) < 50:
                errors.append({"row": sheet_row_num, "unit": unit_raw, "reason": "Invalid or missing numeric price"})
            continue

        facing_val = str(record.get("facing") or "").strip() or "East"
        balconies_val = max(0, _parse_int_val(record.get("balconies"), 2))
        parking_val = max(0, _parse_int_val(record.get("parking_spots"), 1))
        view_val = str(record.get("view_type") or "").strip() or "Garden View"
        status_val = _normalize_status_val(record.get("status"))
        floor_plan_val = str(record.get("floor_plan_url") or "").strip()

        key = (unit_raw.lower(), tower_val.lower(), config_val.lower())
        existing_id = existing_index.get(key)
        is_update = existing_id is not None
        row_id = existing_id or str(uuid.uuid4())
        existing_index[key] = row_id

        if key not in dedup_payloads:
            if is_update:
                updated_count += 1
            else:
                inserted_count += 1

        dedup_payloads[key] = {
            "id": row_id,
            "tenant_id": target_tenant_id,
            "project_id": target_project_id,
            "unit_number": unit_raw,
            "tower": tower_val,
            "floor": floor_val,
            "config": config_val,
            "area_sq_ft": float(area_val or 1200.0),
            "price_lakhs": float(price_val),
            "facing": facing_val,
            "balconies": balconies_val,
            "parking_spots": parking_val,
            "view_type": view_val,
            "status": status_val,
            "images": [],
            "floor_plan_url": floor_plan_val,
        }

    upsert_list = list(dedup_payloads.values())
    if not upsert_list:
        raise HTTPException(
            status_code=400,
            detail="No valid unit rows found to import. Check that Unit Number and Price columns have valid values."
        )

    persisted_count = await insert_supabase_rows_bulk("flats", upsert_list, batch_size=100)
    logger.info(
        "[FLAT BULK] complete filename=%s total=%d inserted=%d updated=%d skipped=%d persisted=%d",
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
        "project_id": target_project_id,
        "uploaded_count": len(upsert_list),
        "inserted_count": inserted_count,
        "updated_count": updated_count,
        "skipped_count": skipped_count,
        "persisted_count": persisted_count,
        "errors": errors,
        "flats": upsert_list,
    }





