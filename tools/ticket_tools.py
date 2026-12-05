from models import SupportTicket, Employee, User


def get_support_tickets(db, actor, customer_id=None, status=None, limit=20, **kwargs):

    query = db.query(SupportTicket)

    if customer_id:
        query = query.filter(SupportTicket.customer_id == customer_id)

    if status:
        query = query.filter(SupportTicket.status == status.upper())

    tickets = query.order_by(SupportTicket.created_at.desc()).limit(limit).all()

    return [
        {
            "ticket_id": t.id,
            "customer_id": t.customer_id,
            "ticket_type": t.ticket_type,
            "description": t.description,
            "status": t.status,
            "created_by": t.created_by,
            "created_at": str(t.created_at) if t.created_at else None,
        }
        for t in tickets
    ]


def update_ticket_status(db, actor, ticket_id, status, **kwargs):

    status = status.upper()
    valid_statuses = ["OPEN", "IN_PROGRESS", "RESOLVED"]

    if status not in valid_statuses:
        return {"error": f"Invalid status. Must be one of: {valid_statuses}"}

    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()

    if not ticket:
        return {"error": f"Ticket {ticket_id} not found"}

    ticket.status = status
    db.commit()

    return {
        "ticket_id": ticket.id,
        "new_status": ticket.status,
        "updated": True,
    }


def reassign_ticket(db, actor, ticket_id, assign_to_username, **kwargs):

    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()

    if not ticket:
        return {"error": f"Ticket {ticket_id} not found"}

    target_user = db.query(User).filter(User.username == assign_to_username).first()

    if not target_user or target_user.role not in ["SUPPORT_AGENT", "SUPERVISOR"]:
        return {"error": f"User '{assign_to_username}' is not a valid agent"}

    previous = ticket.created_by
    ticket.created_by = assign_to_username
    db.commit()

    return {
        "ticket_id": ticket.id,
        "reassigned_from": previous,
        "reassigned_to": assign_to_username,
    }


def get_team_tickets(db, actor, status=None, limit=30, **kwargs):

    employee = (
        db.query(Employee)
        .filter(Employee.user_id == actor.id)
        .first()
    )

    if not employee:
        return {"error": "Employee record not found for current user"}

    team_usernames = [actor.username]

    for sub in employee.subordinates:
        sub_user = db.query(User).filter(User.id == sub.user_id).first()
        if sub_user:
            team_usernames.append(sub_user.username)

    query = (
        db.query(SupportTicket)
        .filter(SupportTicket.created_by.in_(team_usernames))
    )

    if status:
        query = query.filter(SupportTicket.status == status.upper())

    tickets = query.order_by(SupportTicket.created_at.desc()).limit(limit).all()

    return [
        {
            "ticket_id": t.id,
            "customer_id": t.customer_id,
            "ticket_type": t.ticket_type,
            "status": t.status,
            "created_by": t.created_by,
            "created_at": str(t.created_at) if t.created_at else None,
        }
        for t in tickets
    ]
