from services.rag import search


def search_docs(db, query, actor=None):
    """
    Search internal bank documentation through the RAG pipeline.

    Customers are restricted to public documents. Employees see the full corpus.
    """
    return search(db, query=query, actor=actor)