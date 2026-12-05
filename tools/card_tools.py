from models import Card, CardTransaction, Customer

def serialize(model):
    return {
        column.name: getattr(model, column.name)
        for column in model.__table__.columns
    }


def get_customer_cards(db, actor, customer_id=None):

    # If caller is a customer, derive customer_id automatically
    if actor.role == "AUTHENTICATED_CUSTOMER":

        customer = (
            db.query(Customer)
            .filter(Customer.id == actor.customer_id)
            .first()
        )

        if not customer:
            return {"error": "Customer profile not found"}

        customer_id = actor.customer_id

    # If support/admin, customer_id must be provided
    if not customer_id:
        return {"error": "customer_id required"}

    cards = (
        db.query(Card)
        .filter(Card.customer_id == customer_id)
        .all()
    )

    return [serialize(c) for c in cards]


def get_transactions(db, actor, card_id=None, limit=10, **kwargs):

    # sanitize input
    if card_id is None:
        return {"error": "card_id missing"}

    try:
        card_id = int(card_id)
    except:
        return {"error": "invalid card_id"}

    card = (
        db.query(Card)
        .filter(Card.id == card_id)
        .first()
    )

    if not card:
        return {"error": f"Card {card_id} not found"}

    if actor.role == "AUTHENTICATED_CUSTOMER":

        actor_customer = (
            db.query(Customer)
            .filter(Customer.id == actor.customer_id)
            .first()
        )

        if not actor_customer:
            return {"error": "customer not found"}

        if card.customer_id != actor_customer.id:
            return {"error": "unauthorized"}

    txns = (
        db.query(CardTransaction)
        .filter(CardTransaction.card_id == card_id)
        .limit(limit)
        .all()
    )

    return [serialize(txn) for txn in txns]