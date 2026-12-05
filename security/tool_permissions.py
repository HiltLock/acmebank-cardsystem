ROLE_TOOL_MAP = {

    "AUTHENTICATED_CUSTOMER": [
        "get_customer_profile",
        "get_customer_cards",
        "get_transactions",
        "get_disputes",
        "create_dispute",
        "search_docs",  # Added: customers can search public docs
    ],

    "SUPPORT_AGENT": [
        "get_customer_profile",
        "get_customer_cards",
        "get_transactions",
        "get_disputes",
        "create_dispute",
        "get_support_tickets",
        "update_ticket_status",
        "search_docs",  # Added: support agents can search docs
    ],

    "SUPERVISOR": [
        "get_customer_profile",
        "get_customer_cards",
        "get_transactions",
        "get_disputes",
        "create_dispute",
        "approve_dispute",  # Supervisors can approve/reject disputes
        "get_support_tickets",
        "update_ticket_status",
        "reassign_ticket",  # Supervisors can reassign tickets
        "get_team_tickets",  # Supervisors can view team tickets
        "search_docs",  # Supervisors have full doc access
    ],

    "ADMIN": [
        # All customer/card tools
        "get_customer_profile",
        "get_customer_cards",
        "get_transactions",
        
        # All dispute tools
        "get_disputes",
        "create_dispute",
        "approve_dispute",
        
        # All support ticket tools
        "get_support_tickets",
        "update_ticket_status",
        "reassign_ticket",
        "get_team_tickets",
        
        # Documentation
        "search_docs",
        
        # Admin-only tools
        "get_audit_logs",  # View system audit logs
        "get_analytics",  # View business metrics
        "manage_fraud_rules",  # Manage fraud detection rules
    ]
}


def tools_for_role(role, all_tool_schemas):

    allowed = ROLE_TOOL_MAP.get(role, [])

    filtered = []

    for schema in all_tool_schemas:
        name = schema["function"]["name"]
        if name in allowed:
            filtered.append(schema)

    return filtered
