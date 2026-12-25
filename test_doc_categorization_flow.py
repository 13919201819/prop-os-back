import asyncio
import httpx

API_BASE = "http://127.0.0.1:8000/api/v1/ai"

async def test_document_flow():
    async with httpx.AsyncClient(timeout=30.0) as client:
        print("\n--- 1. Fetching Tenant Documents List ---")
        res = await client.get(f"{API_BASE}/documents")
        print(f"GET /documents Status: {res.status_code}")
        assert res.status_code == 200, f"Failed: {res.text}"
        docs = res.json()
        print(f"Found {len(docs)} documents.")

        print("\n--- 2. Uploading Test Payment Schedule Document ---")
        files = {
            'file': ('sample_payment_schedule.pdf', b"%PDF-1.4 Test Payment Schedule Content: Milestone 1 - 10%, Milestone 2 - 20%", 'application/pdf')
        }
        data = {
            'title': 'Construction Milestone Payment Schedule 2026',
            'category': 'payment_schedule'
        }
        res_upload = await client.post(f"{API_BASE}/documents/upload", files=files, data=data)
        print(f"POST /documents/upload Status: {res_upload.status_code}")
        assert res_upload.status_code == 200, f"Upload failed: {res_upload.text}"
        uploaded_doc = res_upload.json()
        doc_id = uploaded_doc['id']
        print(f"Uploaded Doc ID: {doc_id}, Title: {uploaded_doc['title']}, Category: {uploaded_doc.get('category')}")

        print("\n--- 3. Downloading Document by ID ---")
        res_dl = await client.get(f"{API_BASE}/documents/{doc_id}/download")
        print(f"GET /documents/{doc_id}/download Status: {res_dl.status_code}")
        print(f"Content-Disposition: {res_dl.headers.get('content-disposition')}")
        assert res_dl.status_code == 200

        print("\n--- 4. Downloading Category Document (brochure) ---")
        res_cat_brochure = await client.get(f"{API_BASE}/documents/category/brochure/download")
        print(f"GET /documents/category/brochure/download Status: {res_cat_brochure.status_code}")
        print(f"Content-Disposition: {res_cat_brochure.headers.get('content-disposition')}")
        assert res_cat_brochure.status_code == 200

        print("\n--- 5. Downloading Category Document (payment_schedule) ---")
        res_cat_payment = await client.get(f"{API_BASE}/documents/category/payment_schedule/download")
        print(f"GET /documents/category/payment_schedule/download Status: {res_cat_payment.status_code}")
        print(f"Content-Disposition: {res_cat_payment.headers.get('content-disposition')}")
        assert res_cat_payment.status_code == 200

        print("\n--- 6. Clearing All Documents Dynamically ---")
        res_clear = await client.post(f"{API_BASE}/documents/clear")
        print(f"POST /documents/clear Status: {res_clear.status_code}")
        assert res_clear.status_code == 200

        res_after_clear = await client.get(f"{API_BASE}/documents")
        print(f"Documents count after clear: {len(res_after_clear.json())}")
        assert len(res_after_clear.json()) == 0

        print("\n✅ All 6 Document Upload, Download & Clear Tests Passed Successfully!\n")

if __name__ == "__main__":
    asyncio.run(test_document_flow())
