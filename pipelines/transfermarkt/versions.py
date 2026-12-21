"""Published versions of the tables: one active, several kept, all identifiable.

    <store>/versions/<id>/   the files of one version, and its version.json
    <store>/history.jsonl    every publish and rollback, in order

A version is written once and never changed. The active one is the last in the
history, and `mismatch` says when the files on disk are not it - for example
after the frozen download was extracted over them.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

TABLES = (
    "players",
    "clubs",
    "competitions",
    "player_valuations",
    "transfers",
    "transfer_ledger",
    "position_ledger",
)
FILES = (*(f"{name}.csv.gz" for name in TABLES), "as_of.json")
MANIFEST_COPY = "manifest.backup"  # not *.manifest.json, which .gitignore lets through
#: Kept besides the active one and the original: the last publications, and the
#: newest of each recent month.
KEEP_LAST, KEEP_MONTHS = 8, 12


#: A version says where it was made, and storage never moves it across.
ENVIRONMENTS = ("pilot", "production")


def environment(env: dict[str, str] | None = None) -> str:
    env = dict(os.environ) if env is None else env
    value = env.get("TRANSFERMARKT_ENVIRONMENT") or "pilot"
    if value not in ENVIRONMENTS:
        raise SystemExit("TRANSFERMARKT_ENVIRONMENT must be pilot or production")
    return value


def digest(tables: Path) -> dict[str, str]:
    return {
        name: hashlib.sha256((tables / name).read_bytes()).hexdigest()
        for name in FILES
        if (tables / name).exists()
    }


def history(store: Path) -> list[dict]:
    log = store / "history.jsonl"
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return [json.loads(line) for line in lines]


def active(store: Path) -> str | None:
    events = history(store)
    return events[-1]["version"] if events else None


def info(store: Path, version: str) -> dict:
    return json.loads((store / "versions" / version / "version.json").read_text(encoding="utf-8"))


def available(store: Path) -> list[dict]:
    """Versions that can still be restored, oldest first."""
    folder = store / "versions"
    found = [info(store, p.name) for p in folder.glob("*") if (p / "version.json").exists()]
    return sorted(found, key=lambda v: v["published_at"])


def mismatch(store: Path, tables: Path) -> str | None:
    version = active(store)
    if version is None or digest(tables) == info(store, version)["files"]:
        return None
    return f"the tables on disk are not the active version {version}"


def _event(store: Path, event: str, version: str, previous: str | None) -> None:
    entry = {
        "at": datetime.now(UTC).isoformat(),
        "event": event,
        "version": version,
        "previous": previous,
    }
    with (store / "history.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _snapshot(store: Path, version: str, files_from: Path, manifest: dict, **details) -> None:
    """Complete or absent: a half written version must never look like one."""
    target = store / "versions" / version
    staged = target.with_name(version + ".tmp")
    shutil.rmtree(staged, ignore_errors=True)
    staged.mkdir(parents=True)
    for name in FILES:
        if (files_from / name).exists():
            shutil.copyfile(files_from / name, staged / name)
    (staged / MANIFEST_COPY).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    record = {
        "environment": environment(),
        "manifest_sha256": hashlib.sha256((staged / MANIFEST_COPY).read_bytes()).hexdigest(),
        "id": version,
        "published_at": datetime.now(UTC).isoformat(),
        "files": digest(staged),
        **details,
    }
    (staged / "version.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    os.replace(staged, target)


def _replace(source: Path, target: Path) -> None:
    temporary = target.with_name(target.name + ".tmp")
    shutil.copyfile(source, temporary)
    os.replace(temporary, target)


def _activate(store: Path, version: str, tables: Path, manifest: Path) -> None:
    folder = store / "versions" / version
    for name in FILES:
        if (folder / name).exists():
            _replace(folder / name, tables / name)
        else:
            (tables / name).unlink(missing_ok=True)
    _replace(folder / MANIFEST_COPY, manifest)
    if digest(tables) != info(store, version)["files"]:
        raise OSError(f"version {version} was not restored intact")


def publish(
    store: Path, version: str, release: Path, tables: Path, manifest: Path, provenance: dict
) -> None:
    if (store / "versions" / version).exists():
        raise SystemExit(f"version {version} is already published")
    current = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    parent = active(store)
    if parent is None or mismatch(store, tables):
        # What is on disk is not a stored version yet: keep it before touching it.
        parent = f"original-{datetime.now(UTC):%Y%m%dT%H%M%S}"
        _snapshot(store, parent, tables, current, parent=None, source=current)
        _event(store, "baseline", parent, None)
    as_of = provenance.get("as_of", "")
    updated = {**current, "retrieved_at": as_of, "release": version}
    _snapshot(store, version, release, updated, parent=parent, source=provenance, as_of=as_of)
    try:
        _activate(store, version, tables, manifest)
    except BaseException:
        # Half a release must never stay in place.
        _activate(store, parent, tables, manifest)
        shutil.rmtree(store / "versions" / version)
        raise
    _event(store, "publish", version, parent)


def rollback(store: Path, tables: Path, manifest: Path, to: str | None = None) -> str:
    """Restore any retained version; by default the parent of the active one."""
    current = active(store)
    if current is None:
        raise SystemExit("nothing has been published")
    target = to or info(store, current).get("parent")
    if not target or not (store / "versions" / target / "version.json").exists():
        kept = ", ".join(v["id"] for v in available(store))
        raise SystemExit(f"no such version to go back to: {target}; retained: {kept}")
    restore(store, target, tables, manifest, "rollback")
    return target


def restore(store: Path, version: str, tables: Path, manifest: Path, event: str) -> None:
    """Put one stored version in place, and say so in the history if that is news."""
    current = active(store)
    _activate(store, version, tables, manifest)
    if version != current or event == "rollback":
        _event(store, event, version, current)


def retained(
    items: list[dict], current: str | None, keep_last: int = KEEP_LAST, months: int = KEEP_MONTHS
) -> set[str | None]:
    """Which of `items` (oldest first) the retention policy keeps."""
    keep: set[str | None] = {current}
    keep.update(v["id"] for v in items if v["id"].startswith("original-"))
    keep.update(v["id"] for v in items[-keep_last:])
    by_month = {v["published_at"][:7]: v["id"] for v in items}  # the newest wins
    keep.update(by_month[month] for month in sorted(by_month)[-months:])
    return keep


def prune(store: Path, keep_last: int = KEEP_LAST, months: int = KEEP_MONTHS) -> list[str]:
    """Delete the files of versions past the retention policy. History stays."""
    versions = available(store)
    keep = retained(versions, active(store), keep_last, months)
    removed = [v["id"] for v in versions if v["id"] not in keep]
    for version in removed:
        shutil.rmtree(store / "versions" / version)
    return removed
