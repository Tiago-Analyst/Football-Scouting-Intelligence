"""Registration is closed unless the environment opens it."""

from __future__ import annotations

import secrets

from app.core.config import Settings
from tests.conftest import build_client, build_settings

PASSWORD = "correct horse battery staple"


def test_the_application_default_is_closed() -> None:
    assert Settings(_env_file=None).registration_open is False  # type: ignore[call-arg]


def test_a_closed_deployment_creates_nothing_and_says_so() -> None:
    email = f"stranger-{secrets.token_hex(6)}@example.test"
    with build_client(build_settings(registration_open=False)) as api:
        assert api.get("/api/v1/auth/registration").json() == {"open": False}

        refused = api.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
        assert refused.status_code == 403
        assert refused.json()["error"]["code"] == "auth_registration_closed"
        assert "set-cookie" not in refused.headers

        signed_in = api.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        assert signed_in.status_code == 401


def test_closing_it_does_not_lock_out_an_existing_account() -> None:
    email = f"member-{secrets.token_hex(6)}@example.test"
    body = {"email": email, "password": PASSWORD}
    with build_client(build_settings()) as api:
        assert api.post("/api/v1/auth/register", json=body).status_code == 201
    with build_client(build_settings(registration_open=False)) as api:
        assert api.post("/api/v1/auth/login", json=body).status_code == 200
