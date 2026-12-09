"""Sending mail. The only module that knows which provider does it.

Authentication code calls `EmailService`; swapping Resend for anything else
means writing another `send`.

Delivery failing is an ordinary event, not an error in the request that caused
it. Nothing here raises into a sign-in, and nothing is left half-made: a link
that never arrived is replaced by asking again.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol
from uuid import uuid4

import resend

from app.core.config import REPO_ROOT, Settings
from app.core.logging import get_logger
from app.services.email_templates import Kind, Locale, render

log = get_logger(__name__)

#: Seconds for one call to the provider.
SEND_TIMEOUT_SECONDS = 10
RETRY_AFTER_SECONDS = 1


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    html: str
    text: str
    #: Makes a retry of one message harmless at the provider.
    idempotency_key: str


class EmailDeliveryError(Exception):
    """The provider did not accept the message."""


class EmailProvider(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class ResendEmailProvider:
    def __init__(self, api_key: str, sender: str, reply_to: str = "") -> None:
        # The SDK is configured through module globals.
        resend.api_key = api_key
        resend.default_http_client = resend.RequestsClient(timeout=SEND_TIMEOUT_SECONDS)
        self._sender = sender
        self._reply_to = reply_to

    def send(self, message: EmailMessage) -> None:
        params: resend.Emails.SendParams = {
            "from": self._sender,
            "to": [message.to],
            "subject": message.subject,
            "html": message.html,
            "text": message.text,
        }
        if self._reply_to:
            params["reply_to"] = self._reply_to
        try:
            resend.Emails.send(params, {"idempotency_key": message.idempotency_key})
        except Exception as error:
            # The type only. The provider's message can quote the recipient.
            raise EmailDeliveryError(type(error).__name__) from None


class OutboxEmailProvider:
    """Writes each message to a folder. For development, never production."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def send(self, message: EmailMessage) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        name = f"{time.time_ns()}-{uuid4().hex[:6]}.json"
        (self._directory / name).write_text(
            json.dumps(asdict(message), ensure_ascii=False, indent=2), encoding="utf-8"
        )


class TestEmailProvider:
    """Keeps messages in memory. Set `fail` to behave like an outage."""

    __test__ = False  # not a pytest class, despite the name

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []
        self.fail = False

    def send(self, message: EmailMessage) -> None:
        if self.fail:
            raise EmailDeliveryError("TestOutage")
        self.sent.append(message)


class EmailService:
    def __init__(self, provider: EmailProvider, settings: Settings) -> None:
        self.provider = provider
        self._product = settings.app_name
        self._base = settings.app_public_url
        self._verification_ttl = settings.email_verification_token_ttl
        self._reset_ttl = settings.password_reset_token_ttl

    def _link(self, locale: Locale, path: str, token: str | None = None) -> str:
        # The token goes in the fragment: a browser never sends that part to a
        # server, so it reaches no access log and no Referer header.
        link = f"{self._base}/{locale}{path}"
        return f"{link}#token={token}" if token else link

    def _send(
        self,
        kind: Kind,
        to: str,
        locale: Locale,
        link: str,
        key: str,
        ttl: int | None = None,
    ) -> bool:
        """Send, retrying once. Returns whether the provider accepted it."""
        rendered = render(kind, locale, link=link, product=self._product, ttl_seconds=ttl)
        message = EmailMessage(
            to=to,
            subject=rendered.subject,
            html=rendered.html,
            text=rendered.text,
            idempotency_key=key,
        )
        for attempt in (1, 2):
            try:
                self.provider.send(message)
            except EmailDeliveryError as error:
                # Neither address nor link: both are what a log must not hold.
                log.warning("email_send_failed", kind=kind, attempt=attempt, error=str(error))
                if attempt == 1:
                    time.sleep(RETRY_AFTER_SECONDS)
            else:
                log.info("email_sent", kind=kind)
                return True
        return False

    def send_registration_email(self, to: str, locale: Locale, token: str, key: str) -> bool:
        link = self._link(locale, "/register/complete", token)
        return self._send("register", to, locale, link, key, self._verification_ttl)

    def send_already_registered_email(self, to: str, locale: Locale, key: str) -> bool:
        link = self._link(locale, "/sign-in")
        return self._send("already_registered", to, locale, link, key)

    def send_verification_email(self, to: str, locale: Locale, token: str, key: str) -> bool:
        link = self._link(locale, "/verify-email", token)
        return self._send("verify_email", to, locale, link, key, self._verification_ttl)

    def send_password_reset_email(self, to: str, locale: Locale, token: str, key: str) -> bool:
        link = self._link(locale, "/reset-password", token)
        return self._send("password_reset", to, locale, link, key, self._reset_ttl)

    def send_password_changed_email(self, to: str, locale: Locale, key: str) -> bool:
        link = self._link(locale, "/forgot-password")
        return self._send("password_changed", to, locale, link, key)


def build_email_service(settings: Settings) -> EmailService | None:
    """The configured service, or None when no email can be sent."""
    if not settings.email_configured:
        return None
    provider: EmailProvider
    if settings.email_provider == "outbox":
        provider = OutboxEmailProvider(REPO_ROOT / settings.email_outbox_dir)
    else:
        provider = ResendEmailProvider(
            settings.resend_api_key.get_secret_value(),
            settings.email_from,
            settings.email_reply_to,
        )
    return EmailService(provider, settings)
