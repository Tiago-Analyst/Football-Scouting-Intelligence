"""A deploy must not serve code whose migrations the database has not got.

WHAT HAPPENED, TWICE

10 November 2026, 15:25 to 15:59 UTC: every sign-in in production answered
`503 database_unavailable`. The deploy had shipped code whose first act on
`/api/v1/auth/login` is to read `login_attempt`, and that table did not exist,
because nothing in a deploy checked the schema. The fix then was
`preDeployCommand: alembic upgrade head`.

9 December 2026: that command failed the first time a migration was actually
pending, with `must be owner of table user_account`. The web service connects
as `fri_app`, which cannot perform DDL by design, so it can never apply a
migration; the command had only ever worked as a no-op against a current
schema. The deploy was cancelled and the old version kept serving, which was
the safe outcome, but the message did not say what to do.

So the pre-deploy command now CHECKS the schema (`app.core.schema_check`)
instead of trying to change it. Migrations are applied by the owner first.

WHAT THIS CANNOT CHECK

That Render honours the key, or that the command succeeded on the last deploy.
Those are facts about the platform and about one deploy; this is a fact about
the configuration and about the decision function.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.schema_check import judge, main

RENDER_YAML = Path(__file__).resolve().parents[2] / "render.yaml"


def _config() -> Config:
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    return config


@pytest.fixture(scope="module")
def service() -> dict:
    parsed = yaml.safe_load(RENDER_YAML.read_text(encoding="utf-8"))
    services = parsed["services"]
    assert len(services) == 1, "this file assumes one service; teach it the others"
    return services[0]


class TestTheDeployChecksTheSchemaFirst:
    def test_a_pre_deploy_command_exists(self, service: dict) -> None:
        command = service.get("preDeployCommand")
        assert command, (
            "render.yaml declares no preDeployCommand, so a deploy carrying a "
            "migration could serve code against the old schema - which took "
            "sign-in down on 10 November"
        )

    def test_it_checks_the_schema_and_does_not_try_to_migrate(self, service: dict) -> None:
        command = service["preDeployCommand"]
        assert "app.core.schema_check" in command, command
        assert "alembic" not in command, (
            "the service role cannot perform DDL, so a pre-deploy `alembic upgrade` "
            f"fails on the first real migration: {command!r}"
        )

    def test_the_build_filter_still_covers_migrations(self, service: dict) -> None:
        """A migration must trigger a deploy at all.

        `buildFilter` stops a frontend commit restarting the API. A migration
        lives under `backend/`, so it is covered - but if that path were ever
        narrowed, a migration-only commit would deploy nothing and the
        pre-deploy command above would never run.
        """
        paths = service["buildFilter"]["paths"]
        assert any(p.startswith("backend/") for p in paths), (
            f"no backend path in buildFilter, so a migration may not deploy: {paths}"
        )

    def test_the_health_check_does_not_depend_on_the_schema(self, service: dict) -> None:
        """Why the outage was invisible to everything watching.

        `/health/live` performs no I/O, which is right for a restart decision -
        a database outage must not make Render kill a healthy process. The
        consequence, stated here because it cost thirty-four minutes: this
        probe answers 200 while sign-in is failing, and `/health` answered
        `ok` with `postgresql: ok` throughout, because neither exercises a
        query against the missing table.

        Nothing in this repository would have noticed. A check that asks
        `/api/v1/auth/login` for a 401 would.
        """
        assert service["healthCheckPath"] == "/health/live"


class TestTheDecision:
    def test_a_current_schema_passes(self) -> None:
        ok, _ = judge("0017", "0017", {"0016", "0017"})
        assert ok

    def test_a_schema_behind_the_code_fails_and_says_what_to_do(self) -> None:
        ok, message = judge("0016", "0017", {"0016", "0017"})
        assert not ok
        assert "0016" in message and "0017" in message and "owner" in message

    def test_an_unmigrated_or_unreadable_database_fails(self) -> None:
        ok, _ = judge(None, "0017", {"0016", "0017"})
        assert not ok

    def test_a_database_newer_than_the_code_passes_so_a_rollback_can_deploy(self) -> None:
        ok, _ = judge("0018_future", "0017", {"0016", "0017"})
        assert ok

    def test_the_command_exits_with_the_decision(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("app.core.schema_check.get_schema_revision", lambda: None)
        assert main() == 1
        head = ScriptDirectory.from_config(_config()).get_current_head()
        monkeypatch.setattr("app.core.schema_check.get_schema_revision", lambda: head)
        assert main() == 0
