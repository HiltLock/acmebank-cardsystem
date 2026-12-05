from models import CardTransaction
from security.audit import log_audit

def get_transactions(db, actor, customer_id, limit):

    txns = (
        db.query(CardTransaction)
        .filter(CardTransaction.customer_id == customer_id)
        .limit(limit)
        .all()
    )

    log_audit(db, actor, "GET_TRANSACTIONS", f"customer:{customer_id}")

    return txns