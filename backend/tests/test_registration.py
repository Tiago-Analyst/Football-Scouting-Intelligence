"""Registration and verification through the emailed link. No mail is sent."""

from __future__ import annotations

import re
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_email_service
from app.core.config import Settings
from app.core.database import get_engine
from app.models.accounts import AuthToken, LoginAttempt, UserAccount
from app.services import email_service
from app.services.auth_service import EMAILS_PER_ADDRESS, EMAILS_PER_CALLER, register_user
from app.services.email_service import EmailService, TestEmailProvider
from tests.conftest import build_client, build_settings

PASSWORD = "correct horse battery staple"
CALLER_TOKEN = "caller-secret-for-tests"


def address() -> str:
    return f"new-{secrets.token_hex(6)}@example.test"


def visitor() -> dict[str, str]:
    return {"X-Caller-Address": secrets.token_hex(8), "X-Caller-Token": CALLER_TOKEN}


@pytest.fixture(autouse=True)
def clean_counts(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The overall send limit is shared by every test that asks for an email."""
    monkeypatch.setattr(email_service, "RETRY_AFTER_SECONDS", 0)
    forget_counts()
    yield
    forget_counts()


def forget_counts() -> None:
    with Session(get_engine()) as db:
        db.execute(delete(LoginAttempt))
        db.commit()


class Site:
    """The API with a fake mailbox."""

    def __init__(self, **overrides: Any) -> None:
        configured = {
            "app_public_url": "https://site.example",
            "resend_api_key": "re_never_used",
            "email_from": "no-reply@site.example",
            "caller_token": CALLER_TOKEN,
        }
        settings = build_settings(**{**configured, **overrides})
        self.mail = TestEmailProvider()
        self.api: TestClient = build_client(settings)
        service = EmailService(self.mail, settings)
        self.api.app.dependency_overrides[get_email_service] = lambda: service  # type: ignore[attr-defined]

    def start(self, email: str, locale: str = "en", headers: dict[str, str] | None = None) -> Any:
        return self.api.post(
            "/api/v1/auth/register/start",
            json={"email": email, "locale": locale},
            headers=headers or visitor(),
        )

    def token(self) -> str:
        found = re.search(r"#token=([\w-]+)", self.mail.sent[-1].text)
        assert found, "the last email has no token"
        return found.group(1)

    def complete(self, token: str, password: str = PASSWORD) -> Any:
        return self.api.post(
            "/api/v1/auth/register/complete", json={"token": token, "password": password}
        )

    def state(self, token: str) -> str:
        return self.api.post("/api/v1/auth/register/check", json={"token": token}).json()["state"]


def account(email: str) -> UserAccount | None:
    with Session(get_engine()) as db:
        return db.scalar(select(UserAccount).where(UserAccount.email == email))


def legacy(email: str) -> None:
    """An account made before addresses were proven."""
    with Session(get_engine()) as db:
        register_user(db, email=email, password=PASSWORD)
        db.commit()


class TestRegistering:
    def test_nothing_exists_until_the_link_is_used(self) -> None:
        site, email = Site(), address()
        assert site.start(email).status_code == 202
        assert account(email) is None
        assert site.mail.sent[-1].to == email

        done = site.complete(site.token())
        assert done.status_code == 201
        assert done.json()["email"] == email and done.json()["email_verified"] is True
        assert site.api.get("/api/v1/auth/me").status_code == 200

    def test_the_link_follows_the_language_and_the_configured_origin(self) -> None:
        site = Site()
        site.start(address(), "pt", headers={**visitor(), "Host": "evil.example"})
        assert "https://site.example/pt/register/complete#token=" in site.mail.sent[-1].text
        assert "evil.example" not in site.mail.sent[-1].text

    def test_the_old_one_step_registration_is_gone(self) -> None:
        site = Site()
        body = {"email": address(), "password": PASSWORD}
        assert site.api.post("/api/v1/auth/register", json=body).status_code == 404

    def test_a_password_cannot_be_chosen_without_the_link(self) -> None:
        """Pre-hijacking: asking for somebody's address plants nothing."""
        site, victim = Site(), address()
        site.api.post(
            "/api/v1/auth/register/start",
            json={"email": victim, "password": "attacker chose this"},
            headers=visitor(),
        )
        assert account(victim) is None
        login = {"email": victim, "password": "attacker chose this"}
        assert site.api.post("/api/v1/auth/login", json=login).status_code == 401

        assert site.complete(site.token(), "the victim's own password").status_code == 201
        site.api.post("/api/v1/auth/logout")
        assert site.api.post("/api/v1/auth/login", json=login).status_code == 401

    def test_looking_at_the_link_does_not_spend_it(self) -> None:
        site = Site()
        site.start(address())
        token = site.token()
        assert [site.state(token), site.state(token)] == ["valid", "valid"]
        assert site.complete(token).status_code == 201
        assert site.state(token) == "used"

    def test_a_link_works_once(self) -> None:
        site = Site()
        site.start(address())
        token = site.token()
        assert site.complete(token).status_code == 201
        again = site.complete(token, "another long password")
        assert again.status_code == 400
        assert again.json()["error"]["code"] == "auth_link_used"

    def test_an_expired_link_creates_nothing(self) -> None:
        site, email = Site(), address()
        site.start(email)
        token = site.token()
        with Session(get_engine()) as db:
            past = datetime.now(UTC) - timedelta(days=2)
            db.execute(
                update(AuthToken)
                .where(AuthToken.email == email)
                .values(created_at=past - timedelta(days=1), expires_at=past)
            )
            db.commit()
        refused = site.complete(token)
        assert refused.json()["error"]["code"] == "auth_link_expired"
        assert account(email) is None

    def test_a_made_up_link_is_invalid(self) -> None:
        assert Site().complete("nonsense").json()["error"]["code"] == "auth_link_invalid"

    def test_a_short_password_does_not_cost_the_link(self) -> None:
        site = Site()
        site.start(address())
        token = site.token()
        assert site.complete(token, "short").status_code == 422
        assert site.state(token) == "valid"
        assert site.complete(token).status_code == 201

    def test_a_known_address_gets_the_same_answer_and_a_different_email(self) -> None:
        site, taken, free = Site(), address(), address()
        legacy(taken)
        answers = [site.start(taken), site.start(free)]
        assert [a.status_code for a in answers] == [202, 202]
        assert answers[0].content == answers[1].content
        assert "token=" not in site.mail.sent[0].text
        assert "token=" in site.mail.sent[1].text

    def test_a_failed_send_is_recovered_by_asking_again(self) -> None:
        site, email = Site(), address()
        site.mail.fail = True
        assert site.start(email).status_code == 202  # the same answer as ever
        assert site.mail.sent == []

        site.mail.fail = False
        forget_counts()  # stands for waiting out the cooldown
        site.start(email)
        assert site.complete(site.token()).status_code == 201

    def test_a_resent_link_replaces_the_earlier_one(self) -> None:
        site, email = Site(), address()
        site.start(email)
        first = site.token()
        forget_counts()
        site.start(email)
        assert site.state(first) == "expired"
        assert site.state(site.token()) == "valid"


class TestEmailLimits:
    def test_one_address_has_a_cooldown_and_a_ceiling(self) -> None:
        site, email = Site(), address()
        assert site.start(email).status_code == 202
        refused = site.start(email)
        assert refused.status_code == 429
        assert refused.json()["error"]["code"] == "auth_too_many_emails"
        assert 0 < int(refused.headers["retry-after"]) <= 61

        for _ in range(EMAILS_PER_ADDRESS - 1):
            self._age_counts(seconds=61)
            assert site.start(email).status_code == 202
        self._age_counts(seconds=61)
        assert site.start(email).status_code == 429
        assert len(site.mail.sent) == EMAILS_PER_ADDRESS

    def test_one_visitor_cannot_work_through_a_list(self) -> None:
        site, who = Site(), visitor()
        for _ in range(EMAILS_PER_CALLER):
            assert site.start(address(), headers=who).status_code == 202
        assert site.start(address(), headers=who).status_code == 429
        assert site.start(address()).status_code == 202

    def test_production_refuses_a_request_that_skips_the_website(self) -> None:
        site = Site(app_env="production")
        direct = site.api.post("/api/v1/auth/register/start", json={"email": address()})
        assert direct.status_code == 403
        assert direct.json()["error"]["code"] == "auth_untrusted_caller"
        assert site.mail.sent == []

    @staticmethod
    def _age_counts(*, seconds: int) -> None:
        with Session(get_engine()) as db:
            for row in db.scalars(select(LoginAttempt)):
                row.occurred_at -= timedelta(seconds=seconds)
            db.commit()


class TestClosedOrUnconfigured:
    @pytest.mark.parametrize(
        "overrides",
        [
            {"registration_open": False, "email_provider": "outbox",
             "app_public_url": "https://site.example"},
            {"email_provider": "resend", "app_public_url": "https://site.example"},
            {"email_provider": "outbox"},
            {"app_env": "production", "app_public_url": "https://site.example",
             "resend_api_key": "re_x", "email_from": "a@b.example"},
        ],
        ids=["closed", "no-provider-key", "no-public-url", "production-without-caller-token"],
    )  # fmt: skip
    def test_registration_does_not_open(self, overrides: dict[str, Any]) -> None:
        with build_client(build_settings(**overrides)) as api:
            assert api.get("/api/v1/auth/registration").json() == {"open": False}
            refused = api.post("/api/v1/auth/register/start", json={"email": address()})
            assert refused.status_code == 403
            assert refused.json()["error"]["code"] == "auth_registration_closed"

    def test_the_application_default_is_closed(self) -> None:
        assert Settings(_env_file=None).registration_open is False  # type: ignore[call-arg]

    def test_signing_in_does_not_depend_on_email(self) -> None:
        email = address()
        legacy(email)
        with build_client(build_settings(registration_open=False)) as api:
            body = {"email": email, "password": PASSWORD}
            assert api.post("/api/v1/auth/login", json=body).status_code == 200


class TestAnAccountOlderThanVerification:
    def sign_in(self, site: Site, email: str) -> None:
        body = {"email": email, "password": PASSWORD}
        assert site.api.post("/api/v1/auth/login", json=body).status_code == 200

    def ask(self, site: Site) -> Any:
        return site.api.post("/api/v1/auth/verify-email/request", json={"locale": "pt"})

    def confirm(self, site: Site, token: str) -> Any:
        return site.api.post("/api/v1/auth/verify-email/confirm", json={"token": token})

    def test_it_keeps_working_and_can_prove_its_address(self) -> None:
        site, email = Site(), address()
        legacy(email)
        self.sign_in(site, email)
        assert site.api.get("/api/v1/auth/me").json()["email_verified"] is False
        assert site.api.get("/api/v1/shortlists").status_code == 200

        assert self.ask(site).json() == {"sent": True}
        assert "/pt/verify-email#token=" in site.mail.sent[-1].text
        assert self.confirm(site, site.token()).json()["email_verified"] is True

    def test_the_link_alone_is_not_enough(self) -> None:
        """Holding the mailbox does not open what the account has saved."""
        site, email = Site(), address()
        legacy(email)
        self.sign_in(site, email)
        self.ask(site)
        token = site.token()
        site.api.post("/api/v1/auth/logout")
        assert self.confirm(site, token).status_code == 401
        assert account(email).email_verified_at is None  # type: ignore[union-attr]

    def test_another_account_cannot_spend_it(self) -> None:
        site, owner, other = Site(), address(), address()
        legacy(owner)
        legacy(other)
        self.sign_in(site, owner)
        self.ask(site)
        token = site.token()
        self.sign_in(site, other)
        assert self.confirm(site, token).json()["error"]["code"] == "auth_link_invalid"
        self.sign_in(site, owner)
        assert self.confirm(site, token).status_code == 200  # still unspent

    def test_a_failed_send_is_said_out_loud(self) -> None:
        site, email = Site(), address()
        legacy(email)
        self.sign_in(site, email)
        site.mail.fail = True
        assert self.ask(site).json() == {"sent": False}

    def test_private_features_close_to_it_once_verification_is_required(self) -> None:
        site, email = Site(require_verified_email=True), address()
        legacy(email)
        self.sign_in(site, email)
        refused = site.api.get("/api/v1/shortlists")
        assert refused.status_code == 403
        assert refused.json()["error"]["code"] == "auth_email_unverified"
        # The account itself stays usable: seen, verified, or deleted.
        assert site.api.get("/api/v1/auth/me").status_code == 200
        self.ask(site)
        self.confirm(site, site.token())
        assert site.api.get("/api/v1/shortlists").status_code == 200

    def test_deleting_an_account_removes_links_for_its_address(self) -> None:
        site, email = Site(), address()
        site.start(email)
        pending = site.token()
        legacy(email)
        self.sign_in(site, email)
        gone = site.api.request("DELETE", "/api/v1/auth/me", json={"password": PASSWORD})
        assert gone.status_code == 204
        assert site.state(pending) == "invalid"
