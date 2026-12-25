import asyncio
import httpx

API_BASE = "http://127.0.0.1:8000/api/v1/ai"

async def test_category_coexistence():
    async with httpx.AsyncClient(timeout=30.0) as client:
        print("\n--- 1. Clearing previous test documents ---")
        await client.post(f"{API_BASE}/documents/clear")

        print("\n--- 2. Uploading Document 1 (brochure) ---")
        files_1 = {'file': ('brochure_v1.pdf', b"%PDF-1.4 Brochure Version 1", 'application/pdf')}
        data_1 = {'title': 'Project Brochure 2026', 'category': 'brochure'}
        res_1 = await client.post(f"{API_BASE}/documents/upload", files=files_1, data=data_1)
        assert res_1.status_code == 200, f"Upload 1 failed: {res_1.text}"
        doc_1 = res_1.json()
        print(f"Uploaded Doc 1: ID={doc_1['id']}, Title={doc_1['title']}, Category={doc_1['category']}")

        print("\n--- 3. Uploading Document 2 (floor_plans) ---")
        files_2 = {'file': ('floor_plans_v1.pdf', b"%PDF-1.4 Architectural Floor Plans", 'application/pdf')}
        data_2 = {'title': 'Master Floor Plans 2026', 'category': 'floor_plans'}
        res_2 = await client.post(f"{API_BASE}/documents/upload", files=files_2, data=data_2)
        assert res_2.status_code == 200, f"Upload 2 failed: {res_2.text}"
        doc_2 = res_2.json()
        print(f"Uploaded Doc 2: ID={doc_2['id']}, Title={doc_2['title']}, Category={doc_2['category']}")

        print("\n--- 4. Verifying Co-existence of both categories ---")
        res_list = await client.get(f"{API_BASE}/documents")
        docs = res_list.json()
        print(f"Total documents present: {len(docs)}")
        categories_present = [d['category'] for d in docs]
        print(f"Categories present: {categories_present}")
        assert len(docs) == 2, f"Expected 2 documents, found {len(docs)}"
        assert 'brochure' in categories_present
        assert 'floor_plans' in categories_present

        print("\n--- 5. Uploading Document 3 (Replacement for brochure category) ---")
        files_3 = {'file': ('brochure_v2.pdf', b"%PDF-1.4 Updated Brochure Version 2", 'application/pdf')}
        data_3 = {'title': 'Updated Project Brochure v2', 'category': 'brochure'}
        res_3 = await client.post(f"{API_BASE}/documents/upload", files=files_3, data=data_3)
        assert res_3.status_code == 200, f"Upload 3 failed: {res_3.text}"
        doc_3 = res_3.json()
        print(f"Uploaded Doc 3 (Replacement): ID={doc_3['id']}, Title={doc_3['title']}, Category={doc_3['category']}")

        print("\n--- 6. Verifying brochure replaced while floor_plans untouched ---")
        res_list_after = await client.get(f"{API_BASE}/documents")
        docs_after = res_list_after.json()
        print(f"Total documents present after update: {len(docs_after)}")
        for d in docs_after:
            print(f" - [{d['category']}] Title: {d['title']} (ID: {d['id']})")
        
        assert len(docs_after) == 2, f"Expected 2 documents, found {len(docs_after)}"
        brochure_doc = next(d for d in docs_after if d['category'] == 'brochure')
        floor_plan_doc = next(d for d in docs_after if d['category'] == 'floor_plans')

        assert brochure_doc['title'] == 'Updated Project Brochure v2'
        assert floor_plan_doc['title'] == 'Master Floor Plans 2026'

        print("\n✅ All Category Co-existence & Replacement Tests Passed Successfully!\n")

if __name__ == "__main__":
    asyncio.run(test_category_coexistence())
