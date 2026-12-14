"""Application settings.

Configuration is read from the environment, falling back to the repository-root
`.env` file during local development. Nothing here has a production-safe
default that could silently leak: secrets default to empty and are validated at
the point of use, not guessed.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core import paths

# backend/app/core/config.py -> backend/app/core -> backend/app -> backend -> repo root
REPO_ROOT = paths.REPO_ROOT


class AppMode(StrEnum):
    """Where the application reads its football data from."""

    DEMO = "demo"
    PRODUCTION = "production"


def is_pooled(url: str) -> bool:
    """Whether this connection string points at a connection pooler.

    Neon names its pooled endpoint `<project>-pooler.<region>.neon.tech`, and
    the convention is shared: Supabase uses `pooler.supabase.com`, and
    PgBouncer deployments commonly carry `pgbouncer` in the host. Matching the
    host is a heuristic, and it is the right kind: a false positive costs a
    search path that has to be set on the role instead, while a false negative
    costs every connection.
    """
    host = url.split("@")[-1].split("/")[0].lower()
    return "-pooler." in host or "pooler." in host or "pgbouncer" in host


def with_psycopg_driver(url: str) -> str:
    """A provider's connection URL, on the driver this project depends on.

    Managed providers hand out `postgresql://` or `postgres://`, and neither
    names a driver. SQLAlchemy's default for them is psycopg2, which is not
    installed here, so such a URL fails before it reaches the network:

        ModuleNotFoundError: No module named 'psycopg2'

    A function rather than a line inside `sqlalchemy_url`, because that is
    where it used to live and `MIGRATION_DATABASE_URL` therefore skipped it.
    Someone following the deployment runbook pasted Neon's own string into
    that variable, as the runbook says to, and met the error above while
    production waited on the migration. Anything that accepts a URL from
    outside this process passes it through here.

    A URL that already names a driver is returned untouched, psycopg2 included:
    if someone has deliberately asked for it, that is their business, and this
    is not the place to overrule it.
    """
    for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://"):
        if url.startswith(prefix):
            return url
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


class AppEnv(StrEnum):
    """Deployment environment. Governs how much detail errors may expose."""

    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # -- Application ----------------------------------------------------------
    app_name: str = "CRIVO"
    app_mode: AppMode = AppMode.DEMO
    app_env: AppEnv = AppEnv.DEVELOPMENT
    debug: bool = False

    # -- Database -------------------------------------------------------------
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "fri"
    postgres_user: str = "fri_app"
    postgres_password: SecretStr = SecretStr("")
    database_url: str | None = None
    #: An unpooled connection string, used only by Alembic.
    #:
    #: Migrations have to pin `search_path=public`, and a startup parameter is
    #: the only way to do that which Alembic's transaction handling tolerates -
    #: but a pooler refuses startup parameters. For Neon the direct host is
    #: derivable from the pooled one; for anything else it is not, and this is
    #: where to say it.
    migration_database_url: str | None = None

    # -- API ------------------------------------------------------------------
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_v1_prefix: str = "/api/v1"
    # NoDecode stops pydantic-settings JSON-decoding the raw env value, so the
    # `_split_origins` validator below receives the plain comma-separated string.
    cors_allow_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )
    rate_limit_per_minute: int = 120

    #: A shared secret that lifts the rate limit for the deploy that renders
    #: the site.
    #:
    #: The limit exists to stop anyone drawing the database out through the
    #: public API, and it should stay where it is for every public caller. The
    #: build is not one: it is our own infrastructure, it runs once per deploy,
    #: and rendering every profile ahead of time is precisely how readers stop
    #: waiting for this service to wake up.
    #:
    #: Unset means no caller can claim the exemption, which is the right
    #: default for any deployment that does not prerender.
    build_token: str | None = None

    #: A shared secret for the endpoints that change this service's state.
    #:
    #: Deliberately not `build_token`. That one only lifts a rate limit, grants
    #: no access a public caller lacks, and is handed to a build running on
    #: someone else's infrastructure. This one makes the API rebuild its
    #: analytical view, and the two should not be able to stand in for each
    #: other - a secret that leaks from a build log must not also be able to
    #: drive the service.
    #:
    #: Unset means the endpoints refuse everybody, including a caller offering
    #: an empty token, which is the right default anywhere nothing is meant to
    #: reach in.
    internal_token: str | None = None

    #: A shared secret that lets the frontend say WHO is signing in.
    #:
    #: The address this service sees is Vercel's, so one password tried against
    #: many accounts - each address keeping its own count - never meets any
    #: limit. The frontend does see the visitor's address, and passes it on with
    #: this secret; only then is it believed, because anyone can send a header.
    #: Its own secret, not `build_token` (which only lifts a limit) and not
    #: `internal_token` (which drives the service), so none can stand in for
    #: another.
    #:
    #: Unset means the forwarded address is ignored and sign-in is limited per
    #: account only, as before.
    caller_token: str | None = None

    #: Whether the data routes answer only the frontend, proven by
    #: `caller_token`. Off by default so that deploying the code changes
    #: nothing: switch it on once `/api/v1/meta` reports `frontend_seen`.
    require_caller_token: bool = False

    #: Whether a stranger may create an account.
    #:
    #: Closed unless the environment says otherwise, so that a deployment that
    #: has not thought about it does not take sign-ups. Signing in to an account
    #: that already exists does not depend on this.
    registration_open: bool = False

    # -- Transactional email --------------------------------------------------
    #: `resend` sends for real. `outbox` writes each message to a local folder
    #: so the flows can be exercised without credentials; production refuses it.
    email_provider: Literal["resend", "outbox"] = "resend"
    resend_api_key: SecretStr = SecretStr("")
    #: The sender, e.g. `Football Recruitment Intelligence <no-reply@mail.example.com>`.
    email_from: str = ""
    email_reply_to: str = ""
    #: Where the links in an email point. Configuration, never a request header:
    #: a link built from `Host` is one an attacker can aim anywhere.
    app_public_url: str = ""
    #: Seconds. A day to confirm an address, an hour to reset a password.
    email_verification_token_ttl: int = Field(default=86_400, ge=300, le=604_800)
    password_reset_token_ttl: int = Field(default=3_600, ge=300, le=86_400)
    #: Where `outbox` writes. Git-ignored.
    email_outbox_dir: str = ".email-outbox"

    #: Whether an account whose address was never proven may use private
    #: features. Only accounts older than email verification can be in that
    #: state. Off until the owner has verified theirs.
    require_verified_email: bool = False

    # -- FootyStats -----------------------------------------------------------
    # A real key has been used and the mapping validated against real responses;
    # see docs/footystats_provider_status.md. Never logged, never serialised
    # into a response - SecretStr guards accidental printing.
    #: Which analytical schema this process reads and writes.
    #:
    #: `analytics` is the one being served. `analytics_staging` is the one a
    #: refresh loads into, and is promoted by swapping the two names in a
    #: single transaction - so a load, an identity resolution or a quality
    #: check that fails leaves the served schema untouched, because it was
    #: never the thing being written to.
    #:
    #: One lever, set per process, so every pipeline step targets the same
    #: place without each of them growing its own flag. See
    #: `docs/data_publication_lifecycle.md`.
    analytics_schema: str = "analytics"

    footystats_api_key: SecretStr = SecretStr("")
    footystats_base_url: str = "https://api.football-data-api.com"

    # -- Transfermarkt --------------------------------------------------------
    transfermarkt_dataset_ref: str = "dcaribou/transfermarkt-datasets"

    # -- Logging --------------------------------------------------------------
    log_level: str = "INFO"
    log_format: str = "console"

    @field_validator("app_public_url")
    @classmethod
    def _check_public_url(cls, value: str) -> str:
        """An origin and nothing else, over https unless it is this machine."""
        value = value.strip().rstrip("/")
        if not value:
            return value
        parts = urlsplit(value)
        local = parts.hostname in {"localhost", "127.0.0.1"}
        if parts.scheme != "https" and not (parts.scheme == "http" and local):
            raise ValueError("APP_PUBLIC_URL must be https (http only for localhost).")
        if not parts.hostname or parts.username or parts.path or parts.query or parts.fragment:
            raise ValueError("APP_PUBLIC_URL must be an origin, with no path or query.")
        return value

    @model_validator(mode="after")
    def _caller_token_before_requiring_it(self) -> Settings:
        """Refuse to start rather than refuse every reader."""
        if self.require_caller_token and not self.caller_token:
            raise ValueError("REQUIRE_CALLER_TOKEN needs CALLER_TOKEN to be set.")
        return self

    @field_validator("cors_allow_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        """Accept `a,b,c` from the environment as well as a real list."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("cors_allow_origins")
    @classmethod
    def _reject_wildcard(cls, value: list[str]) -> list[str]:
        """A wildcard origin is incompatible with credentialed requests and
        would expose the API to any site. Fail loudly rather than degrade."""
        if "*" in value:
            raise ValueError("CORS_ALLOW_ORIGINS must list exact origins; '*' is not permitted.")
        return value

    @property
    def sqlalchemy_url(self) -> str:
        """Connection URL for SQLAlchemy, preferring an explicit DATABASE_URL.

        Managed providers hand out `postgresql://` or `postgres://` URLs; both
        are normalised onto the psycopg (v3) driver we actually depend on.
        """
        if self.database_url:
            return with_psycopg_driver(self.database_url)

        password = self.postgres_password.get_secret_value()
        return (
            f"postgresql+psycopg://{self.postgres_user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def migration_sqlalchemy_url(self) -> str | None:
        """Where migrations connect, when told explicitly. `None` when not.

        `MIGRATION_DATABASE_URL` is pasted in by a person, from a provider's
        console, usually under some pressure - so it gets the same driver
        normalisation `DATABASE_URL` does. It used to get none, which made the
        documented procedure fail on a correctly copied string.
        """
        if not self.migration_database_url:
            return None
        return with_psycopg_driver(self.migration_database_url)

    @property
    def is_production(self) -> bool:
        return self.app_env is AppEnv.PRODUCTION

    @property
    def email_configured(self) -> bool:
        """Whether an email can actually be sent, with a link that works."""
        if not self.app_public_url:
            return False
        if self.email_provider == "outbox":
            return not self.is_production
        return bool(self.resend_api_key.get_secret_value().strip() and self.email_from.strip())

    @property
    def registration_available(self) -> bool:
        """Open, AND able to prove who owns an address without being bypassed.

        In production that also needs `CALLER_TOKEN`: without it nothing tells
        the frontend's requests from a script posting to this API directly.
        """
        if not (self.registration_open and self.email_configured):
            return False
        return bool(self.caller_token) or not self.is_production

    @property
    def footystats_configured(self) -> bool:
        """True only when a non-empty FootyStats key is present.

        Callers must consult this instead of reading the key directly, so that
        "no key" is an explicit, testable state rather than an empty string that
        silently produces failing HTTP calls.
        """
        return bool(self.footystats_api_key.get_secret_value().strip())

    @property
    def database_target(self) -> str:
        """Host and database actually connected to, with the credentials gone.

        Derived from the URL the engine is built from, not from the individual
        POSTGRES_* settings. Those are the second-place source: set
        DATABASE_URL, as every managed provider makes you, and they keep their
        defaults - so the startup log used to report `localhost:5432/fri` from
        a service connected to Neon. It is the first line anybody reads when
        asking which database a process is talking to, and it answered with
        somebody's laptop.

        Falls back to a placeholder rather than the raw URL: a string this
        cannot parse is exactly the one whose password might survive into a
        log.
        """
        try:
            parts = urlsplit(self.sqlalchemy_url)
            host = parts.hostname or "?"
            port = f":{parts.port}" if parts.port else ""
            name = parts.path.lstrip("/") or "?"
        except ValueError:
            return "unparseable"
        return f"{host}{port}/{name}"

    def safe_summary(self) -> dict[str, object]:
        """Non-sensitive settings, safe to log at startup.

        Deliberately not served to callers: a hostname is harmless in a log a
        reader already has access to, and gratuitous in a public response.
        """
        return {
            "app_name": self.app_name,
            "app_mode": self.app_mode.value,
            "app_env": self.app_env.value,
            "debug": self.debug,
            "database": self.database_target,
            # Which kind of endpoint, because it decides whether the search
            # path can be sent at connection time or has to be set on the
            # role - and getting that wrong has taken this service down.
            "pooled": is_pooled(self.sqlalchemy_url),
            "footystats_configured": self.footystats_configured,
            "email_configured": self.email_configured,
            "registration_available": self.registration_available,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings singleton. Tests clear the cache via `get_settings.cache_clear()`."""
    return Settings()
