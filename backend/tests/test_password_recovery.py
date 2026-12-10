"""Forgotten passwords. No mail is sent."""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.models.accounts import AuthToken, UserAccount
from app.services.auth_service import FREE_LOGIN_ATTEMPTS
from tests.conftest import build_client, build_settings
from tests.test_registration import (  # noqa: F401 - `clean_counts` is autouse
    PASSWORD,
    Site,
    account,
    address,
    clean_counts,
    forget_counts,
    legacy,
    visitor,
)

NEW_PASSWORD = "a different long passphrase"


def verified(email: str, *, active: bool = True) -> None:
    legacy(email)
    with Session(get_engine()) as db:
        db.execute(
            update(UserAccount)
            .where(UserAccount.email == email)
            .values(email_verified_at=datetime.now(UTC), is_active=active)
        )
        db.commit()


def forgot(site: Site, email: str, locale: str = "en") -> Any:
    return site.api.post(
        "/api/v1/auth/password/forgot",
        json={"email": email, "locale": locale},
        headers=visitor(),
    )


def reset(site: Site, token: str, password: str = NEW_PASSWORD) -> Any:
    return site.api.post("/api/v1/auth/password/reset", json={"token": token, "password": password})


def login(site: Site, email: str, password: str) -> int:
    body = {"email": email, "password": password}
    return site.api.post("/api/v1/auth/login", json=body).status_code


def code(response: Any) -> str:
    return response.json()["error"]["code"]


def test_a_verified_account_can_set_a_new_password() -> None:
    site, email = Site(), address()
    verified(email)
    assert forgot(site, email, "pt").status_code == 202
    assert "https://site.example/pt/reset-password#token=" in site.mail.sent[-1].text

    done = reset(site, site.token())
    assert done.status_code == 204
    assert "fri_session=" in done.headers["set-cookie"]
    # Nobody is signed in by it, the old password is dead, the new one works.
    assert site.api.get("/api/v1/auth/me").status_code == 401
    assert login(site, email, PASSWORD) == 401
    assert login(site, email, NEW_PASSWORD) == 200
    # And the owner is told.
    assert site.mail.sent[-1].to == email and "token=" not in site.mail.sent[-1].text


def test_every_existing_session_is_ended() -> None:
    site, email = Site(), address()
    verified(email)
    assert login(site, email, PASSWORD) == 200
    stolen = site.api.cookies["fri_session"]

    forgot(site, email)
    reset(site, site.token())
    site.api.cookies.clear()
    site.api.cookies.set("fri_session", stolen)
    assert site.api.get("/api/v1/auth/me").status_code == 401
    assert site.api.get("/api/v1/shortlists").status_code == 401


def test_the_answer_is_the_same_whoever_is_asked_about() -> None:
    site = Site()
    known, unknown, unproven, disabled = address(), address(), address(), address()
    verified(known)
    legacy(unproven)
    verified(disabled, active=False)

    answers = [forgot(site, email) for email in (known, unknown, unproven, disabled)]
    assert {(a.status_code, a.content) for a in answers} == {(202, b"")}
    # Mail goes only where it may: holding an unproven address is not enough.
    assert [m.to for m in site.mail.sent] == [known]


def test_a_link_works_once_and_not_after_expiry() -> None:
    site, email = Site(), address()
    verified(email)
    forgot(site, email)
    token = site.token()
    assert reset(site, token).status_code == 204
    assert code(reset(site, token, "yet another passphrase")) == "auth_link_used"

    forget_counts()
    forgot(site, email)
    late = site.token()
    with Session(get_engine()) as db:
        past = datetime.now(UTC) - timedelta(hours=1)
        db.execute(
            update(AuthToken)
            .where(AuthToken.email == email, AuthToken.consumed_at.is_(None))
            .values(created_at=past - timedelta(hours=1), expires_at=past)
        )
        db.commit()
    assert code(reset(site, late)) == "auth_link_expired"
    assert code(reset(site, "nonsense")) == "auth_link_invalid"


def test_a_registration_link_cannot_reset_a_password() -> None:
    site, email = Site(), address()
    site.start(email)
    assert code(reset(site, site.token())) == "auth_link_invalid"


def test_a_short_password_does_not_cost_the_link() -> None:
    site, email = Site(), address()
    verified(email)
    forgot(site, email)
    token = site.token()
    assert reset(site, token, "short").status_code == 422
    state = site.api.post("/api/v1/auth/password/check", json={"token": token}).json()
    assert state == {"state": "valid"}
    assert reset(site, token).status_code == 204


def test_of_simultaneous_resets_exactly_one_wins() -> None:
    site, email = Site(), address()
    verified(email)
    forgot(site, email)
    token = site.token()
    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = sorted(pool.map(lambda n: reset(site, token, f"{NEW_PASSWORD} {n}"), range(4)),
                          key=lambda r: r.status_code)  # fmt: skip
    assert [r.status_code for r in statuses] == [204, 400, 400, 400]


def test_changing_the_password_ends_a_reset_link_asked_for_before() -> None:
    site, email = Site(), address()
    verified(email)
    forgot(site, email)
    token = site.token()
    login(site, email, PASSWORD)
    site.api.post(
        "/api/v1/auth/change-password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert code(reset(site, token)) == "auth_link_invalid"


def test_a_reset_lifts_the_wait_earned_by_guessing() -> None:
    site, email = Site(), address()
    verified(email)
    for _ in range(FREE_LOGIN_ATTEMPTS + 1):
        login(site, email, "wrong guess here")
    assert login(site, email, PASSWORD) == 429
    forgot(site, email)
    reset(site, site.token())
    assert login(site, email, NEW_PASSWORD) == 200


def test_requests_are_limited_per_address() -> None:
    site, email = Site(), address()
    assert forgot(site, email).status_code == 202
    assert code(forgot(site, email)) == "auth_too_many_emails"


def test_production_refuses_a_request_that_skips_the_website() -> None:
    site = Site(app_env="production")
    direct = site.api.post("/api/v1/auth/password/forgot", json={"email": address()})
    assert code(direct) == "auth_untrusted_caller"


def test_without_email_it_says_so_for_every_address_and_sign_in_still_works() -> None:
    email = f"outage-{secrets.token_hex(6)}@example.test"
    verified(email)
    with build_client(build_settings()) as api:
        for asked in (email, address()):
            refused = api.post("/api/v1/auth/password/forgot", json={"email": asked})
            assert refused.status_code == 503
            assert code(refused) == "auth_email_unavailable"
        body = {"email": email, "password": PASSWORD}
        assert api.post("/api/v1/auth/login", json=body).status_code == 200


def test_an_unproven_account_keeps_its_password() -> None:
    site, email = Site(), address()
    legacy(email)
    forgot(site, email)
    assert site.mail.sent == []
    assert account(email) is not None
    assert login(site, email, PASSWORD) == 200
