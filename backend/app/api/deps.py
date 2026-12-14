"""Shared FastAPI dependencies.

Endpoints receive their configuration through `SettingsDep` rather than calling
`get_settings()` directly, so tests can substitute configuration through
`app.dependency_overrides` without patching module internals.
"""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Depends, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.errors import AuthFailureError
from app.services.email_service import EmailService, build_email_service

SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[Session, Depends(get_db)]


def require_frontend(request: Request, settings: SettingsDep) -> None:
    """Keep the data routes from being read in bulk by anyone who finds them.

    The data is licensed for showing on a site, not for handing on, and this
    API is reachable directly. Only the frontend's server holds the secret.
    """
    token = settings.caller_token
    offered = request.headers.get("x-caller-token", "")
    if token and hmac.compare_digest(offered.encode("utf-8"), token.encode("utf-8")):
        request.app.state.frontend_seen = True
    elif settings.require_caller_token:
        raise AuthFailureError(
            "Use the website for this.",
            code="auth_untrusted_caller",
            status_code=status.HTTP_403_FORBIDDEN,
        )


def get_email_service(settings: SettingsDep) -> EmailService | None:
    """None when no email can be sent. Tests replace this with a fake provider."""
    return build_email_service(settings)


EmailDep = Annotated[EmailService | None, Depends(get_email_service)]
