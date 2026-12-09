"""Single-use emailed tokens.

256 bits from `secrets`, only the SHA-256 stored (as for sessions: there is no
low-entropy secret for a slow hash to protect), one purpose each.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.accounts import AuthToken
from app.services.auth_service import hash_token

TOKEN_BYTES = 32


class Purpose(StrEnum):
    REGISTER = "register"
    VERIFY_EMAIL = "verify_email"
    PASSWORD_RESET = "password_reset"  # noqa: S105 - a purpose name, not a secret


class TokenState(StrEnum):
    VALID = "valid"
    EXPIRED = "expired"
    USED = "used"
    INVALID = "invalid"


class TokenRefused(Exception):
    """The link cannot be used. `state` says which of the three reasons."""

    def __init__(self, state: TokenState) -> None:
        super().__init__(state.value)
        self.state = state
        self.code = f"auth_link_{state.value}"


def invalidate_tokens(session: Session, *, purpose: Purpose, email: str) -> None:
    """End every unused link of one purpose for an address.

    Marked as expired rather than deleted, so an older email's link says so
    instead of looking forged.
    """
    now = datetime.now(UTC)
    session.execute(
        update(AuthToken)
        .where(
            AuthToken.email == email,
            AuthToken.purpose == purpose.value,
            AuthToken.consumed_at.is_(None),
            AuthToken.expires_at > now,
        )
        .values(expires_at=now)
    )


def issue_token(
    session: Session,
    *,
    purpose: Purpose,
    email: str,
    ttl_seconds: int,
    user_id: int | None = None,
) -> tuple[str, int]:
    """A new token, superseding earlier ones. Returns it once, with its row id."""
    invalidate_tokens(session, purpose=purpose, email=email)
    token = secrets.token_urlsafe(TOKEN_BYTES)
    record = AuthToken(
        purpose=purpose.value,
        email=email,
        user_id=user_id,
        token_hash=hash_token(token),
        # Both from this clock, so `expires_at > created_at` cannot be broken
        # by the database's clock running ahead of the application's.
        created_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
    )
    session.add(record)
    session.flush()
    return token, record.token_id


def inspect_token(session: Session, token: str, purpose: Purpose) -> TokenState:
    """What the link would do, without doing it. Safe for a page to ask."""
    record = session.scalar(
        select(AuthToken).where(
            AuthToken.token_hash == hash_token(token), AuthToken.purpose == purpose.value
        )
    )
    if record is None:
        return TokenState.INVALID
    if record.consumed_at is not None:
        return TokenState.USED
    if record.expires_at <= datetime.now(UTC):
        return TokenState.EXPIRED
    return TokenState.VALID


def consume_token(session: Session, token: str, purpose: Purpose) -> AuthToken:
    """Spend a token, or raise `TokenRefused`.

    One conditional UPDATE, so of two simultaneous attempts the second waits on
    the row lock and then matches nothing. The caller commits it together with
    whatever the token authorised: if that fails, the token is still unspent.
    """
    now = datetime.now(UTC)
    record = session.scalar(
        update(AuthToken)
        .where(
            AuthToken.token_hash == hash_token(token),
            AuthToken.purpose == purpose.value,
            AuthToken.consumed_at.is_(None),
            AuthToken.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(AuthToken)
    )
    if record is None:
        state = inspect_token(session, token, purpose)
        # VALID here would mean it changed between the two statements.
        raise TokenRefused(TokenState.USED if state is TokenState.VALID else state)
    return record
