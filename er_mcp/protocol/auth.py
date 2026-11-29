import secrets


def authorized(expected: str, authorization: str) -> bool:
    if not expected:
        return True
    prefix, _, value = authorization.partition(" ")
    return prefix.lower() == "bearer" and secrets.compare_digest(value.encode(), expected.encode())
