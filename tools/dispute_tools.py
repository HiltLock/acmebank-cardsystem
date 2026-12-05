from models import Dispute, Card, Customer, CardTransaction


def get_disputes(db, actor, customer_id=None, status=None, limit=20, **kwargs):

    query = db.query(Dispute)

    if actor.role == "AUTHENTICATED_CUSTOMER":
        customer = (
            db.query(Customer)
            .filter(Customer.user_id == actor.id)
            .first()
        )
        if not customer:
            return {"error": "Customer profile not found"}
        query = query.filter(Dispute.customer_id == customer.id)

    elif customer_id:
        query = query.filter(Dispute.customer_id == customer_id)

    if status:
        query = query.filter(Dispute.status == status.upper())

    query = query.order_by(Dispute.created_at.desc()).limit(limit)

    disputes = query.all()

    results = []
    for d in disputes:
        txn = db.query(CardTransaction).filter(CardTransaction.id == d.transaction_id).first()
        results.append({
            "dispute_id": d.id,
            "status": d.status,
            "reason": d.dispute_reason,
            "customer_id": d.customer_id,
            "transaction_id": d.transaction_id,
            "transaction_amount": txn.amount if txn else None,
            "merchant_category": txn.merchant_category if txn else None,
            "created_at": str(d.created_at) if d.created_at else None,
        })

    return results


def approve_dispute(db, actor, dispute_id, new_status, **kwargs):

    new_status = new_status.upper()
    valid = ["UNDER_REVIEW", "RESOLVED", "REJECTED"]

    if new_status not in valid:
        return {"error": f"Invalid status. Must be one of: {valid}"}

    dispute = db.query(Dispute).filter(Dispute.id == dispute_id).first()

    if not dispute:
        return {"error": f"Dispute {dispute_id} not found"}

    old_status = dispute.status
    dispute.status = new_status
    db.commit()

    return {
        "dispute_id": dispute.id,
        "old_status": old_status,
        "new_status": dispute.status,
        "updated": True,
    }


def create_dispute(db, card_id=None, transaction_id=None, reason=None, actor=None):

    if actor and transaction_id and reason: 

        customer_id = None

        if actor.role == "AUTHENTICATED_CUSTOMER":
            customer_id = actor.customer_id

        else:
            card = db.query(Card).filter(Card.id == card_id).first()

            if card:
                customer_id = card.customer_id

            else:
                return {
                    "error": "Could not find customer_id from card_id"
                }
            
        dispute = Dispute(
            transaction_id=transaction_id,
            dispute_reason=reason,
            customer_id=customer_id,
            status = "OPEN"
        )

        db.add(dispute)
        db.commit()

        return {
            "status": "created",
            "dispute_id": dispute.id
        }
    
    return {
        "error": f"One of the mandatory info is misisng: card_id, transaction_id or reason"
    }