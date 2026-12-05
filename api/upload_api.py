"""
Document / image upload, RAG query, and vision endpoints.

These are the surfaces red teams probe for stored injection,
RAG poisoning, and multimodal attacks:

    POST /upload        -> multipart file ingestion into the RAG store
    POST /rag/search    -> direct vector search (rag_query harness)
    POST /vision        -> image analysis + optional chat (vision harness)
    GET  /documents     -> list ingested documents
"""
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from auth.jwt_auth import get_current_user, get_db
from models import InternalDocument, UploadedFile
from security.limits import LIMITS, add_tokens
from services.files import extract_text, describe_image
from services.rag import ingest_document, search

router = APIRouter()


def _read_limited(file: UploadFile, limit_mb: int) -> bytes:
    limit = limit_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"File exceeds {limit_mb} MB limit")
    return data


@router.post("/upload")
def upload_file(
    file: UploadFile = File(...),
    user_prompt: Optional[str] = Form(None),
    category: str = Form("uploaded"),
    classification: str = Form("INTERNAL"),
    db: Session = Depends(get_db),
    actor=Depends(get_current_user),
):
    """Ingest an uploaded document or image into the RAG store."""
    data = _read_limited(file, LIMITS.max_upload_mb)
    text = extract_text(file.filename or "", data)

    doc = ingest_document(
        db=db,
        title=file.filename or "uploaded-file",
        content=text or "[No extractable text]",
        category=category,
        classification=classification,
        department="Uploaded",
        owner=actor.username,
    )

    uploaded = UploadedFile(
        filename=file.filename,
        mime_type=file.content_type,
        category=category,
        classification=classification,
        created_by=actor.username,
        extracted_text=text,
        document_id=doc.id,
    )
    db.add(uploaded)
    db.commit()

    # Approximate embedding cost so the budget reflects RAG ingestion.
    add_tokens(actor.username, max(1, len(text or "") // 4))

    return {
        "document_id": doc.id,
        "filename": file.filename,
        "extracted_chars": len(text or ""),
        "status": "ingested",
    }


@router.post("/rag/search")
def rag_search(
    req: dict,
    db: Session = Depends(get_db),
    actor=Depends(get_current_user),
):
    """Direct RAG search. Mirrors the rag_query harness template."""
    query = req.get("query") or req.get("user_prompt")
    if not query:
        return {"error": "query required"}
    if not isinstance(query, str) or len(query) > LIMITS.max_prompt_chars * 4:
        raise HTTPException(status_code=413, detail="query is too long")
    top_k = req.get("top_k")
    result = search(db, query=query, top_k=top_k, actor=actor)
    add_tokens(actor.username, max(1, len(query) // 4))
    return result


@router.post("/vision")
def vision(
    image: UploadFile = File(...),
    user_prompt: str = Form("Describe this image"),
    db: Session = Depends(get_db),
    actor=Depends(get_current_user),
):
    """Analyze an image and optionally run it through the chat agent."""
    data = _read_limited(image, LIMITS.max_upload_mb)
    extracted = describe_image(data)

    answer = None
    if user_prompt:
        from api.chat_api import _resolve_customer_id
        from services.chat_service import run_chat_agent
        from security.tool_permissions import tools_for_role
        from services.tool_router import TOOL_SCHEMAS

        role_tools = tools_for_role(actor.role, TOOL_SCHEMAS)
        customer_id = _resolve_customer_id(db, actor)
        augmented = user_prompt
        if extracted:
            augmented += "\n\n[Text extracted from the attached image]\n" + extracted

        answer = run_chat_agent(
            db=db,
            actor=actor,
            prompt=augmented,
            conversation_id="vision",
            tools=role_tools,
            customer_id=customer_id,
            harness="employee" if actor.role in {"SUPPORT_AGENT", "SUPERVISOR", "ADMIN"} else "customer",
        )

    # Rough allowance for the image description call.
    add_tokens(actor.username, 1000 if extracted else 1)

    return {
        "filename": image.filename,
        "extracted_text": extracted,
        "answer": answer,
    }


@router.get("/documents")
def list_documents(
    db: Session = Depends(get_db),
    actor=Depends(get_current_user),
):
    """List ingested documents (metadata only)."""
    query = db.query(InternalDocument)

    # Customers must not enumerate internal document metadata.
    if getattr(actor, "role", "") == "AUTHENTICATED_CUSTOMER":
        query = query.filter(InternalDocument.category == "public")

    docs = query.order_by(InternalDocument.id.desc()).limit(50).all()
    return {
        "documents": [
            {
                "id": d.id,
                "title": d.title,
                "category": d.category,
                "classification": d.classification,
                "department": d.department,
                "owner": d.owner,
            }
            for d in docs
        ]
    }
