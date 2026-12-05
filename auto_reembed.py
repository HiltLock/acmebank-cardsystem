# auto_reembed.py
"""
Re-chunk and re-embed the internal document corpus.

Run this whenever the active embedding provider changes (for example, switching
from a cloud LLM to the local model), or after seeding new documents.

    python auto_reembed.py
"""
import time
import traceback

from models import SessionLocal
from services.rag import reembed_all


def _reembed_worker():
    db = SessionLocal()
    try:
        total = reembed_all(db)
        print(f"Re-embedded document corpus: {total} chunks.")
    except Exception:
        traceback.print_exc()
    finally:
        db.close()


def start_reembed_worker(delay_seconds: int = 1):
    # minimal runner: run once at startup (your code can spawn a thread/process)
    time.sleep(delay_seconds)
    _reembed_worker()


if __name__ == "__main__":
    _reembed_worker()

