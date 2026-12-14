"""The data routes, once closed, answer the frontend and nobody else."""

from __future__ import annotations

import re

import pytest
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app.api.v1 import players, quality, recruitment, reference
from tests.conftest import build_client, build_settings

TOKEN = "caller-secret-for-tests"
FRONTEND = {"X-Caller-Token": TOKEN}
DATA_ROUTES = [
    (method, re.sub(r"\{[^}]+\}", "1", route.path))
    for module in (reference, quality, players, recruitment)
    for route in module.router.routes
    if isinstance(route, APIRoute)
    for method in route.methods
]


def closed() -> dict[str, object]:
    return {"caller_token": TOKEN, "require_caller_token": True}


@pytest.mark.parametrize(("method", "path"), DATA_ROUTES)
def test_every_data_route_refuses_a_stranger(method: str, path: str) -> None:
    with build_client(build_settings(**closed())) as api:
        for headers in ({}, {"X-Caller-Token": "wrong"}):
            response = api.request(method, path, headers=headers)
            assert response.status_code == 403
            assert response.json()["error"]["code"] == "auth_untrusted_caller"


def test_the_frontend_is_answered() -> None:
    with build_client(build_settings(**closed())) as api:
        assert api.get("/api/v1/roles", headers=FRONTEND).status_code == 200


def test_off_by_default_and_reports_whether_the_frontend_has_the_secret() -> None:
    with build_client(build_settings(caller_token=TOKEN)) as api:
        assert api.get("/api/v1/roles").status_code == 200
        assert api.get("/api/v1/meta").json()["frontend_seen"] is False
        api.get("/api/v1/roles", headers=FRONTEND)
        assert api.get("/api/v1/meta").json()["frontend_seen"] is True


def test_requiring_a_secret_that_is_not_set_refuses_to_start() -> None:
    with pytest.raises(ValidationError):
        build_settings(require_caller_token=True)
