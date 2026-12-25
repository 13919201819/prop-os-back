import asyncio
import uuid
import traceback
from app.db.session import AsyncSessionLocal
from app.services.hybrid_rag_service import ingest_document

async def test():
    async with AsyncSessionLocal() as db:
        try:
            print("Starting test document ingestion...")
            tenant_uuid = uuid.uuid4()
            res = await ingest_document(
                db=db,
                tenant_id=tenant_uuid,
                title="Test Persistence Doc",
                filename="test_persistence.txt",
                content="This is a test document to verify PostgreSQL commit."
            )
            print("Ingest result:", res)
        except Exception as e:
            print("EXCEPTION OCCURRED:")
            traceback.print_exc()

if __name__ == '__main__':
    asyncio.run(test())
