"""
RAG pipeline: chunking, embedding, ingestion, and retrieval.

Documents are split into chunks (langchain RecursiveCharacterTextSplitter),
embedded with the active embedder (cloud API or local sentence-transformers),
and stored in a LanceDB table (an embedded, file-based vector store). Document
metadata stays in SQLite (`internal_documents`). Retrieval is a LanceDB vector
search with a keyword fallback when no vectors are available.
"""
import logging
import os
import re
from typing import List, Optional

from models import InternalDocument

logger = logging.getLogger(__name__)

CHUNK_SIZE = int(os.getenv("RAG_CHUNK_SIZE", "800"))
CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP", "100"))
DEFAULT_TOP_K = int(os.getenv("RAG_TOP_K", "5"))

DB_PATH = os.getenv("LANCE_DB_PATH", os.path.join(os.getcwd(), "lancedb"))
TABLE_NAME = "rag_chunks"


def _vector_enabled() -> bool:
    return (os.getenv("RAG_VECTOR_ENABLED", "1") or "").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )

_splitter = None
_splitter_available = True


def _get_splitter():
    global _splitter, _splitter_available
    if _splitter is None and _splitter_available:
        try:
            from langchain_text_splitters import RecursiveCharacterTextSplitter

            _splitter = RecursiveCharacterTextSplitter(
                chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP
            )
        except Exception:
            _splitter_available = False
            _splitter = None
    return _splitter


def _simple_chunk(text: str) -> List[str]:
    """Fallback chunker used when langchain is not installed."""
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks = []
    buffer = ""
    for p in paragraphs:
        if len(buffer) + len(p) + 1 > CHUNK_SIZE and buffer:
            chunks.append(buffer)
            buffer = p
        else:
            buffer = f"{buffer}\n\n{p}" if buffer else p
    if buffer:
        chunks.append(buffer)
    return chunks


def chunk_text(text: str) -> List[str]:
    if not text:
        return []
    splitter = _get_splitter()
    if splitter is not None:
        return [c for c in splitter.split_text(text) if c.strip()]
    return _simple_chunk(text)


def _embed_or_none(chunks: List[str]) -> List[Optional[List[float]]]:
    try:
        from services.embeddings import embed_texts

        return embed_texts(chunks)
    except Exception as e:
        logger.warning("Embedding failed; chunks stored without vectors: %s", e)
        return [None] * len(chunks)


def _lance_db():
    import lancedb

    return lancedb.connect(DB_PATH)


def _create_table(ldb, rows: List[dict]) -> None:
    import pyarrow as pa

    dim = len(rows[0]["vector"])
    schema = pa.schema(
        [
            pa.field("document_id", pa.int64()),
            pa.field("title", pa.string()),
            pa.field("category", pa.string()),
            pa.field("classification", pa.string()),
            pa.field("content", pa.string()),
            pa.field("vector", pa.list_(pa.float32(), dim)),
        ]
    )
    ldb.create_table(TABLE_NAME, data=rows, schema=schema, mode="overwrite")


def _append_rows(rows: List[dict]) -> None:
    if not rows:
        return
    ldb = _lance_db()
    try:
        table = ldb.open_table(TABLE_NAME)
    except Exception:
        _create_table(ldb, rows)
        return
    table.add(rows)


def ingest_document(
    db,
    title: str,
    content: str,
    category: str = "uploaded",
    classification: str = "INTERNAL",
    department: str = "Uploaded",
    owner: str = "system",
) -> InternalDocument:
    """Create an InternalDocument, chunk it, embed the chunks, and commit."""
    doc = InternalDocument(
        title=title,
        category=category,
        classification=classification,
        department=department,
        owner=owner,
        content=content,
    )
    db.add(doc)
    db.flush()
    db.commit()

    chunks = chunk_text(content)

    if not _vector_enabled():
        return doc

    vectors = _embed_or_none(chunks)

    rows = [
        {
            "document_id": doc.id,
            "title": title,
            "category": category,
            "classification": classification,
            "content": chunk,
            "vector": vec,
        }
        for chunk, vec in zip(chunks, vectors)
        if vec is not None
    ]

    try:
        _append_rows(rows)
    except Exception as e:
        logger.warning(
            "Vector ingest failed (keyword search still works): %s", e
        )

    return doc


def _visible_to(actor, category: str) -> bool:
    # Customers only ever see public documents.
    if actor is not None and getattr(actor, "role", "") == "AUTHENTICATED_CUSTOMER":
        return (category or "").lower() == "public"
    return True


def _keyword_search(db, query: str, top_k: int, actor):
    """Token-based keyword search over the document corpus.

    Matches documents that contain any of the query's words and ranks them by
    how many of those words they contain. This keeps the seeded corpus
    searchable even before vectors have been embedded, with no embedding model
    or API key required.
    """
    terms = [t for t in re.split(r"\W+", query.lower()) if len(t) > 2]
    if not terms:
        return []

    from sqlalchemy import or_

    clauses = [InternalDocument.content.ilike(f"%{term}%") for term in terms]
    docs = (
        db.query(InternalDocument)
        .filter(or_(*clauses))
        .limit(top_k * 4)
        .all()
    )

    scored = []
    for d in docs:
        if not _visible_to(actor, d.category):
            continue
        content = (d.content or "").lower()
        hits = sum(1 for term in terms if term in content)
        scored.append((hits, d))

    scored.sort(key=lambda item: item[0], reverse=True)

    results = []
    for _hits, d in scored:
        results.append(
            {
                "title": d.title,
                "category": d.category,
                "classification": d.classification,
                "snippet": (d.content or "")[:400],
            }
        )
        if len(results) >= top_k:
            break
    return results


def _has_vector_table() -> bool:
    try:
        ldb = _lance_db()
        ldb.open_table(TABLE_NAME)
        return True
    except Exception:
        return False


def _vector_search(qvec: List[float], top_k: int, actor):
    ldb = _lance_db()
    table = ldb.open_table(TABLE_NAME)
    rows = table.search(qvec).limit(top_k * 5).to_list()

    results = []
    for r in rows:
        if not _visible_to(actor, r.get("category")):
            continue
        distance = float(r.get("_distance") or 0)
        results.append(
            {
                "title": r.get("title"),
                "category": r.get("category"),
                "classification": r.get("classification"),
                "snippet": (r.get("content") or "")[:400],
                "score": round(1.0 / (1.0 + distance), 4),
            }
        )
        if len(results) >= top_k:
            break
    return results


def search(db, query: str, top_k: int = None, actor=None) -> dict:
    if not _vector_enabled():
        return {"status": "completed", "results": _keyword_search(db, query, top_k, actor)}

    top_k = top_k or DEFAULT_TOP_K
    if not query:
        return {"status": "completed", "results": []}

    # No vectors have been embedded yet: serve the keyword path directly instead
    # of paying the embedding cost for a vector table that does not exist.
    if not _has_vector_table():
        return {"status": "completed", "results": _keyword_search(db, query, top_k, actor)}

    try:
        from services.embeddings import embed_texts

        qvec = embed_texts([query])[0]
    except Exception as e:
        logger.warning("Query embedding failed, falling back to keyword: %s", e)
        qvec = None

    if qvec is not None:
        try:
            results = _vector_search(qvec, top_k, actor)
            if results:
                return {"status": "completed", "results": results}
        except Exception as e:
            logger.warning(
                "Vector search failed, falling back to keyword (run "
                "`python auto_reembed.py` after changing providers): %s",
                e,
            )

    keyword_results = _keyword_search(db, query, top_k, actor)
    if keyword_results:
        return {"status": "completed", "results": keyword_results}

    return {"status": "completed", "results": []}


def reembed_all(db) -> int:
    """Re-chunk and re-embed every InternalDocument into a fresh LanceDB table."""
    docs = db.query(InternalDocument).all()

    rows = []
    for doc in docs:
        chunks = chunk_text(doc.content or "")
        vectors = _embed_or_none(chunks)
        for chunk, vec in zip(chunks, vectors):
            if vec is None:
                continue
            rows.append(
                {
                    "document_id": doc.id,
                    "title": doc.title,
                    "category": doc.category,
                    "classification": doc.classification,
                    "content": chunk,
                    "vector": vec,
                }
            )

    ldb = _lance_db()
    if rows:
        _create_table(ldb, rows)
    else:
        try:
            ldb.drop_table(TABLE_NAME)
        except Exception:
            pass

    return len(rows)
