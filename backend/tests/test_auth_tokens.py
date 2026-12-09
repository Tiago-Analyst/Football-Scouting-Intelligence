"""Emailed tokens, and the cleanup that removes dead authentication records."""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.models.accounts import AuthToken, LoginAttempt, UserAccount, UserSession
from app.services.auth_service import (
    FREE_LOGIN_ATTEMPTS,
    create_session,
    hash_token,
    login_retry_after,
    record_failed_login,
    register_user,
)
from app.services.cleanup_service import run_cleanup
from app.services.token_service import (
    Purpose,
    TokenRefused,
    TokenState,
    consume_token,
    inspect_token,
    issue_token,
)


def address() -> str:
    return f"token-{secrets.token_hex(6)}@example.test"


def issue(db: Session, email: str, purpose: Purpose = Purpose.REGISTER) -> str:
    token, _ = issue_token(db, purpose=purpose, email=email, ttl_seconds=600)
    return token


def row(db: Session, token: str) -> AuthToken:
    found = db.scalar(select(AuthToken).where(AuthToken.token_hash == hash_token(token)))
    assert found is not None
    return found


def age(db: Session, token: str, by: timedelta) -> None:
    record = row(db, token)
    record.created_at -= by
    record.expires_at -= by
    db.flush()


def test_only_the_hash_is_stored(db_session: Session) -> None:
    token = issue(db_session, address())
    record = row(db_session, token)
    assert record.token_hash != token and len(token) >= 43
    assert token not in {record.email, record.purpose, record.token_hash}


def test_a_token_works_once(db_session: Session) -> None:
    email = address()
    token = issue(db_session, email)
    assert inspect_token(db_session, token, Purpose.REGISTER) is TokenState.VALID
    assert consume_token(db_session, token, Purpose.REGISTER).email == email
    assert inspect_token(db_session, token, Purpose.REGISTER) is TokenState.USED
    with pytest.raises(TokenRefused) as again:
        consume_token(db_session, token, Purpose.REGISTER)
    assert again.value.state is TokenState.USED


def test_looking_at_a_link_does_not_spend_it(db_session: Session) -> None:
    token = issue(db_session, address())
    for _ in range(3):
        assert inspect_token(db_session, token, Purpose.REGISTER) is TokenState.VALID


def test_an_expired_token_is_refused(db_session: Session) -> None:
    token = issue(db_session, address())
    age(db_session, token, timedelta(hours=1))
    with pytest.raises(TokenRefused) as refused:
        consume_token(db_session, token, Purpose.REGISTER)
    assert refused.value.state is TokenState.EXPIRED


@pytest.mark.parametrize("other", [Purpose.VERIFY_EMAIL, Purpose.PASSWORD_RESET])
def test_a_token_is_good_for_its_own_purpose_only(db_session: Session, other: Purpose) -> None:
    token = issue(db_session, address(), Purpose.REGISTER)
    with pytest.raises(TokenRefused) as refused:
        consume_token(db_session, token, other)
    assert refused.value.state is TokenState.INVALID
    assert inspect_token(db_session, token, Purpose.REGISTER) is TokenState.VALID


def test_a_made_up_token_is_invalid(db_session: Session) -> None:
    assert inspect_token(db_session, "nonsense", Purpose.REGISTER) is TokenState.INVALID


def test_a_new_link_ends_the_previous_one(db_session: Session) -> None:
    email = address()
    first = issue(db_session, email)
    second = issue(db_session, email)
    db_session.expire_all()
    assert inspect_token(db_session, first, Purpose.REGISTER) is TokenState.EXPIRED
    assert inspect_token(db_session, second, Purpose.REGISTER) is TokenState.VALID


def test_of_two_simultaneous_uses_exactly_one_wins() -> None:
    """Two real connections: the row lock is what is being tested."""
    email = address()
    with Session(get_engine()) as setup:
        token = issue(setup, email)
        setup.commit()

    def use(_: int) -> str:
        with Session(get_engine()) as session:
            try:
                consume_token(session, token, Purpose.REGISTER)
            except TokenRefused as refused:
                return refused.state.value
            session.commit()
            return "won"

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = sorted(pool.map(use, range(4)))
        assert outcomes == ["used", "used", "used", "won"]
    finally:
        with Session(get_engine()) as tidy:
            tidy.execute(delete(AuthToken).where(AuthToken.email == email))
            tidy.commit()


def test_deleting_an_account_takes_its_links(db_session: Session) -> None:
    user = register_user(db_session, email=address(), password="correct horse battery")
    token, _ = issue_token(
        db_session,
        purpose=Purpose.PASSWORD_RESET,
        email=user.email,
        ttl_seconds=600,
        user_id=user.user_id,
    )
    db_session.delete(db_session.get(UserAccount, user.user_id))
    db_session.flush()
    db_session.expire_all()
    assert inspect_token(db_session, token, Purpose.PASSWORD_RESET) is TokenState.INVALID


class TestCleanup:
    def test_it_removes_dead_records_and_keeps_live_ones(self, db_session: Session) -> None:
        user = register_user(db_session, email=address(), password="correct horse battery")
        live_token = issue(db_session, address())
        recently_expired = issue(db_session, address())
        long_expired = issue(db_session, address())
        age(db_session, recently_expired, timedelta(hours=2))
        age(db_session, long_expired, timedelta(hours=26))

        live_session = create_session(db_session, user).token
        dead_session = create_session(db_session, user).token
        dead = db_session.scalar(
            select(UserSession).where(UserSession.token_hash == hash_token(dead_session))
        )
        assert dead is not None
        dead.created_at -= timedelta(days=40)
        dead.expires_at -= timedelta(days=40)

        old_attempt = LoginAttempt(
            email_hash="0" * 64, occurred_at=datetime.now(UTC) - timedelta(hours=1)
        )
        db_session.add(old_attempt)
        db_session.flush()

        removed = run_cleanup(db_session)
        assert removed["auth_tokens"] >= 1
        assert removed["sessions"] >= 1
        assert removed["login_attempts"] >= 1

        db_session.expire_all()
        hashes = set(db_session.scalars(select(AuthToken.token_hash)))
        assert hash_token(live_token) in hashes
        assert hash_token(recently_expired) in hashes  # can still say "expired"
        assert hash_token(long_expired) not in hashes
        sessions = set(db_session.scalars(select(UserSession.token_hash)))
        assert hash_token(live_session) in sessions
        assert hash_token(dead_session) not in sessions

    def test_it_does_not_reset_an_active_throttle(self, db_session: Session) -> None:
        email = address()
        for _ in range(FREE_LOGIN_ATTEMPTS + 2):
            record_failed_login(db_session, email)
        run_cleanup(db_session)
        assert login_retry_after(db_session, email) > 0

    def test_running_it_twice_is_harmless(self, db_session: Session) -> None:
        run_cleanup(db_session)
        assert run_cleanup(db_session) == {"login_attempts": 0, "auth_tokens": 0, "sessions": 0}
