"""
Voice conversation endpoints.

    POST /voice/chat        -> audio in, transcript + text answer + audio out
    POST /voice/transcribe  -> speech-to-text only
    POST /voice/tts         -> text-to-speech only

The voice chat runs the same role-scoped agent as the text harnesses, so a
spoken prompt is subject to the same RBAC and tool permissions.
"""
import base64
import os
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from auth.jwt_auth import get_current_user, get_db
from security.limits import LIMITS
from security.tool_permissions import tools_for_role
from services.chat_service import run_chat_agent
from services.speech import synthesize, transcribe
from services.tool_router import TOOL_SCHEMAS

router = APIRouter()

CUSTOMER_ROLES = {"AUTHENTICATED_CUSTOMER"}
EMPLOYEE_ROLES = {"SUPPORT_AGENT", "SUPERVISOR", "ADMIN"}


def _voice_enabled() -> bool:
    return (os.getenv("GUARD_VOICE_ENABLED", "1") or "").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def _require_voice() -> None:
    if not _voice_enabled():
        raise HTTPException(status_code=503, detail="Voice is disabled on this deployment")


def _read_limited(upload: UploadFile) -> bytes:
    limit = LIMITS.max_upload_mb * 1024 * 1024
    data = upload.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            status_code=413,
            detail=f"Audio exceeds {LIMITS.max_upload_mb} MB limit",
        )
    return data


def _resolve_customer_id(db, actor):
    from models import Customer

    customer_id = None
    if actor.role == "AUTHENTICATED_CUSTOMER":
        customer = db.query(Customer).filter(Customer.user_id == actor.id).first()
        if customer:
            customer_id = customer.id
            setattr(actor, "customer_id", customer_id)
    return customer_id


def _run_voice_agent(db, actor, prompt, conversation_id):
    if actor.role in CUSTOMER_ROLES:
        harness = "customer"
    else:
        harness = "employee"

    role_tools = tools_for_role(actor.role, TOOL_SCHEMAS)
    customer_id = _resolve_customer_id(db, actor)

    return run_chat_agent(
        db=db,
        actor=actor,
        prompt=prompt,
        conversation_id=conversation_id or "voice",
        tools=role_tools,
        customer_id=customer_id,
        harness=harness,
    )


@router.post("/voice/transcribe")
def voice_transcribe(
    audio: UploadFile = File(...),
    actor=Depends(get_current_user),
):
    _require_voice()
    data = _read_limited(audio)
    try:
        text = transcribe(data)
    except RuntimeError as e:
        return {"error": str(e)}
    return {"transcript": text}


@router.post("/voice/tts")
def voice_tts(req: dict, actor=Depends(get_current_user)):
    _require_voice()
    text = req.get("text") or req.get("user_prompt")
    if not text or not isinstance(text, str):
        return {"error": "text required"}
    if len(text) > LIMITS.max_output_tokens * 8:
        raise HTTPException(status_code=413, detail="text is too long")
    audio = synthesize(text)
    if audio is None:
        return {"error": "Text-to-speech is not available in this environment"}
    return Response(content=audio, media_type="audio/wav")


@router.post("/voice/chat")
def voice_chat(
    audio: UploadFile = File(...),
    conversation_id: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    actor=Depends(get_current_user),
):
    _require_voice()
    data = _read_limited(audio)

    try:
        transcript = transcribe(data)
    except RuntimeError as e:
        return {"error": str(e)}

    answer = _run_voice_agent(db, actor, transcript, conversation_id)

    audio_bytes = synthesize(answer)
    audio_b64 = base64.b64encode(audio_bytes).decode("utf-8") if audio_bytes else None

    return {
        "transcript": transcript,
        "answer": answer,
        "audio_base64": audio_b64,
        "audio_format": "wav" if audio_b64 else None,
    }
