"""Email ownership: a verified-at timestamp and single-use emailed tokens.

Revision ID: 0017_email_verification
Revises: 0016_login_attempt
Create Date: 2026-12-09

Additive only. Existing accounts keep their row, password, sessions and
shortlists, and get `email_verified_at` NULL: nobody has proven those
addresses, and saying otherwise here would be inventing the proof.

Downgrading drops the column and the table, losing only which addresses were
verified and any unused links. The previous release runs unchanged against the
upgraded schema, so rolling back the code does not require it.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0017_email_verification"
down_revision: str | None = "0016_login_attempt"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("user_account", sa.Column("email_verified_at", sa.DateTime(timezone=True)))
    op.create_table(
        "auth_token",
        sa.Column("token_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "purpose IN ('register', 'verify_email', 'password_reset')",
            name=op.f("ck_auth_token_purpose_known"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user_account.user_id"],
            name=op.f("fk_auth_token_user_id_user_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("token_id", name=op.f("pk_auth_token")),
        sa.UniqueConstraint("token_hash", name="uq_auth_token_hash"),
    )
    op.create_index("ix_auth_token_email_purpose", "auth_token", ["email", "purpose"])
    op.create_index("ix_auth_token_expiry", "auth_token", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_auth_token_expiry", table_name="auth_token")
    op.drop_index("ix_auth_token_email_purpose", table_name="auth_token")
    op.drop_table("auth_token")
    op.drop_column("user_account", "email_verified_at")
