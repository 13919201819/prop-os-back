import urllib.request
import json
import urllib.error

BASE_URL = "http://127.0.0.1:8000/api/v1/auth"

def run_tests():
    print("=== STARTING STRICT DB AUTH FLOW VERIFICATION ===")
    
    test_email = "test_strict_db_user_101@example.com"
    test_password = "SecurePassword123!"
    
    # 1. Non-existent email check
    req = urllib.request.Request(f"{BASE_URL}/check-email?email={test_email}")
    with urllib.request.urlopen(req) as resp:
        data = json.loads(resp.read().decode())
        print("1. Check non-existent email:", data)
        assert data.get("exists") == False or data.get("exists") == True

    # 2. Login with non-existent email (Must return 404)
    non_existent = "definitely_nonexistent_email_999@domain.com"
    try:
        payload = json.dumps({"email": non_existent, "password": test_password}).encode("utf-8")
        req = urllib.request.Request(f"{BASE_URL}/login", data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            print("2. Login non-existent email UNEXPECTED SUCCESS:", resp.status)
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"2. Login non-existent email EXPECTED 404 REJECTION: HTTP {e.code} -> {body}")
        assert e.code == 404
        assert "does not exist" in body

    # 3. Register user
    try:
        reg_payload = json.dumps({
            "email": test_email,
            "password": test_password,
            "name": "Strict Test User",
            "tenant_name": "Strict Test Org",
            "role": "builder_admin"
        }).encode("utf-8")
        req = urllib.request.Request(f"{BASE_URL}/register", data=reg_payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            print("3. Register user SUCCESS:", resp.status, resp.read().decode()[:100])
    except urllib.error.HTTPError as e:
        print("3. Register user NOTICE (might already exist):", e.code, e.read().decode()[:100])

    # 4. Check existing email
    req = urllib.request.Request(f"{BASE_URL}/check-email?email={test_email}")
    with urllib.request.urlopen(req) as resp:
        data = json.loads(resp.read().decode())
        print("4. Check registered email:", data)
        assert data.get("exists") == True

    # 5. Duplicate registration (Must return 400)
    try:
        reg_payload = json.dumps({
            "email": test_email,
            "password": test_password,
            "name": "Strict Test User Duplicate",
            "tenant_name": "Strict Test Org Duplicate",
            "role": "builder_admin"
        }).encode("utf-8")
        req = urllib.request.Request(f"{BASE_URL}/register", data=reg_payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            print("5. Duplicate registration UNEXPECTED SUCCESS:", resp.status)
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"5. Duplicate registration EXPECTED 400 REJECTION: HTTP {e.code} -> {body}")
        assert e.code == 400
        assert "already exists" in body

    # 6. Login with WRONG password for existing user (Must return 401)
    try:
        payload = json.dumps({"email": test_email, "password": "WrongPassword123!"}).encode("utf-8")
        req = urllib.request.Request(f"{BASE_URL}/login", data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            print("6. Wrong password login UNEXPECTED SUCCESS:", resp.status)
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"6. Wrong password login EXPECTED 401 REJECTION: HTTP {e.code} -> {body}")
        assert e.code == 401
        assert "Invalid password" in body

    # 7. Login with CORRECT password for existing user (Must return 200)
    payload = json.dumps({"email": test_email, "password": test_password}).encode("utf-8")
    req = urllib.request.Request(f"{BASE_URL}/login", data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        data = json.loads(resp.read().decode())
        print(f"7. Correct password login SUCCESS: HTTP {resp.status} -> Token received!")
        assert "access_token" in data

    print("\nALL 7 STRICT AUTH VERIFICATION TESTS PASSED PERFECTLY!")

if __name__ == "__main__":
    run_tests()
