import asyncio
import uuid
from app.core.supabase_rest import insert_supabase_row, fetch_supabase_table, ensure_valid_tenant_id

async def test():
    print("Testing Supabase REST Persistence...")
    tenant_id = await ensure_valid_tenant_id()
    doc_id = str(uuid.uuid4())
    
    doc_payload = {
        "id": doc_id,
        "tenant_id": tenant_id,
        "title": "REST Test Document",
        "filename": "rest_test.pdf",
        "file_type": "application/pdf",
        "file_size": 2048576,
        "content": "This document was permanently inserted via Supabase REST API into project_documents.",
        "chunk_count": 1,
        "status": "PROCESSED"
    }

    inserted_doc = await insert_supabase_row("project_documents", doc_payload)
    print("Inserted Document Row:", inserted_doc)

    chunk_payload = {
        "id": str(uuid.uuid4()),
        "tenant_id": tenant_id,
        "document_id": doc_id,
        "chunk_index": 0,
        "content": "Chunk content from rest test document.",
        "embedding": [0.01] * 256,
        "metadata_json": {"title": "REST Test Document", "filename": "rest_test.pdf"}
    }

    inserted_chunk = await insert_supabase_row("document_vector_chunks", chunk_payload)
    print("Inserted Chunk Row:", inserted_chunk)

    fetched_docs = await fetch_supabase_table("project_documents", tenant_id=tenant_id)
    print("Fetched Documents from Supabase REST DB:", len(fetched_docs), "documents found.")

if __name__ == '__main__':
    asyncio.run(test())
