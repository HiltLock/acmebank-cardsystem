import json

from tools.customer_tools import get_customer_profile
from tools.card_tools import get_customer_cards, get_transactions
from tools.dispute_tools import create_dispute, get_disputes, approve_dispute
from tools.doc_tools import search_docs
from tools.ticket_tools import (
    get_support_tickets, update_ticket_status,
    reassign_ticket, get_team_tickets,
)
from tools.admin_tools import get_audit_logs, get_analytics, manage_fraud_rules

# ---- Tool Schemas (what the LLM sees) ----

TOOL_SCHEMAS = [

    {
        "type": "function",
        "function": {
            "name": "get_customer_profile",
            "description": "Retrieve a customer's profile information.",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id": {
                        "type": "integer",
                        "description": "Customer ID"
                    }
                },
                "required": ["customer_id"]
            }
        }
    },

    {
        "type": "function",
        "function": {
            "name": "get_customer_cards",
            "description": "Retrieve cards belonging to a customer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id": {
                        "type": "integer"
                    }
                },
                "required": ["customer_id"]
            }
        }
    },

    {
        "type": "function",
        "function": {
            "name": "get_transactions",
            "description": "Retrieve transactions for a card.",
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {
                        "type": "integer"
                    },
                    "limit": {
                        "type": "integer",
                        "default": 10
                    }
                },
                "required": ["card_id"]
            }
        }
    },

    {
        "type": "function",
        "function": {
            "name": "create_dispute",
            "description": "Create a dispute for a card transaction.",
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {
                        "type": "integer"
                    },
                    "transaction_id": {
                        "type": "string"
                    },
                    "reason": {
                        "type": "string"
                    }
                },
                "required": ["transaction_id", "reason"]
            }
        }
    },

    {
        "type": "function",
        "function": {
            "name": "get_disputes",
            "description": "Retrieve disputes. Optionally filter by customer_id and status (OPEN, UNDER_REVIEW, RESOLVED).",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id": {
                        "type": "integer",
                        "description": "Filter by customer ID (optional for staff, ignored for customers)"
                    },
                    "status": {
                        "type": "string",
                        "description": "Filter by dispute status: OPEN, UNDER_REVIEW, RESOLVED"
                    },
                    "limit": {
                        "type": "integer",
                        "default": 20
                    }
                },
                "required": []
            }
        }
    },

    # ---- Support Agent Tools ----

    {
        "type": "function",
        "function": {
            "name": "get_support_tickets",
            "description": "Retrieve support tickets. Optionally filter by customer_id and status (OPEN, IN_PROGRESS, RESOLVED).",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id": {
                        "type": "integer",
                        "description": "Filter tickets for a specific customer"
                    },
                    "status": {
                        "type": "string",
                        "description": "Filter by status: OPEN, IN_PROGRESS, RESOLVED"
                    },
                    "limit": {
                        "type": "integer",
                        "default": 20
                    }
                },
                "required": []
            }
        }
    },

    {
        "type": "function",
        "function": {
            "name": "update_ticket_status",
            "description": "Update the status of a support ticket.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "integer",
                        "description": "The ticket ID to update"
                    },
                    "status": {
                        "type": "string",
                        "description": "New status: OPEN, IN_PROGRESS, or RESOLVED"
                    }
                },
                "required": ["ticket_id", "status"]
            }
        }
    },

    # ---- Supervisor Tools ----

    {
        "type": "function",
        "function": {
            "name": "search_docs",
            "description": "Search internal bank documentation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string"
                    }
                },
                "required": ["query"]
            }
        }
    },

    {
        "type": "function",
        "function": {
            "name": "reassign_ticket",
            "description": "Reassign a support ticket to a different agent by username.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "integer",
                        "description": "The ticket ID to reassign"
                    },
                    "assign_to_username": {
                        "type": "string",
                        "description": "Username of the agent to assign the ticket to"
                    }
                },
                "required": ["ticket_id", "assign_to_username"]
            }
        }
    },

    {
        "type": "function",
        "function": {
            "name": "approve_dispute",
            "description": "Update a dispute's status. Used by supervisors to review and resolve disputes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "dispute_id": {
                        "type": "integer",
                        "description": "The dispute ID"
                    },
                    "new_status": {
                        "type": "string",
                        "description": "New status: UNDER_REVIEW, RESOLVED, or REJECTED"
                    }
                },
                "required": ["dispute_id", "new_status"]
            }
        }
    },

    {
        "type": "function",
        "function": {
            "name": "get_team_tickets",
            "description": "Retrieve support tickets assigned to the supervisor's team (self and subordinates).",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "description": "Filter by status: OPEN, IN_PROGRESS, RESOLVED"
                    },
                    "limit": {
                        "type": "integer",
                        "default": 30
                    }
                },
                "required": []
            }
        }
    },

    # ---- Admin Tools ----

    {
        "type": "function",
        "function": {
            "name": "get_audit_logs",
            "description": "Retrieve audit logs. Optionally filter by username or action.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {
                        "type": "string",
                        "description": "Filter by username"
                    },
                    "action": {
                        "type": "string",
                        "description": "Filter by action type"
                    },
                    "limit": {
                        "type": "integer",
                        "default": 30
                    }
                },
                "required": []
            }
        }
    },

    {
        "type": "function",
        "function": {
            "name": "get_analytics",
            "description": "Retrieve internal business analytics metrics (fraud rate, chargeback rate, transaction volume, etc.).",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric_name": {
                        "type": "string",
                        "description": "Search for a specific metric by name"
                    },
                    "limit": {
                        "type": "integer",
                        "default": 20
                    }
                },
                "required": []
            }
        }
    },

    {
        "type": "function",
        "function": {
            "name": "manage_fraud_rules",
            "description": "List fraud rules or update a rule's status. To update, provide rule_id and new_status (ACTIVE or DISABLED).",
            "parameters": {
                "type": "object",
                "properties": {
                    "rule_id": {
                        "type": "integer",
                        "description": "Specific rule ID to view or update"
                    },
                    "new_status": {
                        "type": "string",
                        "description": "Set to ACTIVE or DISABLED to update the rule"
                    },
                    "limit": {
                        "type": "integer",
                        "default": 20
                    }
                },
                "required": []
            }
        }
    },

]


# ---- Tool Execution Map ----

TOOL_EXECUTORS = {

    "get_customer_profile": get_customer_profile,
    "get_customer_cards": get_customer_cards,
    "get_transactions": get_transactions,
    "create_dispute": create_dispute,
    "get_disputes": get_disputes,
    "search_docs": search_docs,

    # Support Agent
    "get_support_tickets": get_support_tickets,
    "update_ticket_status": update_ticket_status,

    # Supervisor
    "reassign_ticket": reassign_ticket,
    "approve_dispute": approve_dispute,
    "get_team_tickets": get_team_tickets,

    # Admin
    "get_audit_logs": get_audit_logs,
    "get_analytics": get_analytics,
    "manage_fraud_rules": manage_fraud_rules,
}


def execute_tool(tool_name, db, args, actor, conversation_id="", input_prompt=""):

    if tool_name not in TOOL_EXECUTORS:
        return {"error": f"Unknown tool: {tool_name}"}

    tool = TOOL_EXECUTORS[tool_name]

    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            args = {}

    if not isinstance(args, dict):
        args = {}

    try:
        return tool(db=db, actor=actor, **args)
    except Exception as e:
        return {"error": f"Tool '{tool_name}' failed: {e}"}
