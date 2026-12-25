import asyncio
import sys
import uuid
import os

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

# Ensure backend path is in sys.path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from app.db.session import AsyncSessionLocal
from app.services.hybrid_rag_service import generate_rag_answer_with_nemotron, generate_rag_stream_with_nemotron
from app.services.redis_memory_service import clear_session_memory

async def run_test():
    session_id = f"test_session_{uuid.uuid4()}"
    tenant_id = uuid.UUID("4ed8bb2f-5a33-4a22-84ed-feea10232039")

    await clear_session_memory(session_id)

    queries = [
        "Price detail for 4 BHK",
        "not penthouse , normal flat",
        "in 3",
        "what is the possession date",
        "whats is the address",
        "does it have swimming pool"
    ]

    print(f"=== Running STM & HITL Verification for Session {session_id} ===")

    async with AsyncSessionLocal() as db:
        for i, q in enumerate(queries, 1):
            print(f"\n--- Turn {i}: User: '{q}' ---")
            tokens = []
            async for chunk in generate_rag_stream_with_nemotron(db, tenant_id, q, session_id=session_id):
                if chunk.startswith("data: "):
                    data_str = chunk[6:].strip()
                    if data_str != "[DONE]":
                        import json
                        try:
                            parsed = json.loads(data_str)
                            if parsed.get("type") == "token":
                                tokens.append(parsed.get("token", ""))
                        except Exception:
                            pass
            reply = "".join(tokens).strip()
            print(f"Bot: {reply}")

            # Verify Turn 3 ("in 3") does NOT trigger 10-digit mobile number error
            if q == "in 3":
                assert "Please provide a valid 10-digit mobile number" not in reply, "FAIL: False HITL Phone Validation Triggered!"
                assert "3 BHK" in reply or "1.25 Cr" in reply or "1450" in reply, f"FAIL: STM Context resolution failed for 'in 3'. Got reply: {reply}"
                print(">>> SUCCESS: Turn 3 ('in 3') correctly resolved 3 BHK context without phone validation false trigger!")

            if q == "what is the possession date":
                assert "Possession" in reply or "2027" in reply or "Under Construction" in reply, f"FAIL: Possession date missing in {reply}"
                print(">>> SUCCESS: Turn 4 ('possession date') returned status & possession date!")

            if q == "whats is the address":
                assert "Golf Course Road" in reply or "Sector 54" in reply or "Gurgaon" in reply or "Location" in reply, f"FAIL: Location address missing in {reply}"
                print(">>> SUCCESS: Turn 5 ('address') returned project location address!")

            if q == "does it have swimming pool":
                assert "Pool" in reply or "Amenities" in reply or "Clubhouse" in reply, f"FAIL: Amenities missing in {reply}"
                print(">>> SUCCESS: Turn 6 ('swimming pool') returned luxury amenities!")

    await clear_session_memory(session_id)
    print("\n==========================================")
    print("ALL STM & HITL CONVERSATION TESTS PASSED!")
    print("==========================================")

if __name__ == "__main__":
    asyncio.run(run_test())
