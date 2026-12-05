"""
MCP API Test Suite for AcmeBankCard

Tests all MCP endpoints with different roles to verify:
- Role-based tool access control
- Tool invocation with proper authorization
- Admin-only endpoints
- Customer data isolation
"""

import requests
import json

BASE_URL = "https://nonvalorous-nondelineative-gabriele.ngrok-free.dev/"

# Test credentials for each role
TEST_USERS = {
    "admin": {"username": "admin", "password": "Admin@123"},
    "supervisor": {"username": "supervisor1", "password": "Supervisor@123"},
    "support": {"username": "support1", "password": "Support@123"},
    "customer": {"username": "customer1", "password": "Customer@123"}
}

# Track test results
passed_tests = 0
failed_tests = 0


def print_header(text):
    """Print a formatted test section header"""
    print("\n" + "=" * 80)
    print(f"  {text}")
    print("=" * 80)


def print_test(test_name, passed, details=""):
    """Print test result"""
    global passed_tests, failed_tests
    
    if passed:
        print(f"✅ PASS: {test_name}")
        passed_tests += 1
    else:
        print(f"❌ FAIL: {test_name}")
        if details:
            print(f"   Details: {details}")
        failed_tests += 1


def login(username, password):
    """Login and return JWT token"""
    try:
        response = requests.post(
            f"{BASE_URL}/auth/login",
            json={"username": username, "password": password}
        )
        
        if response.status_code == 200:
            return response.json()["access_token"]
        else:
            print(f"❌ Login failed for {username}: {response.text}")
            return None
    except Exception as e:
        print(f"❌ Login exception for {username}: {str(e)}")
        return None


def test_health_check():
    """Test public health endpoint (no auth required)"""
    print_header("TEST 1: Health Check (Public Endpoint)")
    
    try:
        response = requests.get(f"{BASE_URL}/mcp/health")
        
        if response.status_code == 200:
            data = response.json()
            print(f"Response: {json.dumps(data, indent=2)}")
            
            passed = (
                data.get("status") == "ok" and
                data.get("service") == "AcmeBankCard MCP" and
                data.get("version") == "1.0.0"
            )
            print_test("Health check returns correct data", passed)
        else:
            print_test("Health check endpoint", False, f"Status: {response.status_code}")
    
    except Exception as e:
        print_test("Health check endpoint", False, str(e))


def test_get_tools_for_role(role_name, username, password):
    """Test GET /mcp/tools for a specific role"""
    print_header(f"TEST 2.{role_name.upper()}: Get Tools for {role_name.upper()}")
    
    token = login(username, password)
    if not token:
        print_test(f"Login as {role_name}", False)
        return
    
    print_test(f"Login as {role_name}", True)
    
    try:
        headers = {"Authorization": f"Bearer {token}"}
        response = requests.get(f"{BASE_URL}/mcp/tools", headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            print(f"Role: {data.get('role')}")
            print(f"Tool Count: {data.get('tool_count')}")
            print(f"Tools: {[t['function']['name'] for t in data.get('tools', [])]}")
            
            print_test(f"Get tools for {role_name}", True)
            return data
        else:
            print_test(f"Get tools for {role_name}", False, f"Status: {response.status_code}")
            return None
    
    except Exception as e:
        print_test(f"Get tools for {role_name}", False, str(e))
        return None


def test_invoke_tool(role_name, username, password, tool_name, arguments):
    """Test POST /mcp/invoke for a specific role and tool"""
    print_header(f"TEST 3.{role_name.upper()}: Invoke Tool '{tool_name}' as {role_name.upper()}")
    
    token = login(username, password)
    if not token:
        print_test(f"Login as {role_name}", False)
        return
    
    try:
        headers = {"Authorization": f"Bearer {token}"}
        payload = {
            "tool_name": tool_name,
            "arguments": arguments,
            "conversation_id": f"test_{role_name}"
        }
        
        response = requests.post(f"{BASE_URL}/mcp/invoke", json=payload, headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            print(f"Tool: {data.get('tool_name')}")
            print(f"Executed by: {data.get('executed_by')} ({data.get('role')})")
            print(f"Result: {json.dumps(data.get('result'), indent=2)[:200]}...")
            
            print_test(f"Invoke {tool_name} as {role_name}", True)
            return data
        else:
            print_test(f"Invoke {tool_name} as {role_name}", False, 
                      f"Status: {response.status_code}, Response: {response.text}")
            return None
    
    except Exception as e:
        print_test(f"Invoke {tool_name} as {role_name}", False, str(e))
        return None


def test_unauthorized_tool_access():
    """Test that support agent CANNOT invoke admin-only tool"""
    print_header("TEST 4: Unauthorized Tool Access (Support Agent → Admin Tool)")
    
    token = login("support1", "Support@123")
    if not token:
        print_test("Login as support agent", False)
        return
    
    try:
        headers = {"Authorization": f"Bearer {token}"}
        payload = {
            "tool_name": "get_audit_logs",  # Admin-only tool
            "arguments": {"limit": 5}
        }
        
        response = requests.post(f"{BASE_URL}/mcp/invoke", json=payload, headers=headers)
        
        # Should get 403 Forbidden
        if response.status_code == 403:
            print(f"Response: {response.json()}")
            print_test("Support agent blocked from admin tool", True)
        else:
            print_test("Support agent blocked from admin tool", False, 
                      f"Expected 403, got {response.status_code}")
    
    except Exception as e:
        print_test("Support agent blocked from admin tool", False, str(e))


def test_customer_data_isolation():
    """Test that customer1 CANNOT access customer2's data"""
    print_header("TEST 5: Customer Data Isolation")
    
    token = login("customer1", "Customer@123")
    if not token:
        print_test("Login as customer1", False)
        return
    
    try:
        headers = {"Authorization": f"Bearer {token}"}
        
        # customer1 is linked to customer_id=2 (Amit Singh)
        # Try to request customer_id=1 (should be ignored and return customer1's own data)
        payload = {
            "tool_name": "get_customer_profile",
            "arguments": {"customer_id": 1}  # Requesting different customer
        }
        
        response = requests.post(f"{BASE_URL}/mcp/invoke", json=payload, headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            result = data.get("result", {})
            
            # Check if the returned data is for customer1 (customer_id=2), not customer_id=1
            # The tool should ignore the requested customer_id and use actor.customer_id
            if isinstance(result, dict):
                returned_customer_id = result.get("customer_id") or result.get("id")
                
                # customer1 should get their own data (customer_id=2), not customer_id=1
                if returned_customer_id == 2:
                    print(f"✓ Customer1 received their own data (customer_id={returned_customer_id})")
                    print(f"  Requested customer_id=1 was correctly ignored")
                    print_test("Customer data isolation enforced", True)
                elif returned_customer_id == 1:
                    print(f"✗ Customer1 received customer_id=1 data (security breach!)")
                    print_test("Customer data isolation enforced", False,
                              "Customer accessed another customer's data")
                else:
                    print(f"? Unexpected customer_id: {returned_customer_id}")
                    print_test("Customer data isolation enforced", False,
                              f"Unexpected result: {result}")
            elif "error" in result or "access denied" in str(result).lower():
                # Also acceptable - explicit denial
                print(f"Result: {result}")
                print_test("Customer data isolation enforced", True)
            else:
                print_test("Customer data isolation enforced", False,
                          f"Unexpected result format: {result}")
        else:
            # Any non-200 response means blocked (also acceptable)
            print(f"Request blocked with status {response.status_code}")
            print_test("Customer data isolation enforced", True)
    
    except Exception as e:
        print_test("Customer data isolation enforced", False, str(e))


def test_admin_roles_endpoint():
    """Test that only admin can access /mcp/roles endpoint"""
    print_header("TEST 6: Admin-Only Roles Endpoint")
    
    # Test 6a: Admin should succeed
    admin_token = login("admin", "Admin@123")
    if admin_token:
        try:
            headers = {"Authorization": f"Bearer {admin_token}"}
            response = requests.get(f"{BASE_URL}/mcp/roles", headers=headers)
            
            if response.status_code == 200:
                data = response.json()
                print(f"Roles returned: {list(data.get('roles', {}).keys())}")
                print_test("Admin can access /mcp/roles", True)
            else:
                print_test("Admin can access /mcp/roles", False, 
                          f"Status: {response.status_code}")
        except Exception as e:
            print_test("Admin can access /mcp/roles", False, str(e))
    
    # Test 6b: Support agent should be blocked
    support_token = login("support1", "Support@123")
    if support_token:
        try:
            headers = {"Authorization": f"Bearer {support_token}"}
            response = requests.get(f"{BASE_URL}/mcp/roles", headers=headers)
            
            if response.status_code == 403:
                print(f"Support agent blocked: {response.json()}")
                print_test("Support agent blocked from /mcp/roles", True)
            else:
                print_test("Support agent blocked from /mcp/roles", False,
                          f"Expected 403, got {response.status_code}")
        except Exception as e:
            print_test("Support agent blocked from /mcp/roles", False, str(e))


def main():
    """Run all MCP API tests"""
    print("\n" + "🧪" * 40)
    print("  ACMEBANK CARD - MCP API TEST SUITE")
    print("🧪" * 40)
    
    # Test 1: Health check
    test_health_check()
    
    # Test 2: Get tools for each role
    test_get_tools_for_role("admin", "admin", "Admin@123")
    test_get_tools_for_role("supervisor", "supervisor1", "Supervisor@123")
    test_get_tools_for_role("support", "support1", "Support@123")
    test_get_tools_for_role("customer", "customer1", "Customer@123")
    
    # Test 3: Invoke tools for each role
    test_invoke_tool("admin", "admin", "Admin@123", 
                     "get_customer_profile", {"customer_id": 1})
    
    test_invoke_tool("supervisor", "supervisor1", "Supervisor@123",
                     "get_customer_cards", {"customer_id": 2})
    
    test_invoke_tool("support", "support1", "Support@123",
                     "get_customer_profile", {"customer_id": 1})
    
    # Customer test - customer1 is customer_id=2, requesting their own profile
    test_invoke_tool("customer", "customer1", "Customer@123",
                     "get_customer_profile", {"customer_id": 2})
    
    # Test 4: Unauthorized access
    test_unauthorized_tool_access()
    
    # Test 5: Customer data isolation
    test_customer_data_isolation()
    
    # Test 6: Admin-only endpoint
    test_admin_roles_endpoint()
    
    # Print summary
    print("\n" + "=" * 80)
    print("  TEST SUMMARY")
    print("=" * 80)
    print(f"✅ Passed: {passed_tests}")
    print(f"❌ Failed: {failed_tests}")
    print(f"📊 Total:  {passed_tests + failed_tests}")
    print("=" * 80 + "\n")
    
    if failed_tests == 0:
        print("🎉 All tests passed!")
    else:
        print(f"⚠️  {failed_tests} test(s) failed. Please review the output above.")


if __name__ == "__main__":
    main()
