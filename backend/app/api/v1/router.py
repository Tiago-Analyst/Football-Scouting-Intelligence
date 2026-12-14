"""API route aggregation."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import require_frontend
from app.api.v1 import (
    account_email,
    auth,
    health,
    internal,
    players,
    quality,
    recruitment,
    reference,
    shortlists,
)

api_router = APIRouter()
#: Routes that serve provider-derived data. Shortlists need a session instead.
_data = [Depends(require_frontend)]
api_router.include_router(health.router)
api_router.include_router(internal.router)
api_router.include_router(auth.router)
api_router.include_router(account_email.router)
api_router.include_router(reference.router, dependencies=_data)
api_router.include_router(quality.router, dependencies=_data)
api_router.include_router(players.router, dependencies=_data)
api_router.include_router(recruitment.router, dependencies=_data)
api_router.include_router(shortlists.router)
