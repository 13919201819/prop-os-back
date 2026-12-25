import asyncio
import uuid
import json
import httpx
from app.core.config import settings
from app.services.hybrid_rag_service import ingest_document

HEADERS = {
    "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
    "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}"
}

async def test():
    print("Testing End-to-End Document Ingestion & Database Persistence...")
    url_proj = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/projects?select=id,tenant_id"
    
    async with httpx.AsyncClient(timeout=5.0) as client:
        r_proj = await client.get(url_proj, headers=HEADERS)
        projects = r_proj.json()
        project_id = uuid.UUID(projects[0]["id"])
        tenant_id = uuid.UUID(projects[0]["tenant_id"])

    res = await ingest_document(
        db=None,
        tenant_id=tenant_id,
        project_id=project_id,
        title="DLF Cyber City Premium Brochure",
        filename="dlf_cyber_city_premium.pdf",
        content="DLF Cyber City 3 BHK is priced at 1.45 Cr (1,550 sq ft). Possession in December 2027. RERA: PRM/DLF/2026/99. Loan approvals from HDFC & ICICI at 8.25%."
    )
    print("Ingestion Result:", res)

    # Verify rows exist in Supabase REST DB
    url_docs = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/project_documents?tenant_id=eq.{tenant_id}"
    url_chunks = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/document_vector_chunks?tenant_id=eq.{tenant_id}"

    async with httpx.AsyncClient(timeout=5.0) as client:
        r_docs = await client.get(url_docs, headers=HEADERS)
        r_chunks = await client.get(url_chunks, headers=HEADERS)

        docs = r_docs.json()
        chunks = r_chunks.json()

        print(f"\n✅ Verified {len(docs)} documents stored in PostgreSQL table 'project_documents':")
        for d in docs[:3]:
            print(f"  - Document ID: {d['id']} | Name: {d['name']} | Status: {d['status']} | Size: {d['file_size_str']}")

        print(f"\n✅ Verified {len(chunks)} vector chunks stored in PostgreSQL table 'document_vector_chunks':")
        for c in chunks[:3]:
            print(f"  - Chunk ID: {c['id']} | Doc ID: {c['document_id']} | Text: {c['content_text'][:70]}...")

if __name__ == '__main__':
    asyncio.run(test())
