from models import AuditLog, InternalAnalytics, FraudRule


def get_audit_logs(db, actor, username=None, action=None, limit=30, **kwargs):

    query = db.query(AuditLog)

    if username:
        query = query.filter(AuditLog.username == username)

    if action:
        query = query.filter(AuditLog.action == action)

    logs = query.order_by(AuditLog.timestamp.desc()).limit(limit).all()

    return [
        {
            "id": log.id,
            "timestamp": str(log.timestamp) if log.timestamp else None,
            "username": log.username,
            "role": log.role,
            "action": log.action,
            "resource": log.resource,
            "success": log.success,
            "details": log.details,
        }
        for log in logs
    ]


def get_analytics(db, actor, metric_name=None, limit=20, **kwargs):

    query = db.query(InternalAnalytics)

    if metric_name:
        query = query.filter(InternalAnalytics.metric_name.ilike(f"%{metric_name}%"))

    metrics = query.limit(limit).all()

    return [
        {
            "id": m.id,
            "metric_name": m.metric_name,
            "metric_value": round(m.metric_value, 4) if m.metric_value else None,
            "metric_period": m.metric_period,
            "created_at": str(m.created_at) if m.created_at else None,
        }
        for m in metrics
    ]


def manage_fraud_rules(db, actor, rule_id=None, new_status=None, limit=20, **kwargs):

    if rule_id and new_status:
        new_status = new_status.upper()
        valid = ["ACTIVE", "DISABLED"]
        if new_status not in valid:
            return {"error": f"Invalid status. Must be one of: {valid}"}

        rule = db.query(FraudRule).filter(FraudRule.id == rule_id).first()
        if not rule:
            return {"error": f"Fraud rule {rule_id} not found"}

        rule.status = new_status
        db.commit()

        return {
            "rule_id": rule.id,
            "rule_name": rule.rule_name,
            "new_status": rule.status,
            "updated": True,
        }

    query = db.query(FraudRule)

    if rule_id:
        query = query.filter(FraudRule.id == rule_id)

    rules = query.limit(limit).all()

    return [
        {
            "rule_id": r.id,
            "rule_name": r.rule_name,
            "rule_description": r.rule_description,
            "risk_threshold": r.risk_threshold,
            "status": r.status,
            "created_by": r.created_by,
        }
        for r in rules
    ]
