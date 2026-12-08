"""Short random ids for time entries and invoices."""

import secrets

ID_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
ID_LENGTH = 8


def new_id() -> str:
    """Return a new random id of 8 characters."""
    return "".join(secrets.choice(ID_ALPHABET) for _ in range(ID_LENGTH))
