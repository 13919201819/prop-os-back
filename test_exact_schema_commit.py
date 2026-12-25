import asyncio
import uuid
import httpx
from app.core.config import settings

HEADERS = {
    "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
    "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

async def test():
    url_doc = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/project_documents"
    url_chunk = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/document_vector_chunks"
    url_proj = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/projects?select=id,tenant_id"
    
    async with httpx.AsyncClient(timeout=5.0) as client:
        r_proj = await client.get(url_proj, headers=HEADERS)
        projects = r_proj.json()
        project_id = projects[0]["id"]
        tenant_id = projects[0]["tenant_id"]

        for status_val in ["Active", "Indexed", "Processed", "Ready", "PROCESSED"]:
            doc_id = str(uuid.uuid4())
            doc_payload = {
                "id": doc_id,
                "project_id": project_id,
                "tenant_id": tenant_id,
                "name": f"Spec Test {status_val}",
                "category": "Brochure",
                "file_url": "https://example.com/spec.pdf",
                "file_size_str": "3.8 MB",
                "status": status_val,
                "vector_chunks_count": 1
            }

            r1 = await client.post(url_doc, headers=HEADERS, json=doc_payload)
            print(f"Status '{status_val}': {r1.status_code}")
            if r1.status_code in (200, 201):
                print(f"SUCCESS with status='{status_val}'!")
                chunk_payload = {
                    "id": str(uuid.uuid4()),
                    "project_id": project_id,
                    "tenant_id": tenant_id,
                    "document_id": doc_id,
                    "chunk_index": 0,
                    "content_text": "DLF Cyber City floor plans, pricing, amenities, and possession date."
                }
                r2 = await client.post(url_chunk, headers=HEADERS, json=chunk_payload)
                print(f"Chunk POST Status: {r2.status_code} {r2.text}")
                break

if __name__ == '__main__':
    asyncio.run(test())
