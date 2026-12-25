import urllib.request
import json

BASE_URL = "http://127.0.0.1:8000/api/v1"
TEST_TENANT_ID = "11111111-1111-1111-1111-111111111111"

def test_endpoint(name, path):
    url = f"{BASE_URL}{path}"
    print(f"Testing {name}: {url}")
    try:
        req = urllib.request.Request(url, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read().decode())
            print(f"✅ [{resp.status}] {name} returned:")
            print(json.dumps(data, indent=2)[:300])
            print("...\n")
            return data
    except Exception as e:
        print(f"❌ {name} failed: {e}\n")
        return None

if __name__ == "__main__":
    print("--- VERIFYING DYNAMIC TENANT DB APIS ---\n")
    test_endpoint("Dashboard Metrics", f"/analytics/dashboard-metrics?tenant_id={TEST_TENANT_ID}")
    test_endpoint("Executive Leaderboard", f"/analytics/executive-leaderboard?tenant_id={TEST_TENANT_ID}")
    test_endpoint("Lead Channel Analytics", f"/analytics/lead-channel-analytics?tenant_id={TEST_TENANT_ID}")
    test_endpoint("Projects List", f"/projects?tenant_id={TEST_TENANT_ID}")
    test_endpoint("Leads List", f"/leads?tenant_id={TEST_TENANT_ID}")
    test_endpoint("Team Executives", f"/team?tenant_id={TEST_TENANT_ID}")
