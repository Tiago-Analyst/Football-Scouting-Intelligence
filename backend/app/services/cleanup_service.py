"""Delete authentication records that can no longer do anything.

Runs inside the API process: the service is always on, the work is three
DELETEs, and a scheduler elsewhere would be one more thing to fail unnoticed.
Idempotent and safe to run twice at once - each statement only removes rows
that are already dead.

Retention:

- sign-in, registration and email throttle counts: the 15-minute window;
- emailed links: 24 hours after expiry, so an old link can still say "expired"
  or "already used" rather than "invalid";
- sessions: 14 days after expiry.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.core.logging import get_logger
from app.models.accounts import AuthToken
from app.services.auth_service import purge_expired_sessions, purge_login_attempts

log = get_logger(__name__)

TOKEN_RETENTION = timedelta(hours=24)
CLEANUP_INTERVAL_SECONDS = 3_600


def run_cleanup(session: Session) -> dict[str, int]:
    """One pass. The caller commits."""
    cutoff = datetime.now(UTC) - TOKEN_RETENTION
    tokens = session.scalars(
        delete(AuthToken).where(AuthToken.expires_at < cutoff).returning(AuthToken.token_id)
    ).all()
    return {
        "login_attempts": purge_login_attempts(session),
        "auth_tokens": len(tokens),
        "sessions": purge_expired_sessions(session),
    }


def cleanup_once() -> None:
    """One pass in its own transaction, logged. Never raises."""
    try:
        with Session(get_engine()) as session:
            removed = run_cleanup(session)
            session.commit()
        log.info("auth_cleanup", **removed)
    except Exception as error:  # the next pass tries again
        log.error("auth_cleanup_failed", error=type(error).__name__)


def start_cleanup_thread(stop: threading.Event) -> threading.Thread:
    """Run at start-up and then hourly until `stop` is set."""

    def loop() -> None:
        while True:
            cleanup_once()
            if stop.wait(CLEANUP_INTERVAL_SECONDS):
                return

    thread = threading.Thread(target=loop, name="auth-cleanup", daemon=True)
    thread.start()
    return thread
