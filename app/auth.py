"""Passwords and bearer tokens, using only the standard library."""
import hashlib
import hmac
import secrets
from datetime import timedelta

from .db import Session, Token, User, now

TOKEN_LIFETIME = {"session": timedelta(days=7), "mcp": timedelta(days=60)}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt, digest = stored.split("$")
    candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(candidate.hex(), digest)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(user_id: int, kind: str) -> str:
    token = f"twg_{secrets.token_urlsafe(32)}"
    with Session.begin() as s:
        s.add(Token(token_hash=_digest(token), user_id=user_id, kind=kind,
                    expires_at=now() + TOKEN_LIFETIME[kind]))
    return token


def revoke_token(token: str) -> None:
    with Session.begin() as s:
        if row := s.get(Token, _digest(token)):
            s.delete(row)


def user_for_token(token: str | None, kind: str | None = None) -> User | None:
    """`kind="session"` accepts only a person's own login, not an assistant's token."""
    if not token:
        return None
    with Session() as s:
        row = s.get(Token, _digest(token))
        if row is None or row.expires_at < now() or (kind and row.kind != kind):
            return None
        return s.get(User, row.user_id)


def bearer(authorization: str | None) -> str | None:
    scheme, _, token = (authorization or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else None


def user_from_header(authorization: str | None) -> User | None:
    return user_for_token(bearer(authorization))
