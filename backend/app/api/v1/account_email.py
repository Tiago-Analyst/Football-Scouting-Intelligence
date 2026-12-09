"""Registration, verification and recovery: whatever rests on reading an address.

REGISTRATION IS TWO STEPS, EMAIL FIRST

1. `/register/start` takes an address and nothing else, and emails a link.
2. `/register/complete` takes that link's token and the password.

No account exists, and no password is chosen, until somebody has shown they read
mail there. That is what stops account pre-hijacking: there is nothing to plant
under another person's address and wait for them to confirm.

THE ANSWER DOES NOT DEPEND ON THE ACCOUNT

`/register/start` says the same thing, with the same status, whether or not the
address has an account. Finding out and sending happen after the response, so
timing does not tell either; the difference reaches only the inbox.

ACCOUNTS OLDER THAN THIS

Their address was never proven. Proving it needs both the password (a signed-in
session) and the mailbox: neither alone is enough, so whoever merely holds the
address cannot take over what is saved in the account.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import EmailDep, SessionDep, SettingsDep
from app.api.v1.auth import (
    CurrentUser,
    UserOut,
    _refused,
    _trusted_caller_key,
    cleared_session_response,
    set_session_cookie,
    to_user,
)
from app.core.config import Settings
from app.core.database import get_engine
from app.core.errors import AuthFailureError
from app.core.logging import get_logger
from app.models.accounts import UserAccount
from app.services.auth_service import (
    MAX_PASSWORD_LENGTH,
    EmailAlreadyRegistered,
    InvalidEmail,
    WeakPassword,
    claim_email_send,
    create_session,
    register_user,
    set_new_password,
    validate_email,
    validate_password,
)
from app.services.email_service import EmailService
from app.services.email_templates import Locale
from app.services.token_service import (
    Purpose,
    TokenRefused,
    TokenState,
    consume_token,
    inspect_token,
    issue_token,
)

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class RegistrationStatus(BaseModel):
    open: bool


class RegisterStartRequest(BaseModel):
    email: str = Field(max_length=320)
    locale: Locale = "en"


class RegisterCompleteRequest(BaseModel):
    token: str = Field(max_length=200)
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    display_name: str | None = Field(default=None, max_length=120)


class TokenRequest(BaseModel):
    token: str = Field(max_length=200)


class TokenStatus(BaseModel):
    state: TokenState


class VerifyRequest(BaseModel):
    locale: Locale = "en"


class VerifySent(BaseModel):
    sent: bool


class ForgotPasswordRequest(BaseModel):
    email: str = Field(max_length=320)
    locale: Locale = "en"


class ResetPasswordRequest(BaseModel):
    token: str = Field(max_length=200)
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    locale: Locale = "en"


def _closed() -> AuthFailureError:
    return AuthFailureError(
        "Registration is closed.",
        code="auth_registration_closed",
        status_code=status.HTTP_403_FORBIDDEN,
    )


def _email_unavailable() -> AuthFailureError:
    return AuthFailureError(
        "Email is not available right now.",
        code="auth_email_unavailable",
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


def _link_refused(refused: TokenRefused) -> AuthFailureError:
    return AuthFailureError(
        "This link cannot be used.",
        code=refused.code,
        status_code=status.HTTP_400_BAD_REQUEST,
    )


def _claim_send(db: Session, email: str, caller_key: str | None) -> None:
    retry_after = claim_email_send(db, email, caller_key)
    db.commit()  # releases the lock, and keeps the count
    if retry_after:
        log.warning("email_request_throttled", retry_after=retry_after)
        raise AuthFailureError(
            "Too many emails requested. Try again later.",
            code="auth_too_many_emails",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            details={"retry_after": retry_after},
            headers={"Retry-After": str(retry_after)},
        )


def require_public_caller(http_request: Request, settings: Settings) -> str | None:
    """Who is asking for an email. In production it must come via the frontend.

    This API is reachable directly, and without the visitor's address the
    per-visitor limit would count nobody.
    """
    caller_key = _trusted_caller_key(http_request, settings)
    if caller_key is None and settings.is_production:
        raise AuthFailureError(
            "Use the website for this.",
            code="auth_untrusted_caller",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return caller_key


def _send_registration(email: str, locale: Locale, ttl: int, mail: EmailService) -> None:
    """After the response. Its own session: the request's is closed by now."""
    with Session(get_engine()) as db:
        if db.scalar(select(UserAccount.user_id).where(UserAccount.email == email)):
            mail.send_already_registered_email(
                email, locale, f"already/{datetime.now(UTC).timestamp()}"
            )
            return
        token, token_id = issue_token(db, purpose=Purpose.REGISTER, email=email, ttl_seconds=ttl)
        # Committed before sending, so the link works the moment it arrives.
        db.commit()
    mail.send_registration_email(email, locale, token, f"register/{token_id}")


@router.get("/registration", response_model=RegistrationStatus)
def registration_status(settings: SettingsDep) -> RegistrationStatus:
    """Whether the form should be offered. The refusals below are the control."""
    return RegistrationStatus(open=settings.registration_available)


@router.post("/register/start", status_code=status.HTTP_202_ACCEPTED)
def register_start(
    request: RegisterStartRequest,
    http_request: Request,
    background: BackgroundTasks,
    db: SessionDep,
    settings: SettingsDep,
    mail: EmailDep,
) -> Response:
    """Email a link to finish creating an account."""
    if not settings.registration_available or mail is None:
        raise _closed()
    caller_key = require_public_caller(http_request, settings)
    try:
        email = validate_email(request.email)
    except InvalidEmail as exc:
        raise _refused(exc, 422) from exc
    _claim_send(db, email, caller_key)
    background.add_task(
        _send_registration, email, request.locale, settings.email_verification_token_ttl, mail
    )
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post("/register/check", response_model=TokenStatus)
def register_check(request: TokenRequest, db: SessionDep) -> TokenStatus:
    """What the link would do. Spends nothing."""
    return TokenStatus(state=inspect_token(db, request.token, Purpose.REGISTER))


@router.post("/register/complete", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register_complete(
    request: RegisterCompleteRequest,
    response: Response,
    db: SessionDep,
    settings: SettingsDep,
) -> UserOut:
    """Create the account the emailed link is for, and sign in."""
    if not settings.registration_open:
        raise _closed()
    try:
        # Before the token is spent: a short password must not cost the link.
        validate_password(request.password)
        record = consume_token(db, request.token, Purpose.REGISTER)
        user = register_user(
            db,
            email=record.email,
            password=request.password,
            display_name=request.display_name,
        )
    except WeakPassword as exc:
        raise _refused(exc, 422) from exc
    except TokenRefused as refused:
        raise _link_refused(refused) from refused
    except (EmailAlreadyRegistered, IntegrityError) as exc:
        # The account appeared some other way since the link was sent.
        db.rollback()
        raise _link_refused(TokenRefused(TokenState.USED)) from exc

    user.email_verified_at = datetime.now(UTC)
    issued = create_session(db, user)
    db.commit()
    set_session_cookie(response, issued.token, settings)
    return to_user(user)


@router.post("/verify-email/request", response_model=VerifySent)
def verify_email_request(
    request: VerifyRequest,
    http_request: Request,
    user: CurrentUser,
    db: SessionDep,
    settings: SettingsDep,
    mail: EmailDep,
) -> VerifySent:
    """Email the signed-in account a link proving it reads that address.

    Sent while the caller waits, and a failure is reported: they are already
    signed in to the account, so there is nothing here to give away.
    """
    if user.email_verified_at is not None:
        return VerifySent(sent=False)
    if mail is None:
        raise _email_unavailable()
    _claim_send(db, user.email, _trusted_caller_key(http_request, settings))
    token, token_id = issue_token(
        db,
        purpose=Purpose.VERIFY_EMAIL,
        email=user.email,
        user_id=user.user_id,
        ttl_seconds=settings.email_verification_token_ttl,
    )
    db.commit()
    sent = mail.send_verification_email(user.email, request.locale, token, f"verify/{token_id}")
    return VerifySent(sent=sent)


@router.post("/verify-email/confirm", response_model=UserOut)
def verify_email_confirm(request: TokenRequest, user: CurrentUser, db: SessionDep) -> UserOut:
    """Spend the link, for the account it was sent for and no other."""
    try:
        record = consume_token(db, request.token, Purpose.VERIFY_EMAIL)
        if record.user_id != user.user_id:
            db.rollback()  # leave it unspent for its owner
            raise TokenRefused(TokenState.INVALID)
    except TokenRefused as refused:
        raise _link_refused(refused) from refused
    user.email_verified_at = datetime.now(UTC)
    db.commit()
    return to_user(user)


# ---------------------------------------------------------------------------
# Password recovery
#
# Only an account whose address was proven can be reset by mail. For an older,
# unproven one, holding the address is not evidence of owning what is saved in
# it, so nothing is sent; its owner proves the address while signed in.
# ---------------------------------------------------------------------------


def _send_reset(email: str, locale: Locale, ttl: int, mail: EmailService) -> None:
    """After the response, so neither it nor its timing says who has an account."""
    with Session(get_engine()) as db:
        user = db.scalar(select(UserAccount).where(UserAccount.email == email))
        if user is None or not user.is_active or user.email_verified_at is None:
            return
        token, token_id = issue_token(
            db,
            purpose=Purpose.PASSWORD_RESET,
            email=email,
            user_id=user.user_id,
            ttl_seconds=ttl,
        )
        db.commit()
    mail.send_password_reset_email(email, locale, token, f"reset/{token_id}")


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
def password_forgot(
    request: ForgotPasswordRequest,
    http_request: Request,
    background: BackgroundTasks,
    db: SessionDep,
    settings: SettingsDep,
    mail: EmailDep,
) -> Response:
    """Email a reset link, if there is an account this may be done for."""
    if mail is None:
        raise _email_unavailable()
    caller_key = require_public_caller(http_request, settings)
    try:
        email = validate_email(request.email)
    except InvalidEmail as exc:
        raise _refused(exc, 422) from exc
    _claim_send(db, email, caller_key)
    background.add_task(_send_reset, email, request.locale, settings.password_reset_token_ttl, mail)
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post("/password/check", response_model=TokenStatus)
def password_check(request: TokenRequest, db: SessionDep) -> TokenStatus:
    """What the link would do. Spends nothing."""
    return TokenStatus(state=inspect_token(db, request.token, Purpose.PASSWORD_RESET))


@router.post("/password/reset", status_code=status.HTTP_204_NO_CONTENT)
def password_reset(
    request: ResetPasswordRequest,
    background: BackgroundTasks,
    db: SessionDep,
    settings: SettingsDep,
    mail: EmailDep,
) -> Response:
    """Set a new password. Every session ends and nobody is signed in by it."""
    try:
        # Before the token is spent: a short password must not cost the link.
        validate_password(request.password)
        record = consume_token(db, request.token, Purpose.PASSWORD_RESET)
        user = db.get(UserAccount, record.user_id)
        if user is None or not user.is_active:
            raise TokenRefused(TokenState.INVALID)
    except WeakPassword as exc:
        raise _refused(exc, 422) from exc
    except TokenRefused as refused:
        raise _link_refused(refused) from refused

    set_new_password(db, user, request.password)
    db.commit()
    if mail is not None:
        background.add_task(
            mail.send_password_changed_email,
            user.email,
            request.locale,
            f"changed/{record.token_id}",
        )
    return cleared_session_response(settings)
