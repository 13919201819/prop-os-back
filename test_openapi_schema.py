import asyncio
import json
import httpx
from app.core.config import settings

HEADERS = {
    "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
    "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}"
}

async def check():
    url = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/"
    async with httpx.AsyncClient(timeout=5.0) as client:
        r = await client.get(url, headers=HEADERS)
        schema = r.json()
        
        definitions = schema.get("definitions", {})
        
        print("=== project_documents OpenAPI Schema ===")
        if "project_documents" in definitions:
            props = definitions["project_documents"].get("properties", {})
            for col_name, col_def in props.items():
                print(f"  {col_name}: {col_def.get('type')} ({col_def.get('format', '')})")
        else:
            print("Not found in definitions!")

        print("\n=== document_vector_chunks OpenAPI Schema ===")
        if "document_vector_chunks" in definitions:
            props = definitions["document_vector_chunks"].get("properties", {})
            for col_name, col_def in props.items():
                print(f"  {col_name}: {col_def.get('type')} ({col_def.get('format', '')})")
        else:
            print("Not found in definitions!")

if __name__ == '__main__':
    asyncio.run(check())
