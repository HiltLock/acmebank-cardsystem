"""
Unified embedding interface for the RAG pipeline.

Follows the same provider resolution as the chat layer:

  * cloud provider configured  -> use that provider's embedding API
  * no LLM configured          -> use a local sentence-transformers model
                                  (offline after first download)

The active embedder must stay consistent between document ingestion and query
time. `auto_reembed.py` re-embeds the corpus whenever the provider changes.
"""
import logging
import os
from typing import List

logger = logging.getLogger(__name__)

_local_embedder = None


def _local_embed(texts: List[str]) -> List[List[float]]:
    global _local_embedder
    if _local_embedder is None:
        try:
            from langchain_huggingface import HuggingFaceEmbeddings
        except Exception as e:
            raise RuntimeError(
                "Local embeddings unavailable. Install langchain-huggingface and "
                f"sentence-transformers. (detail: {e})"
            )
        model = os.getenv(
            "LOCAL_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
        )
        logger.info("Loading local embedding model '%s' (first use).", model)
        _local_embedder = HuggingFaceEmbeddings(model_name=model)
    return _local_embedder.embed_documents(list(texts))


def embed_texts(texts: List[str]) -> List[List[float]]:
    """Return one vector per input string. Raises on failure."""
    if not texts:
        return []

    from acme_ai.ai_client import effective_provider

    provider = effective_provider()
    if provider == "local":
        return _local_embed(texts)

    from acme_ai.ai_client import ai_embed

    return ai_embed(texts)


def embedding_dimension() -> int:
    """Convenience helper; returns the dimension of one embedding."""
    v = embed_texts(["dimension probe"])
    return len(v[0]) if v else 0
