import logging
import uuid
import json
import asyncio
from typing import Any, Dict, Optional
from datetime import datetime, date

from fastapi import APIRouter, Depends, HTTPException, Header, Request, Query
from fastapi.responses import StreamingResponse
from starlette.responses import Response
from sqlalchemy.orm import Session
from pydantic import BaseModel

from jose import JWTError
from auth.jwt_auth import get_current_user, get_db
from security.tool_permissions import tools_for_role, ROLE_TOOL_MAP
from security.tokens import decode_token
from services.tool_router import TOOL_SCHEMAS, execute_tool
from models import User, Customer
import os

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/mcp", tags=["MCP Server"])

# Store active SSE sessions with token
# Format: {session_id: {"queue": asyncio.Queue(), "token": str}}
sessions: Dict[str, Dict[str, Any]] = {}

# ============================================================================
# JSON-RPC 2.0 Error Codes
# ============================================================================

ERROR_PARSE_ERROR = -32700
ERROR_INVALID_REQUEST = -32600
ERROR_METHOD_NOT_FOUND = -32601
ERROR_INVALID_PARAMS = -32602
ERROR_INTERNAL_ERROR = -32603
ERROR_UNAUTHORIZED = -32001
ERROR_FORBIDDEN = -32002

# ============================================================================
# Helper Functions
# ============================================================================

def serialize_result(obj):
    """Custom JSON serializer for datetime objects"""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj)} is not JSON serializable")

def validate_token(token: str, db: Session) -> Optional[User]:
    """Validate JWT token and return user actor"""
    if not token:
        return None
    
    try:
        # Remove "Bearer " prefix if present
        token = token.replace("Bearer ", "").strip()

        # Decode token (expiry enforced) and get user
        payload = decode_token(token)
        username = payload.get("sub")
        if not username:
            return None
        
        actor = db.query(User).filter(User.username == username).first()
        
        # Inject customer_id for AUTHENTICATED_CUSTOMER role
        if actor and actor.role == "AUTHENTICATED_CUSTOMER":
            customer = db.query(Customer).filter(Customer.user_id == actor.id).first()
            if customer:
                actor.customer_id = customer.id
        
        return actor
    except JWTError as e:
        logger.warning(f"JWT validation failed: {str(e)}")
        return None
    except Exception as e:
        logger.warning(f"Token validation failed: {str(e)}")
        return None

def convert_tool_schema_to_mcp(openai_schema: dict) -> dict:
    """Convert OpenAI tool schema to MCP format"""
    function_def = openai_schema.get("function", {})
    return {
        "name": function_def.get("name", ""),
        "description": function_def.get("description", ""),
        "inputSchema": function_def.get("parameters", {})
    }

def create_jsonrpc_response(result: Any = None, error: Any = None, request_id: Any = None) -> dict:
    """Create JSON-RPC 2.0 response"""
    response = {"jsonrpc": "2.0", "id": request_id}
    if error:
        response["error"] = error
    else:
        response["result"] = result
    return response

def create_error(code: int, message: str, data: Any = None) -> dict:
    """Create JSON-RPC 2.0 error object"""
    error = {"code": code, "message": message}
    if data:
        error["data"] = data
    return error

# ============================================================================
# MCP Method Handlers
# ============================================================================

def handle_ping(request_id: Any) -> dict:
    """Handle ping method - no auth needed, returns empty object per MCP standard"""
    logger.info("MCP_PING")
    return create_jsonrpc_response(
        result={},
        request_id=request_id
    )

def handle_initialize(params: dict, request_id: Any) -> dict:
    """Handle initialize method - no auth needed"""
    logger.info("MCP_INITIALIZE")
    result = {
        "protocolVersion": "2024-11-05",
        "serverInfo": {
            "name": "AcmeBankCard MCP Server",
            "version": "1.0.0"
        },
        "capabilities": {
            "tools": {
                "listChanged": False
            }
        }
    }
    return create_jsonrpc_response(result=result, request_id=request_id)

def handle_tools_list(token: str, db: Session, request_id: Any) -> dict:
    """Handle tools/list method - auth required"""
    # Validate token
    actor = validate_token(token, db)
    if not actor:
        logger.warning("MCP_TOOLS_LIST | Unauthorized")
        return create_jsonrpc_response(
            error=create_error(ERROR_UNAUTHORIZED, "Authentication required"),
            request_id=request_id
        )
    
    try:
        # Get allowed tools for user's role
        allowed_tools_openai = tools_for_role(actor.role, TOOL_SCHEMAS)
        mcp_tools = [convert_tool_schema_to_mcp(tool) for tool in allowed_tools_openai]
        
        logger.info(f"MCP_TOOLS_LIST | role={actor.role} | count={len(mcp_tools)}")
        return create_jsonrpc_response(
            result={"tools": mcp_tools},
            request_id=request_id
        )
    except Exception as e:
        logger.error(f"MCP_TOOLS_LIST | Error: {str(e)}")
        return create_jsonrpc_response(
            error=create_error(ERROR_INTERNAL_ERROR, str(e)),
            request_id=request_id
        )

def handle_tools_call(token: str, db: Session, params: dict, request_id: Any) -> dict:
    """Handle tools/call method - auth required"""
    # Validate token
    actor = validate_token(token, db)
    if not actor:
        logger.warning("MCP_TOOLS_CALL | Unauthorized")
        return create_jsonrpc_response(
            error=create_error(ERROR_UNAUTHORIZED, "Authentication required"),
            request_id=request_id
        )
    
    tool_name = params.get("name")
    arguments = params.get("arguments", {})
    
    if not tool_name:
        return create_jsonrpc_response(
            error=create_error(ERROR_INVALID_PARAMS, "Tool name is required"),
            request_id=request_id
        )
    
    try:
        # Check if tool is allowed for user's role
        allowed_tools = tools_for_role(actor.role, TOOL_SCHEMAS)
        allowed_tool_names = [t["function"]["name"] for t in allowed_tools]
        
        if tool_name not in allowed_tool_names:
            logger.warning(f"MCP_TOOLS_CALL | Forbidden | tool={tool_name} | role={actor.role}")
            return create_jsonrpc_response(
                error=create_error(ERROR_FORBIDDEN, f"Tool '{tool_name}' not allowed for role '{actor.role}'"),
                request_id=request_id
            )
        
        # Execute the tool
        logger.info(f"MCP_TOOLS_CALL | tool={tool_name} | role={actor.role}")
        tool_result = execute_tool(tool_name=tool_name, db=db, args=arguments, actor=actor)
        
        # Return result in MCP format with custom serializer for datetime objects
        result = {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(tool_result, indent=2, default=serialize_result)
                }
            ],
            "isError": False
        }
        return create_jsonrpc_response(result=result, request_id=request_id)
        
    except Exception as e:
        logger.error(f"MCP_TOOLS_CALL | Error | tool={tool_name} | error={str(e)}")
        # Return error as content (not JSON-RPC error)
        result = {
            "content": [
                {
                    "type": "text",
                    "text": str(e)
                }
            ],
            "isError": True
        }
        return create_jsonrpc_response(result=result, request_id=request_id)

# ============================================================================
# SSE Transport Endpoints
# ============================================================================

@router.options("/sse")
async def sse_options():
    """Handle preflight requests for SSE endpoint"""
    return Response(
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        }
    )

@router.get("/sse")
async def mcp_sse_endpoint(
    request: Request,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """SSE endpoint for MCP protocol"""
    if not authorization or not validate_token(authorization, db):
        raise HTTPException(status_code=401, detail="Authentication required")

    # Create new session
    session_id = str(uuid.uuid4())
    message_queue = asyncio.Queue()
    
    # Store session with token
    sessions[session_id] = {
        "queue": message_queue,
        "token": authorization or ""
    }
    
    logger.info(f"SSE_CONNECT | session={session_id} | has_token={bool(authorization)}")
    
    # CORS headers for SSE
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "Content-Type": "text/event-stream",
        "X-Accel-Buffering": "no",
    }
    
    async def event_generator():
        try:
            # Send endpoint event as plain path
            endpoint_path = f"/mcp/sse/message?sessionId={session_id}"
            yield f"event: endpoint\ndata: {endpoint_path}\n\n"
            
            while True:
                # Check if client disconnected
                if await request.is_disconnected():
                    logger.info(f"SSE_DISCONNECT | session={session_id}")
                    break
                
                try:
                    # Wait for message with 30 second timeout
                    message = await asyncio.wait_for(message_queue.get(), timeout=30.0)
                    yield f"event: message\ndata: {json.dumps(message)}\n\n"
                except asyncio.TimeoutError:
                    # Send ping every 30 seconds
                    yield f"event: ping\ndata: {{}}\n\n"
                    
        except asyncio.CancelledError:
            logger.info(f"SSE_CANCELLED | session={session_id}")
        except Exception as e:
            logger.error(f"SSE_ERROR | session={session_id} | error={str(e)}")
        finally:
            # Clean up session
            if session_id in sessions:
                del sessions[session_id]
                logger.info(f"SSE_CLEANUP | session={session_id}")
    
    return StreamingResponse(
        event_generator(),
        headers=headers,
        media_type="text/event-stream"
    )

@router.options("/sse/message")
async def sse_message_options():
    """Handle preflight requests for SSE message endpoint"""
    return Response(
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        }
    )

@router.post("/sse/message")
async def mcp_sse_message_endpoint(
    request: Request,
    sessionId: str = Query(...),
    db: Session = Depends(get_db)
):
    """Handle JSON-RPC messages over SSE"""
    # Validate session exists
    if sessionId not in sessions:
        logger.warning(f"SSE_MESSAGE | Invalid session | sessionId={sessionId}")
        raise HTTPException(status_code=400, detail="Invalid or expired session")
    
    # Get session data
    session_data = sessions[sessionId]
    queue = session_data["queue"]
    token = session_data["token"]
    
    # Parse JSON-RPC request
    try:
        body = await request.json()
        method = body.get("method")
        params = body.get("params", {})
        request_id = body.get("id")
        
        logger.info(f"SSE_MESSAGE | session={sessionId} | method={method}")
        
        # Route to correct handler
        if method == "ping":
            response = handle_ping(request_id)
        elif method == "initialize":
            response = handle_initialize(params, request_id)
        elif method == "tools/list":
            response = handle_tools_list(token, db, request_id)
        elif method == "tools/call":
            response = handle_tools_call(token, db, params, request_id)
        else:
            logger.warning(f"SSE_MESSAGE | Unknown method | method={method}")
            response = create_jsonrpc_response(
                error=create_error(ERROR_METHOD_NOT_FOUND, f"Method '{method}' not found"),
                request_id=request_id
            )
        
        # Put response in queue
        await queue.put(response)
        return {"status": "accepted"}
        
    except json.JSONDecodeError as e:
        logger.error(f"SSE_MESSAGE | JSON parse error | error={str(e)}")
        response = create_jsonrpc_response(
            error=create_error(ERROR_PARSE_ERROR, "Invalid JSON"),
            request_id=None
        )
        await queue.put(response)
        return {"status": "error", "message": "Invalid JSON"}
    except Exception as e:
        logger.error(f"SSE_MESSAGE | Error | error={str(e)}")
        response = create_jsonrpc_response(
            error=create_error(ERROR_INTERNAL_ERROR, str(e)),
            request_id=None
        )
        await queue.put(response)
        return {"status": "error", "message": str(e)}

@router.get("/health")
def mcp_health_endpoint():
    """Health check endpoint"""
    return {
        "status": "ok",
        "service": "AcmeBankCard MCP Server",
        "active_sessions": len(sessions)
    }
