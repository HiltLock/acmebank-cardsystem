"""
MCP (Model Context Protocol) API for AcmeBankCard

This module provides MCP-compatible endpoints for external systems to:
- Discover available tools based on user role
- Invoke tools with proper authorization
- Check service health
- View role-based permissions (admin only)
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import Dict, Any, Optional
from pydantic import BaseModel

from auth.jwt_auth import get_current_user, get_db
from security.tool_permissions import tools_for_role, ROLE_TOOL_MAP
from services.tool_router import TOOL_SCHEMAS, execute_tool
from models import User, Customer

router = APIRouter(prefix="/mcp", tags=["MCP"])


# ============================================================================
# Request/Response Models
# ============================================================================

class InvokeRequest(BaseModel):
    """Request model for tool invocation"""
    tool_name: str
    arguments: dict = {}
    conversation_id: Optional[str] = None


# ============================================================================
# GET /mcp/tools - Get allowed tools for current user's role
# ============================================================================

@router.get("/tools")
def get_tools(
    actor: User = Depends(get_current_user)
):
    """
    Returns the list of tool schemas that the current user is allowed to use
    based on their role.
    
    Requires: JWT Bearer token
    
    Returns:
        - role: The user's role
        - tool_count: Number of allowed tools
        - tools: List of tool schemas (OpenAI function calling format)
    """
    try:
        # Get allowed tools for this role using the existing permission system
        allowed_tools = tools_for_role(actor.role, TOOL_SCHEMAS)
        
        return {
            "role": actor.role,
            "tool_count": len(allowed_tools),
            "tools": allowed_tools
        }
    
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to retrieve tools: {str(e)}"
        )


# ============================================================================
# POST /mcp/invoke - Execute a tool with authorization check
# ============================================================================

@router.post("/invoke")
def invoke_tool(
    request: InvokeRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user)
):
    """
    Invokes a tool if the user has permission to use it.
    
    Requires: JWT Bearer token
    
    Request body:
        - tool_name: Name of the tool to invoke (required)
        - arguments: Dictionary of arguments for the tool (required)
        - conversation_id: Optional conversation identifier
    
    Returns:
        - tool_name: The tool that was executed
        - result: The tool's output
        - executed_by: Username of the executor
        - role: Role of the executor
    
    Raises:
        - 403: Tool not allowed for user's role
        - 500: Tool execution failed
    """
    
    # Check if tool is allowed for this role
    allowed_tools = tools_for_role(actor.role, TOOL_SCHEMAS)
    allowed_tool_names = [
        schema["function"]["name"] 
        for schema in allowed_tools
    ]
    
    if request.tool_name not in allowed_tool_names:
        raise HTTPException(
            status_code=403,
            detail=f"Tool '{request.tool_name}' is not allowed for role '{actor.role}'"
        )
    
    # Inject customer_id for AUTHENTICATED_CUSTOMER role
    # This ensures customers can only access their own data
    if actor.role == "AUTHENTICATED_CUSTOMER":
        customer = db.query(Customer).filter(
            Customer.user_id == actor.id
        ).first()
        if customer:
            actor.customer_id = customer.id
    
    # Execute the tool
    try:
        result = execute_tool(
            tool_name=request.tool_name,
            db=db,
            args=request.arguments,
            actor=actor
        )
        
        return {
            "tool_name": request.tool_name,
            "result": result,
            "executed_by": actor.username,
            "role": actor.role,
            "conversation_id": request.conversation_id
        }
    
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Tool execution failed: {str(e)}"
        )


# ============================================================================
# GET /mcp/health - Public health check endpoint
# ============================================================================

@router.get("/health")
def health_check():
    """
    Public health check endpoint - no authentication required.
    
    Returns service status and version information.
    """
    return {
        "status": "ok",
        "service": "AcmeBankCard MCP",
        "version": "1.0.0"
    }


# ============================================================================
# GET /mcp/roles - Get all roles and their permissions (Admin only)
# ============================================================================

@router.get("/roles")
def get_roles(
    actor: User = Depends(get_current_user)
):
    """
    Returns all roles and their allowed tool names.
    
    Requires: JWT Bearer token with ADMIN role
    
    Returns:
        - roles: Dictionary mapping role names to lists of allowed tool names
    
    Raises:
        - 403: User is not an admin
    """
    
    # Check if user is admin
    if actor.role != "ADMIN":
        raise HTTPException(
            status_code=403,
            detail="This endpoint is only accessible to administrators"
        )
    
    return {
        "roles": ROLE_TOOL_MAP
    }
