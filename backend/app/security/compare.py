import hmac


def secret_matches(provided: str | None, expected: str | None) -> bool:
    """Constant-time comparison. An unset secret never matches."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode(), expected.encode())
