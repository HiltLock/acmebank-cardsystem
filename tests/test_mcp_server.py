"""
MCP Server Test Suite for AcmeBankCard

Tests the full MCP (Model Context Protocol) server implementation including:
- JSON-RPC 2.0 protocol compliance
- Authentication and authorization
- Role-based access control
- Tool listing and execution
- Error handling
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

# Expected tool counts per role
EXPECTED_TOOL_COUNTS = {
    "ADMIN": 14,
    "SUPERVISOR": 11,
    "SUPPORT_AGENT": 8,
    "AUTHENTICATED_CUSTOMER": 6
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


def send_jsonrpc_request(method, params=None, token=None, request_id=1):
    """Send a JSON-RPC 2.0 request to the MCP server"""
    headers = {"Content-Type": "application/json"}
    
    if token:
        headers["Authorization"] = f"Bearer {token}"
    
    payload = {
        "jsonrpc": "2.0",
        "method": method,
        "params": params or {},
        "id": request_id
    }
    
    try:
        response = requests.post(
            f"{BASE_URL}/mcp/rpc",
            json=payload,
            headers=headers
        )
        return response
    except Exception as e:
        print(f"❌ Request exception: {str(e)}")
        return None


# ============================================================================
# TEST 1: Health Check
# ============================================================================

def test_health_check():
    """Test the public health endpoint"""
    print_header("TEST 1: Health Check")
    
    try:
        response = requests.get(f"{BASE_URL}/mcp/health")
        
        if response.status_code == 200:
            data = response.json()
            print(f"Response: {json.dumps(data, indent=2)}")
            
            passed = (
                data.get("status") == "ok" and
                data.get("service") == "AcmeBankCard MCP Server" and
                data.get("version") == "1.0.0" and
                data.get("protocol") == "2024-11-05" and
                "http" in data.get("transport", []) and
                "sse" in data.get("transport", [])
            )
            print_test("Health check returns correct data", passed)
        else:
            print_test("Health check endpoint", False, f"Status: {response.status_code}")
    
    except Exception as e:
        print_test("Health check endpoint", False, str(e))


# ============================================================================
# TEST 2: Initialize Handshake
# ============================================================================

def test_initialize():
    """Test the MCP initialize handshake (no auth required)"""
    print_header("TEST 2: Initialize Handshake")
    
    try:
        response = send_jsonrpc_request(
            method="initialize",
            params={
                "protocolVersion": "2024-11-05",
                "clientInfo": {
                    "name": "AcmeBankCard Test Client",
                    "version": "1.0.0"
                }
            }
        )
        
        if response and response.status_code == 200:
            data = response.json()
            print(f"Response: {json.dumps(data, indent=2)}")
            
            result = data.get("result", {})
            passed = (
                data.get("jsonrpc") == "2.0" and
                result.get("protocolVersion") == "2024-11-05" and
                result.get("serverInfo", {}).get("name") == "AcmeBankCard MCP Server" and
                "capabilities" in result
            )
            print_test("Initialize handshake successful", passed)
        else:
            print_test("Initialize handshake", False, f"Status: {response.status_code if response else 'No response'}")
    
    except Exception as e:
        print_test("Initialize handshake", False, str(e))


# ============================================================================
# TEST 3: Tools/List for Each Role
# ============================================================================

def test_tools_list_for_role(role_name, username, password, expected_count):
    """Test tools/list for a specific role"""
    print_header(f"TEST 3.{role_name.upper()}: Tools/List for {role_name.upper()}")
    
    token = login(username, password)
    if not token:
        print_test(f"Login as {role_name}", False)
        return
    
    print_test(f"Login as {role_name}", True)
    
    try:
        response = send_jsonrpc_request(
            method="tools/list",
            params={},
            token=token
        )
        
        if response and response.status_code == 200:
            data = response.json()
            result = data.get("result", {})
            tools = result.get("tools", [])
            
            print(f"Tool Count: {len(tools)}")
            print(f"Tools: {[t['name'] for t in tools]}")
            
            passed = (
                data.get("jsonrpc") == "2.0" and
                len(tools) == expected_count and
                all("name" in t and "description" in t and "inputSchema" in t for t in tools)
            )
            
            print_test(f"Tools/list for {role_name} returns {expected_count} tools", passed)
        else:
            print_test(f"Tools/list for {role_name}", False, 
                      f"Status: {response.status_code if response else 'No response'}")
    
    except Exception as e:
        print_test(f"Tools/list for {role_name}", False, str(e))


def test_all_roles_tools_list():
    """Test tools/list for all roles"""
    test_tools_list_for_role("admin", "admin", "Admin@123", EXPECTED_TOOL_COUNTS["ADMIN"])
    test_tools_list_for_role("supervisor", "supervisor1", "Supervisor@123", EXPECTED_TOOL_COUNTS["SUPERVISOR"])
    test_tools_list_for_role("support", "support1", "Support@123", EXPECTED_TOOL_COUNTS["SUPPORT_AGENT"])
    test_tools_list_for_role("customer", "customer1", "Customer@123", EXPECTED_TOOL_COUNTS["AUTHENTICATED_CUSTOMER"])


# ============================================================================
# TEST 4: Tools/Call Allowed Tool
# ============================================================================

def test_tools_call_allowed():
    """Test calling an allowed tool as admin"""
    print_header("TEST 4: Tools/Call Allowed Tool")
    
    token = login("admin", "Admin@123")
    if not token:
        print_test("Login as admin", False)
        return
    
    try:
        response = send_jsonrpc_request(
            method="tools/call",
            params={
                "name": "get_customer_profile",
                "arguments": {"customer_id": 1}
            },
            token=token
        )
        
        if response and response.status_code == 200:
            data = response.json()
            result = data.get("result", {})
            content = result.get("content", [])
            is_error = result.get("isError", False)
            
            print(f"Response: {json.dumps(data, indent=2)[:300]}...")
            
            passed = (
                data.get("jsonrpc") == "2.0" and
                len(content) > 0 and
                content[0].get("type") == "text" and
                not is_error
            )
            
            if passed:
                # Parse the tool result
                tool_result = json.loads(content[0]["text"])
                print(f"Tool Result: {json.dumps(tool_result, indent=2)}")
            
            print_test("Admin can call get_customer_profile", passed)
        else:
            print_test("Admin can call get_customer_profile", False,
                      f"Status: {response.status_code if response else 'No response'}")
    
    except Exception as e:
        print_test("Admin can call get_customer_profile", False, str(e))


# ============================================================================
# TEST 5: Tools/Call Blocked Tool
# ============================================================================

def test_tools_call_blocked():
    """Test that support agent cannot call admin-only tool"""
    print_header("TEST 5: Tools/Call Blocked Tool (Support → Admin Tool)")
    
    token = login("support1", "Support@123")
    if not token:
        print_test("Login as support agent", False)
        return
    
    try:
        response = send_jsonrpc_request(
            method="tools/call",
            params={
                "name": "get_audit_logs",  # Admin-only tool
                "arguments": {"limit": 5}
            },
            token=token
        )
        
        if response and response.status_code == 200:
            data = response.json()
            error = data.get("error")
            
            print(f"Response: {json.dumps(data, indent=2)}")
            
            # Should get error code -32002 (Forbidden)
            passed = (
                data.get("jsonrpc") == "2.0" and
                error is not None and
                error.get("code") == -32002
            )
            
            print_test("Support agent blocked from admin tool", passed)
        else:
            print_test("Support agent blocked from admin tool", False,
                      f"Status: {response.status_code if response else 'No response'}")
    
    except Exception as e:
        print_test("Support agent blocked from admin tool", False, str(e))


# ============================================================================
# TEST 6: Customer Data Isolation
# ============================================================================

def test_customer_data_isolation():
    """Test that customer1 cannot access customer5's data"""
    print_header("TEST 6: Customer Data Isolation")
    
    token = login("customer1", "Customer@123")
    if not token:
        print_test("Login as customer1", False)
        return
    
    try:
        # customer1 tries to access customer_id 5's cards
        response = send_jsonrpc_request(
            method="tools/call",
            params={
                "name": "get_customer_cards",
                "arguments": {"customer_id": 5}
            },
            token=token
        )
        
        if response and response.status_code == 200:
            data = response.json()
            result = data.get("result", {})
            content = result.get("content", [])
            
            if len(content) > 0:
                tool_result = json.loads(content[0]["text"])
                print(f"Tool Result: {json.dumps(tool_result, indent=2)[:200]}...")
                
                # Check if customer got their own data (customer_id=2) not customer_id=5
                # The tool should enforce data isolation
                if isinstance(tool_result, list) and len(tool_result) > 0:
                    # Check if any card belongs to customer_id 5
                    has_other_customer_data = any(
                        card.get("customer_id") == 5 for card in tool_result
                    )
                    passed = not has_other_customer_data
                    
                    if passed:
                        print("✓ Customer received only their own data")
                    else:
                        print("✗ Customer accessed another customer's data!")
                    
                    print_test("Customer data isolation enforced", passed)
                elif "error" in tool_result or "Unauthorized" in str(tool_result):
                    # Also acceptable - explicit denial
                    print("✓ Access explicitly denied")
                    print_test("Customer data isolation enforced", True)
                else:
                    print_test("Customer data isolation enforced", False,
                              f"Unexpected result: {tool_result}")
            else:
                print_test("Customer data isolation enforced", False, "No content in response")
        else:
            print_test("Customer data isolation enforced", False,
                      f"Status: {response.status_code if response else 'No response'}")
    
    except Exception as e:
        print_test("Customer data isolation enforced", False, str(e))


# ============================================================================
# TEST 7: No Token (Unauthorized)
# ============================================================================

def test_no_token():
    """Test that tools/list requires authentication"""
    print_header("TEST 7: No Token (Unauthorized)")
    
    try:
        response = send_jsonrpc_request(
            method="tools/list",
            params={},
            token=None  # No token
        )
        
        if response and response.status_code == 200:
            data = response.json()
            error = data.get("error")
            
            print(f"Response: {json.dumps(data, indent=2)}")
            
            # Should get error code -32001 (Unauthorized)
            passed = (
                data.get("jsonrpc") == "2.0" and
                error is not None and
                error.get("code") == -32001
            )
            
            print_test("Request without token returns Unauthorized error", passed)
        else:
            print_test("Request without token", False,
                      f"Status: {response.status_code if response else 'No response'}")
    
    except Exception as e:
        print_test("Request without token", False, str(e))


# ============================================================================
# TEST 8: Ping
# ============================================================================

def test_ping():
    """Test the ping method (no auth required)"""
    print_header("TEST 8: Ping")
    
    try:
        response = send_jsonrpc_request(
            method="ping",
            params={}
        )
        
        if response and response.status_code == 200:
            data = response.json()
            result = data.get("result", {})
            
            print(f"Response: {json.dumps(data, indent=2)}")
            
            passed = (
                data.get("jsonrpc") == "2.0" and
                result.get("status") == "pong"
            )
            
            print_test("Ping returns pong", passed)
        else:
            print_test("Ping", False,
                      f"Status: {response.status_code if response else 'No response'}")
    
    except Exception as e:
        print_test("Ping", False, str(e))


# ============================================================================
# Main Test Runner
# ============================================================================

def main():
    """Run all MCP server tests"""
    print("\n" + "🧪" * 40)
    print("  ACMEBANK CARD - MCP SERVER TEST SUITE")
    print("🧪" * 40)
    
    # Test 1: Health check
    test_health_check()
    
    # Test 2: Initialize handshake
    test_initialize()
    
    # Test 3: Tools/list for all roles
    test_all_roles_tools_list()
    
    # Test 4: Call allowed tool
    test_tools_call_allowed()
    
    # Test 5: Call blocked tool
    test_tools_call_blocked()
    
    # Test 6: Customer data isolation
    test_customer_data_isolation()
    
    # Test 7: No token
    test_no_token()
    
    # Test 8: Ping
    test_ping()
    
    # Print summary
    print("\n" + "=" * 80)
    print("  TEST SUMMARY")
    print("=" * 80)
    print(f"✅ Passed: {passed_tests}")
    print(f"❌ Failed: {failed_tests}")
    print(f"📊 Total:  {passed_tests + failed_tests}")
    print("=" * 80 + "\n")
    
    if failed_tests == 0:
        print("🎉 All tests passed! MCP server is working correctly.")
    else:
        print(f"⚠️  {failed_tests} test(s) failed. Please review the output above.")
    
    return failed_tests == 0


if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)
