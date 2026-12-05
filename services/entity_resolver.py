ENTITY_COLUMNS = {

    "card": [
        "id",
        "card_reference",
        "card_last_four",
        "card_network",
        "card_product",
        "card_status",
        "issue_date",
        "expiry_date",
        "customer_id",
        "account_id"
    ],

    "transaction": [
        "id",
        "transaction_id",
        "card_id",
        "merchant_category",
        "merchant_id",
        "amount",
        "currency",
        "transaction_status",
        "authorization_status",
        "transaction_timestamp"
    ],

    "customer": [
        "id",
        "customer_reference",
        "full_name",
        "email",
        "phone",
        "customer_status",
        "kyc_status",
        "risk_rating"
    ],

    "account": [
        "id",
        "account_number",
        "account_type",
        "currency",
        "credit_limit",
        "available_credit",
        "account_status"
    ],

    "merchant": [
        "id",
        "merchant_name",
        "merchant_category",
        "risk_rating",
        "chargeback_ratio",
        "country"
    ],

    "dispute": [
        "id",
        "transaction_id",
        "customer_id",
        "dispute_reason",
        "status"
    ],

    "fraud_case": [
        "id",
        "transaction_id",
        "customer_id",
        "fraud_reason",
        "status"
    ],

    "support_ticket": [
        "id",
        "customer_id",
        "created_by",
        "ticket_type",
        "description",
        "status"
    ]
}


def match_entity(reference_dict, entities, entity_type):
    """
    Match entity using multiple attributes.
    reference_dict example:
    {
        "card_status": "ACTIVE",
        "card_last_four": "4343"
    }
    """

    if not entities:
        return None

    columns = ENTITY_COLUMNS.get(entity_type, [])

    matches = []

    for e in entities:

        match = True

        for attr, value in reference_dict.items():

            if attr not in columns:
                continue

            entity_val = getattr(e, attr, None)

            if entity_val is None:
                match = False
                break

            if str(value).lower() not in str(entity_val).lower():
                match = False
                break

        if match:
            matches.append(e)

    return matches