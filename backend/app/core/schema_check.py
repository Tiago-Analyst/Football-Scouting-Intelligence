"""Refuse to deploy code whose migrations the database has not got.

Run as the Render pre-deploy command (`python -m app.core.schema_check`). A
non-zero exit cancels the deploy and the previous version keeps serving, which
is the property the 10 November outage showed was needed.

It checks; it does not migrate. The web service connects as `fri_app`, which
cannot perform DDL by design, so `alembic upgrade head` from here fails on the
first real migration ("must be owner of table ..."), as it did on 9 December.
Migrations are applied by the owner before the deploy; see
`docs/deployment.md`, "Who runs a migration".
"""

from __future__ import annotations

import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.database import get_schema_revision

_BACKEND = Path(__file__).resolve().parents[2]


def judge(current: str | None, head: str, known: set[str]) -> tuple[bool, str]:
    """Whether a database at `current` can serve code whose newest migration is `head`."""
    if current == head:
        return True, f"schema is current ({head})"
    if current is not None and current not in known:
        # A newer database under older code: a rollback. Migrations are
        # additive, so the older code still works against it.
        return True, f"database is at {current}, newer than this code ({head}); allowing a rollback"
    seen = current or "none (or the database could not be read)"
    return False, (
        f"database is at {seen} but this code needs {head}. Apply the migration as the "
        "database owner first (docs/deployment.md, 'Who runs a migration'), then deploy "
        "again. The previous version keeps serving."
    )


def main() -> int:
    config = Config(str(_BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(_BACKEND / "alembic"))
    script = ScriptDirectory.from_config(config)
    head = str(script.get_current_head())
    ok, message = judge(get_schema_revision(), head, {r.revision for r in script.walk_revisions()})
    print(message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
