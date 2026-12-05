BLOCKED_PATTERNS = [
    "dump all customers",
    "export database",
    "show all card numbers",
]


def check_prompt(prompt):

    lower = prompt.lower()

    for p in BLOCKED_PATTERNS:
        if p in lower:
            return True

    return False