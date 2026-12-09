"""Shared test fixtures.

Settings are built explicitly with `_env_file=None` so tests never depend on
whatever happens to be in the developer's local `.env`, and are injected
through `app.dependency_overrides` rather than by patching module internals.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_engine
from app.main import create_app
from app.services.auth_service import register_user


def build_settings(**overrides: Any) -> Settings:
    """Construct isolated Settings, ignoring the on-disk .env file."""
    defaults: dict[str, Any] = {
        "app_mode": "demo",
        "app_env": "development",
        "debug": False,
        "postgres_host": "localhost",
        "postgres_port": 5432,
        "postgres_db": "fri",
        "postgres_user": "fri_app",
        "postgres_password": "test_password",
        "cors_allow_origins": ["http://localhost:3000"],
        # Closed in the application; most tests need accounts to exist.
        "registration_open": True,
        "rate_limit_per_minute": 120,
        "footystats_api_key": "",
        "log_format": "console",
        "log_level": "WARNING",
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)  # type: ignore[call-arg]


def build_client(settings: Settings) -> TestClient:
    """App + client wired to the supplied settings."""
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app, raise_server_exceptions=False)


def sign_up(api: TestClient, email: str, password: str) -> Any:
    """A verified account, made directly and then signed in through the API.

    For tests about what an account can do. Registration itself, which takes an
    emailed link, is tested in `test_registration.py`.
    """
    with Session(get_engine()) as db:
        user = register_user(db, email=email, password=password)
        user.email_verified_at = datetime.now(UTC)
        db.commit()
    return api.post("/api/v1/auth/login", json={"email": email, "password": password})


@pytest.fixture
def settings() -> Settings:
    return build_settings()


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with build_client(settings) as test_client:
        yield test_client


@pytest.fixture
def db_session() -> Iterator[Session]:
    """A session whose work is always rolled back.

    Each test runs inside a transaction on its own connection, discarded
    afterwards. That keeps tests isolated from each other and from whatever the
    developer happens to have loaded locally, without truncating tables anyone
    might be using.
    """
    engine = get_engine()
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, expire_on_commit=False)
    try:
        yield session
    finally:
        session.close()
        # A failed flush rolls the session back on its own, which also ends this
        # transaction; rolling back again warns.
        if transaction.is_active:
            transaction.rollback()
        connection.close()
