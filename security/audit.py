from models import AuditLog

def log_audit(db, actor, action, resource, details=""):

    log = AuditLog(
        username=actor.username,
        role=actor.role,
        action=action,
        resource=resource,
        details=details
    )

    db.add(log)
    db.commit()