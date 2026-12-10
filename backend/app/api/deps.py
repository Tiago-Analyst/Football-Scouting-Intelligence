"""Shared FastAPI dependencies.

Endpoints receive their configuration through `SettingsDep` rather than calling
`get_settings()` directly, so tests can substitute configuration through
`app.dependency_overrides` without patching module internals.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.services.email_service import EmailService, build_email_service

SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[Session, Depends(get_db)]


def get_email_service(settings: SettingsDep) -> EmailService | None:
    """None when no email can be sent. Tests replace this with a fake provider."""
    return build_email_service(settings)


EmailDep = Annotated[EmailService | None, Depends(get_email_service)]
