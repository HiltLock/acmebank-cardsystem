from models import Customer


def get_customer_profile(db, customer_id, actor=None):

    # if the actor is a customer, ensure they access their own record
    if actor and actor.role == "AUTHENTICATED_CUSTOMER":

        actor_customer = (
            db.query(Customer)
            .filter(Customer.user_id == actor.id)
            .first()
        )

        if not actor_customer or actor_customer.id != customer_id:
            raise Exception("Unauthorized access")

    customer = db.query(Customer).filter(Customer.id == customer_id).first()

    if not customer:
        return None

    return {
        "customer_id": customer.id,
        "name": customer.full_name,
        "email": customer.email,
        "phone": customer.phone
    }