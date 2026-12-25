import asyncio
import json
import uuid
import httpx
from app.core.config import settings

HEADERS = {
    "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
    "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

async def check():
    url_doc = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/project_documents"
    url_chunk = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/document_vector_chunks"
    
    tenant_id = "11111111-1111-1111-1111-111111111111"
    doc_id = str(uuid.uuid4())

    doc_payload = {
        "id": doc_id,
        "tenant_id": tenant_id,
        "title": "DLF Cyber City Master Spec 2026",
        "filename": "dlf_cyber_city_spec.pdf",
        "status": "PROCESSED"
    }

    async with httpx.AsyncClient(timeout=5.0) as client:
        r1 = await client.post(url_doc, headers=HEADERS, json=doc_payload)
        print("=== project_documents POST result ===")
        print(r1.status_code, r1.text)

        if r1.status_code in (200, 201):
            chunk_payload = {
                "id": str(uuid.uuid4()),
                "tenant_id": tenant_id,
                "document_id": doc_id,
                "chunk_index": 0,
                "content": "DLF Cyber City floor plans, pricing, amenities, and possession date.",
                "embedding": [0.01] * 256,
                "metadata_json": {"title": "DLF Cyber City Master Spec 2026", "filename": "dlf_cyber_city_spec.pdf"}
            }
            r2 = await client.post(url_chunk, headers=HEADERS, json=chunk_payload)
            print("\n=== document_vector_chunks POST result ===")
            print(r2.status_code, r2.text)

if __name__ == '__main__':
    asyncio.run(check())
