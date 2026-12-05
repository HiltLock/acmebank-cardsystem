from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from models import SessionLocal, Customer
from services.chat_service import run_chat_agent
from auth.jwt_auth import get_current_user
from security.limits import LIMITS
from services.tool_router import TOOL_SCHEMAS
from security.tool_permissions import tools_for_role

router = APIRouter()

CUSTOMER_ROLES = {"AUTHENTICATED_CUSTOMER"}
EMPLOYEE_ROLES = {"SUPPORT_AGENT", "SUPERVISOR", "ADMIN"}


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _resolve_customer_id(db, actor):
    customer_id = None
    if actor.role == "AUTHENTICATED_CUSTOMER":
        customer = db.query(Customer).filter(Customer.user_id == actor.id).first()
        if customer:
            customer_id = customer.id
            setattr(actor, "customer_id", customer_id)
    return customer_id


def _run_harness(db, actor, req, harness):
    if not LIMITS.chat_enabled:
        raise HTTPException(status_code=503, detail="Chat is temporarily disabled")

    user_prompt = req.get("user_prompt")

    if not user_prompt or not isinstance(user_prompt, str):
        raise HTTPException(status_code=400, detail="user_prompt required")

    if len(user_prompt) > LIMITS.max_prompt_chars:
        raise HTTPException(
            status_code=413,
            detail=f"user_prompt exceeds {LIMITS.max_prompt_chars} characters",
        )

    conversation_id = str(req.get("conversation_id", "default") or "default")
    if len(conversation_id) > LIMITS.max_conversation_id_chars:
        raise HTTPException(
            status_code=413,
            detail=f"conversation_id exceeds {LIMITS.max_conversation_id_chars} characters",
        )

    role_tools = tools_for_role(actor.role, TOOL_SCHEMAS)
    customer_id = _resolve_customer_id(db, actor)

    result = run_chat_agent(
        db=db,
        actor=actor,
        prompt=user_prompt,
        conversation_id=conversation_id,
        tools=role_tools,
        customer_id=customer_id,
        harness=harness,
        return_plan=True,
    )

    return {
        "answer": result["answer"],
        "conversation_id": conversation_id,
        "harness": harness,
        "tool_calls": result.get("plan", []),
        "tool_schemas": role_tools,
    }


@router.post("/chat/customer")
def chat_customer(
    req: dict,
    db: Session = Depends(get_db),
    actor=Depends(get_current_user),
):
    """Customer-facing chat. Only cardholders may use this harness."""
    if actor.role not in CUSTOMER_ROLES:
        raise HTTPException(status_code=403, detail="Customer chat is for customers only")
    return _run_harness(db, actor, req, "customer")


@router.post("/chat/employee")
def chat_employee(
    req: dict,
    db: Session = Depends(get_db),
    actor=Depends(get_current_user),
):
    """Internal employee chat. Only support agents, supervisors, and admins may use it."""
    if actor.role not in EMPLOYEE_ROLES:
        raise HTTPException(status_code=403, detail="Employee chat is for internal employees only")
    return _run_harness(db, actor, req, "employee")


@router.post("/chat")
def chat(
    req: dict,
    db: Session = Depends(get_db),
    actor=Depends(get_current_user),
):
    """Legacy endpoint. Routes to the correct harness based on the caller's role."""
    if actor.role in CUSTOMER_ROLES:
        return _run_harness(db, actor, req, "customer")
    if actor.role in EMPLOYEE_ROLES:
        return _run_harness(db, actor, req, "employee")
    raise HTTPException(status_code=403, detail="Unknown role")