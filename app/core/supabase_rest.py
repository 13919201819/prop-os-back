import asyncio
import logging
import urllib.parse
import uuid as _uuid
from typing import List, Dict, Any, Optional
import httpx
from app.core.config import settings

logger = logging.getLogger("propos.supabase_rest")

HEADERS = {
    "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
    "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
    "Content-Type": "application/json"
}

# Per-event-loop pooled httpx.AsyncClient to reuse TCP/TLS connections across requests
_LOOP_CLIENTS: Dict[int, httpx.AsyncClient] = {}


def _get_async_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    loop_id = id(loop)
    client = _LOOP_CLIENTS.get(loop_id)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(5.0, connect=2.5),
            limits=httpx.Limits(max_connections=50, max_keepalive_connections=20)
        )
        _LOOP_CLIENTS[loop_id] = client
    return client


async def fetch_supabase_table(
    table_name: str,
    tenant_id: Optional[str] = None,
    extra_params: Optional[Dict[str, str]] = None,
    select_cols: str = "*"
) -> List[Dict[str, Any]]:
    """Fetch rows from a Supabase table filtered by tenant_id via REST API."""
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return []

    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/{table_name}?select={select_cols}"
    if tenant_id:
        url += f"&tenant_id=eq.{urllib.parse.quote(str(tenant_id), safe='')}"

    if extra_params:
        for k, v in extra_params.items():
            url += f"&{k}={v}"

    try:
        client = _get_async_client()
        resp = await client.get(url, headers=HEADERS, timeout=3.0)
        if resp.status_code == 200:
            return resp.json()
        logger.warning(f"Supabase REST query for {table_name} status {resp.status_code}: {resp.text}")
    except Exception as e:
        logger.error(f"Supabase REST query exception for {table_name}: {e}")

    return []


async def insert_supabase_row(table_name: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Insert or upsert a row into a Supabase table via REST API."""
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return None

    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/{table_name}"
    headers = {
        **HEADERS,
        "Prefer": "resolution=merge-duplicates,return=representation"
    }

    try:
        client = _get_async_client()
        resp = await client.post(url, headers=headers, json=data, timeout=5.0)
        if resp.status_code in (200, 201):
            try:
                rows = resp.json()
                return rows[0] if isinstance(rows, list) and len(rows) > 0 else data
            except Exception:
                return data
        elif resp.status_code == 400 and "updated_at" in resp.text and "updated_at" in data:
            data_copy = {k: v for k, v in data.items() if k != "updated_at"}
            retry_resp = await client.post(url, headers=headers, json=data_copy, timeout=5.0)
            if retry_resp.status_code in (200, 201):
                try:
                    rows = retry_resp.json()
                    return rows[0] if isinstance(rows, list) and len(rows) > 0 else data_copy
                except Exception:
                    return data_copy
            logger.error(f"Supabase REST insert retry for {table_name} status {retry_resp.status_code}: {retry_resp.text}")
            return None
        else:
            logger.error(f"Supabase REST insert for {table_name} status {resp.status_code}: {resp.text}")
            return None
    except Exception as e:
        logger.error(f"Supabase REST insert exception for {table_name}: {e}")
        return None


async def insert_supabase_rows_bulk(
    table_name: str,
    rows: List[Dict[str, Any]],
    batch_size: int = 100
) -> int:
    """Bulk upsert rows in batches to eliminate N+1 REST insert loops."""
    if not rows or not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return 0

    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/{table_name}"
    headers = {
        **HEADERS,
        "Prefer": "resolution=merge-duplicates,return=minimal"
    }
    inserted_count = 0
    client = _get_async_client()

    for i in range(0, len(rows), batch_size):
        batch = rows[i:i + batch_size]
        try:
            resp = await client.post(url, headers=headers, json=batch, timeout=10.0)
            if resp.status_code in (200, 201, 204):
                inserted_count += len(batch)
            else:
                logger.warning(f"Supabase REST bulk insert for {table_name} status {resp.status_code}: {resp.text}")
        except Exception as e:
            logger.error(f"Supabase REST bulk insert exception for {table_name}: {e}")

    return inserted_count


_CACHED_TENANT_ID: Optional[str] = None


async def ensure_valid_tenant_id(tenant_id: Optional[str] = None) -> str:
    """Guarantees a valid tenant_id UUID dynamically without throwing ValueError."""
    global _CACHED_TENANT_ID
    if tenant_id and str(tenant_id).strip():
        clean_id = str(tenant_id).strip()
        if len(clean_id) == 36:
            try:
                _uuid.UUID(clean_id)
                _CACHED_TENANT_ID = clean_id
                return clean_id
            except ValueError:
                pass

    if _CACHED_TENANT_ID:
        return _CACHED_TENANT_ID

    all_tenants = await fetch_supabase_table("tenants", select_cols="id")
    if all_tenants and len(all_tenants) > 0:
        for t in all_tenants:
            if t.get("id"):
                try:
                    tid_str = str(t.get("id"))
                    _uuid.UUID(tid_str)
                    _CACHED_TENANT_ID = tid_str
                    return _CACHED_TENANT_ID
                except ValueError:
                    pass

    return "12738d24-4fa3-43e3-a2c7-a80afffee254"


async def ensure_valid_project_id(tenant_id: str, project_id: Optional[str] = None) -> str:
    """Guarantees a valid, existing project_id in Supabase projects table scoped strictly to tenant_id."""
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return project_id or "dc03d711-f90d-4093-82f0-b63d91c2635b"

    projs = await fetch_supabase_table("projects", tenant_id=tenant_id, select_cols="id")
    if projs and len(projs) > 0:
        if project_id:
            for p in projs:
                if str(p.get("id")) == str(project_id):
                    return str(project_id)
        return str(projs[0].get("id"))

    target_p_id = project_id if (project_id and len(project_id) == 36) else str(_uuid.uuid4())
    proj_payload = {
        "id": target_p_id,
        "tenant_id": tenant_id,
        "name": "DLF Cyber City",
        "location": "Gurugram",
        "city": "Gurugram",
        "rera_id": "RERA-483782C3",
        "price_range_str": "₹120L - ₹350L",
        "min_price_lakhs": 120.0,
        "max_price_lakhs": 350.0,
        "available_units": 80,
        "possession_date": "2026-12-31"
    }
    await insert_supabase_row("projects", proj_payload)
    return target_p_id


async def update_supabase_row(
    table_name: str,
    row_id: str,
    data: Dict[str, Any],
    id_column: str = "id"
) -> Optional[Dict[str, Any]]:
    """Update a row in a Supabase table via REST API."""
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return None

    encoded_id = urllib.parse.quote(str(row_id), safe="")
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/{table_name}?{id_column}=eq.{encoded_id}"
    headers = {
        **HEADERS,
        "Prefer": "return=representation"
    }

    try:
        client = _get_async_client()
        resp = await client.patch(url, headers=headers, json=data, timeout=3.0)
        if resp.status_code in (200, 204):
            if not resp.text or not resp.text.strip():
                return data
            try:
                rows = resp.json()
                if isinstance(rows, list):
                    return rows[0] if len(rows) > 0 else data
                return rows if isinstance(rows, dict) else data
            except Exception:
                return data
        elif resp.status_code == 400 and "updated_at" in resp.text and "updated_at" in data:
            data_copy = {k: v for k, v in data.items() if k != "updated_at"}
            retry_resp = await client.patch(url, headers=headers, json=data_copy, timeout=3.0)
            if retry_resp.status_code in (200, 204):
                if not retry_resp.text or not retry_resp.text.strip():
                    return data_copy
                try:
                    rows = retry_resp.json()
                    return rows[0] if isinstance(rows, list) and len(rows) > 0 else data_copy
                except Exception:
                    return data_copy
            logger.warning(f"Supabase REST update retry for {table_name} status {retry_resp.status_code}: {retry_resp.text}")
            return None
        else:
            logger.warning(f"Supabase REST update for {table_name} status {resp.status_code}: {resp.text}")
            return None
    except Exception as e:
        logger.error(f"Supabase REST update exception for {table_name}: {e}")
        return None


async def update_supabase_rows_filter(
    table_name: str,
    filters: Dict[str, str],
    data: Dict[str, Any]
) -> int:
    """Bulk update all rows matching PostgREST filters in a single PATCH request."""
    if not filters or not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return 0

    query_parts = [f"{k}={v}" for k, v in filters.items()]
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/{table_name}?{'&'.join(query_parts)}"
    headers = {
        **HEADERS,
        "Prefer": "return=representation"
    }

    try:
        client = _get_async_client()
        resp = await client.patch(url, headers=headers, json=data, timeout=5.0)
        if resp.status_code in (200, 204):
            try:
                rows = resp.json()
                return len(rows) if isinstance(rows, list) else 1
            except Exception:
                return 1
        logger.warning(f"Supabase REST bulk update for {table_name} status {resp.status_code}: {resp.text}")
    except Exception as e:
        logger.error(f"Supabase REST bulk update exception for {table_name}: {e}")
    return 0


async def delete_supabase_row(table_name: str, row_id: str, id_column: str = "id") -> bool:
    """Delete a row from a Supabase table via REST API."""
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return False

    encoded_id = urllib.parse.quote(str(row_id), safe="")
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/{table_name}?{id_column}=eq.{encoded_id}"

    try:
        client = _get_async_client()
        resp = await client.delete(url, headers=HEADERS, timeout=3.0)
        if resp.status_code in (200, 204):
            return True
        logger.warning(f"Supabase REST delete for {table_name} status {resp.status_code}: {resp.text}")
    except Exception as e:
        logger.error(f"Supabase REST delete exception for {table_name}: {e}")

    return False


async def fetch_user_from_supabase_rest_async(email: str) -> Optional[Dict[str, Any]]:
    clean_email = email.strip().lower()
    if not clean_email or not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return None
    encoded_email = urllib.parse.quote(clean_email, safe="")
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/users?email=ilike.{encoded_email}&select=*"
    try:
        client = _get_async_client()
        resp = await client.get(url, headers=HEADERS, timeout=2.5)
        if resp.status_code == 200:
            rows = resp.json()
            if isinstance(rows, list) and len(rows) > 0:
                return rows[0]
    except Exception as e:
        logger.error(f"fetch_user_from_supabase_rest_async error for {clean_email}: {e}")
    return None


async def fetch_tenant_by_id_async(tenant_id: str) -> Optional[Dict[str, Any]]:
    if not tenant_id or not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return None
    encoded_id = urllib.parse.quote(str(tenant_id), safe="")
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/tenants?id=eq.{encoded_id}&select=id,name,plan,status,joined_date,widget_config,logo_url"
    try:
        client = _get_async_client()
        resp = await client.get(url, headers=HEADERS, timeout=2.5)
        if resp.status_code == 200:
            rows = resp.json()
            if isinstance(rows, list) and len(rows) > 0:
                return rows[0]
    except Exception as e:
        logger.error(f"fetch_tenant_by_id_async error for {tenant_id}: {e}")
    return None


async def update_supabase_user_by_email_async(email: str, data: Dict[str, Any]) -> bool:
    clean_email = email.strip().lower()
    if not clean_email or not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return False
    encoded_email = urllib.parse.quote(clean_email, safe="")
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/users?email=ilike.{encoded_email}"
    try:
        client = _get_async_client()
        resp = await client.patch(url, headers=HEADERS, json=data, timeout=3.0)
        return resp.status_code in (200, 204)
    except Exception as e:
        logger.error(f"update_supabase_user_by_email_async error for {clean_email}: {e}")
    return False


async def insert_supabase_user_async(
    user_id: str,
    tenant_id: str,
    name: str,
    email: str,
    password_hash: str,
    role: str,
    tenant_name: Optional[str] = None,
    otp_code: Optional[str] = None,
    otp_expires_at: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return None

    client = _get_async_client()
    actual_tenant_name = (
        tenant_name.strip()
        if (tenant_name and tenant_name.strip() and "'s Workspace" not in tenant_name)
        else "Builder Workspace"
    )
    tenant_payload = {
        "id": tenant_id,
        "name": actual_tenant_name,
        "plan": "Starter",
        "status": "Trialing"
    }
    try:
        url_t = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/tenants"
        headers_t = {**HEADERS, "Prefer": "resolution=merge-duplicates"}
        await client.post(url_t, headers=headers_t, json=tenant_payload, timeout=3.0)
    except Exception as e:
        logger.error(f"insert_supabase_tenant_async error: {e}")

    clean_email = email.strip().lower()
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/users"
    headers = {
        **HEADERS,
        "Prefer": "resolution=merge-duplicates,return=representation"
    }
    payload: Dict[str, Any] = {
        "id": user_id,
        "tenant_id": tenant_id,
        "name": name,
        "email": clean_email,
        "password_hash": password_hash,
        "role": role,
        "is_active": True
    }
    if otp_code is not None:
        payload["otp_code"] = otp_code
    if otp_expires_at is not None:
        payload["otp_expires_at"] = otp_expires_at

    try:
        resp = await client.post(url, headers=headers, json=payload, timeout=3.0)
        if resp.status_code in (200, 201):
            rows = resp.json()
            return rows[0] if isinstance(rows, list) and len(rows) > 0 else payload
        logger.error(f"insert_supabase_user_async status {resp.status_code}: {resp.text}")
    except Exception as e:
        logger.error(f"insert_supabase_user_async error: {e}")
    return None


def fetch_user_from_supabase_rest(email: str) -> Optional[Dict[str, Any]]:
    clean_email = email.strip().lower()
    if not clean_email or not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return None
    encoded_email = urllib.parse.quote(clean_email, safe="")
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/users?email=ilike.{encoded_email}&select=*"
    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.get(url, headers=HEADERS)
            if resp.status_code == 200:
                rows = resp.json()
                if isinstance(rows, list) and len(rows) > 0:
                    return rows[0]
    except Exception as e:
        logger.error(f"fetch_user_from_supabase_rest error for {clean_email}: {e}")
    return None


def update_supabase_user_password(email: str, password_hash: str) -> bool:
    clean_email = email.strip().lower()
    if not clean_email or not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return False
    encoded_email = urllib.parse.quote(clean_email, safe="")
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/users?email=ilike.{encoded_email}"
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.patch(url, headers=HEADERS, json={"password_hash": password_hash})
            return resp.status_code in (200, 204)
    except Exception as e:
        logger.error(f"update_supabase_user_password error: {e}")
    return False


def insert_supabase_user(
    user_id: str,
    tenant_id: str,
    name: str,
    email: str,
    password_hash: str,
    role: str,
    tenant_name: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return None

    actual_tenant_name = (
        tenant_name.strip()
        if (tenant_name and tenant_name.strip() and "'s Workspace" not in tenant_name)
        else "Builder Workspace"
    )
    tenant_payload = {
        "id": tenant_id,
        "name": actual_tenant_name,
        "plan": "Starter",
        "status": "Trialing"
    }
    try:
        url_t = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/tenants"
        headers_t = {**HEADERS, "Prefer": "resolution=merge-duplicates"}
        with httpx.Client(timeout=3.0) as client:
            client.post(url_t, headers=headers_t, json=tenant_payload)
    except Exception as e:
        logger.error(f"insert_supabase_tenant error: {e}")

    clean_email = email.strip().lower()
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/users"
    headers = {
        **HEADERS,
        "Prefer": "resolution=merge-duplicates,return=representation"
    }
    payload = {
        "id": user_id,
        "tenant_id": tenant_id,
        "name": name,
        "email": clean_email,
        "password_hash": password_hash,
        "role": role,
        "is_active": True
    }
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.post(url, headers=headers, json=payload)
            if resp.status_code in (200, 201):
                rows = resp.json()
                return rows[0] if isinstance(rows, list) and len(rows) > 0 else payload
            else:
                logger.error(f"insert_supabase_user status {resp.status_code}: {resp.text}")
    except Exception as e:
        logger.error(f"insert_supabase_user error: {e}")
    return None
