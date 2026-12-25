import asyncio
import uuid
import httpx
from app.core.config import settings
from app.services.hybrid_rag_service import chunk_text_advanced, generate_rag_answer_with_nemotron
from app.services.redis_memory_service import add_message_to_memory, get_conversation_memory

HEADERS = {
    "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
    "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}"
}

async def test():
    print("==================================================")
    print("1. Testing Sliding Window Chunking (20-50 Overlap)")
    print("==================================================")
    sample_text = " ".join([f"Word{i}" for i in range(1, 700)])
    chunks = chunk_text_advanced(sample_text, window_words=300, overlap_words=35)
    print(f"Total chunks produced from 700 words: {len(chunks)}")
    for idx, c in enumerate(chunks):
        words = c["content"].split()
        print(f"  - Chunk {idx+1}: {len(words)} words | Starts with: {' '.join(words[:4])} ... Ends with: {' '.join(words[-4:])}")

    print("\n==================================================")
    print("2. Testing Redis / In-Memory Session Memory")
    print("==================================================")
    session_id = f"test_session_{uuid.uuid4()}"
    await add_message_to_memory(session_id, "user", "What is the price of 3 BHK in DLF Cyber City?")
    await add_message_to_memory(session_id, "assistant", "The 3 BHK configuration is priced at 1.45 Cr (1,550 sq ft).")
    
    memory = await get_conversation_memory(session_id)
    print(f"Retrieved memory turns for session '{session_id}': {len(memory)}")
    for m in memory:
        print(f"  [{m['role']}]: {m['content']}")

    print("\n==================================================")
    print("3. Testing 10 Core System Rules & HITL Escalation")
    print("==================================================")
    url_proj = f"{settings.SUPABASE_URL.rstrip('/')}/rest/v1/projects?select=id,tenant_id"
    async with httpx.AsyncClient(timeout=5.0) as client:
        r_proj = await client.get(url_proj, headers=HEADERS)
        projects = r_proj.json()
        tenant_id = uuid.UUID(projects[0]["tenant_id"])

    # Test 3.1: Missing Context Rule 1 ("I don't have that information available.")
    res1 = await generate_rag_answer_with_nemotron(
        db=None,
        tenant_id=tenant_id,
        user_message="What is the exact height of the swimming pool depth in meters?",
        session_id=session_id
    )
    print("\n[Query 1 - Missing Details]:", res1["reply"])
    print("HITL Escalated:", res1["hitl_escalated"])

    # Test 3.2: Buying Intent Rule 8 ("Would you like me to arrange a site visit?")
    res2 = await generate_rag_answer_with_nemotron(
        db=None,
        tenant_id=tenant_id,
        user_message="I want to book a site visit for 3 BHK this Saturday.",
        session_id=session_id
    )
    print("\n[Query 2 - Buying Intent]:", res2["reply"])
    print("HITL Escalated:", res2["hitl_escalated"])

if __name__ == '__main__':
    asyncio.run(test())
