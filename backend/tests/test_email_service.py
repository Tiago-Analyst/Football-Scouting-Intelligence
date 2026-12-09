"""Sending mail, without ever sending any."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import resend

from app.services import email_service
from app.services.email_service import (
    SEND_TIMEOUT_SECONDS,
    EmailDeliveryError,
    EmailMessage,
    EmailService,
    OutboxEmailProvider,
    ResendEmailProvider,
    TestEmailProvider,
    build_email_service,
)
from app.services.email_templates import render
from tests.conftest import build_settings

KINDS = ("register", "already_registered", "verify_email", "password_reset", "password_changed")
LINK = "https://site.example/en/reset-password#token=abc123"
URL = "https://site.example"
MESSAGE = EmailMessage("a@example.test", "s", "<p>h</p>", "t", "key/1")


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(email_service, "RETRY_AFTER_SECONDS", 0)


@pytest.mark.parametrize("locale", ["en", "pt"])
@pytest.mark.parametrize("kind", KINDS)
def test_every_message_has_html_and_text_with_the_link(kind: str, locale: str) -> None:
    out = render(kind, locale, link=LINK, product="Product", ttl_seconds=3_600)  # type: ignore[arg-type]
    assert out.subject
    for body in (out.html, out.text):
        assert LINK in body
        assert "Product" in body
        assert "{" not in body.split("<body")[-1]  # no unfilled placeholder
    # Nothing is fetched when the message is opened.
    assert "<img" not in out.html and "<script" not in out.html and "url(" not in out.html


def test_the_expiry_is_stated_in_the_readers_language() -> None:
    day = render("register", "pt", link=LINK, product="P", ttl_seconds=86_400)
    hour = render("password_reset", "en", link=LINK, product="P", ttl_seconds=3_600)
    assert "24 horas" in day.text and 'lang="pt-PT"' in day.html
    assert "60 minutes" in hour.text


def test_a_link_cannot_break_out_of_its_attribute() -> None:
    out = render("register", "en", link='https://x.example/"><script>', product="P")
    assert "<script>" not in out.html


def test_the_token_travels_in_the_fragment_and_follows_the_locale() -> None:
    provider = TestEmailProvider()
    service = EmailService(provider, build_settings(app_public_url=URL))
    assert service.send_password_reset_email("a@example.test", "pt", "TOKEN", "k")
    assert f"{URL}/pt/reset-password#token=TOKEN" in provider.sent[0].text
    assert "?token=" not in provider.sent[0].html


def test_a_failure_is_retried_once_and_an_outage_is_reported_not_raised() -> None:
    class Flaky(TestEmailProvider):
        calls = 0

        def send(self, message: EmailMessage) -> None:
            self.calls += 1
            if self.calls == 1:
                raise EmailDeliveryError("Timeout")
            super().send(message)

    flaky = Flaky()
    service = EmailService(flaky, build_settings(app_public_url=URL))
    assert service.send_verification_email("a@example.test", "en", "T", "k") is True
    assert flaky.calls == 2 and len(flaky.sent) == 1

    down = TestEmailProvider()
    down.fail = True
    service = EmailService(down, build_settings(app_public_url=URL))
    assert service.send_verification_email("a@example.test", "en", "T", "k") is False


def test_resend_is_called_with_a_timeout_and_an_idempotency_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[object, object]] = []
    monkeypatch.setattr(resend.Emails, "send", lambda p, o=None: calls.append((p, o)))
    ResendEmailProvider("re_test", "FRI <no-reply@mail.example>", "help@mail.example").send(MESSAGE)

    params, options = calls[0]
    assert params == {
        "from": "FRI <no-reply@mail.example>",
        "to": ["a@example.test"],
        "subject": "s",
        "html": "<p>h</p>",
        "text": "t",
        "reply_to": "help@mail.example",
    }
    assert options == {"idempotency_key": "key/1"}
    assert resend.default_http_client._timeout == SEND_TIMEOUT_SECONDS  # type: ignore[union-attr]


def test_a_provider_error_never_carries_the_recipient(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object) -> None:
        raise RuntimeError("a@example.test is not allowed")

    monkeypatch.setattr(resend.Emails, "send", refuse)
    with pytest.raises(EmailDeliveryError) as failure:
        ResendEmailProvider("re_test", "x@mail.example").send(MESSAGE)
    assert "a@example.test" not in str(failure.value)


def test_the_outbox_writes_what_would_have_been_sent(tmp_path: Path) -> None:
    OutboxEmailProvider(tmp_path).send(MESSAGE)
    [written] = list(tmp_path.glob("*.json"))
    assert json.loads(written.read_text(encoding="utf-8"))["to"] == "a@example.test"


@pytest.mark.parametrize(
    "partial",
    [
        {},
        {"app_public_url": URL},
        {"app_public_url": URL, "resend_api_key": "re_x"},
        {"app_public_url": URL, "email_from": "a@b.example"},
        {"resend_api_key": "re_x", "email_from": "a@b.example"},
    ],
)
def test_nothing_is_built_without_a_full_configuration(partial: dict[str, str]) -> None:
    assert build_email_service(build_settings(**partial)) is None


def test_a_full_configuration_builds_a_service() -> None:
    full = build_settings(app_public_url=URL, resend_api_key="re_x", email_from="a@b.example")
    assert build_email_service(full) is not None


def test_production_refuses_the_outbox() -> None:
    settings = build_settings(app_env="production", email_provider="outbox", app_public_url=URL)
    assert settings.email_configured is False


@pytest.mark.parametrize(
    "url",
    [
        "http://site.example",
        "https://site.example/path",
        "https://site.example?x=1",
        "https://user@site.example",
        "ftp://site.example",
        "//site.example",
    ],
)
def test_the_public_url_must_be_a_plain_https_origin(url: str) -> None:
    with pytest.raises(ValueError):
        build_settings(app_public_url=url)


def test_the_api_key_does_not_appear_when_settings_are_printed() -> None:
    settings = build_settings(resend_api_key="re_secret_value")
    assert "re_secret_value" not in repr(settings)
    assert "re_secret_value" not in str(settings.safe_summary())
