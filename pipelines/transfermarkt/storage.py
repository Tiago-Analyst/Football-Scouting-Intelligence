"""Keep the version store in private S3-compatible storage (Cloudflare R2).

    <prefix>versions/<id>/   the files of one version; version.json is written last
    <prefix>history.jsonl    every publish, rollback and restore
    <prefix>active.json      the version a pipeline must load
    <prefix>runs/<run>/      a collection waiting to be reviewed

Pilot and production use separate buckets and separate tokens. Each bucket is
marked with its environment on first use, and refuses the other one.

A version is never overwritten, and every byte is checked against the hashes in
its version.json on the way up and on the way down.

    python -m pipelines.transfermarkt.storage check      # synthetic data only
    python -m pipelines.transfermarkt.storage push
    python -m pipelines.transfermarkt.storage pull [--version <id>]
    python -m pipelines.transfermarkt.storage list
    python -m pipelines.transfermarkt.storage push-run --run <run>
    python -m pipelines.transfermarkt.storage pull-run --run <run>

Configuration comes from the environment (never from arguments):
TRANSFERMARKT_ENVIRONMENT (pilot or production), R2_ENDPOINT_URL, R2_BUCKET,
R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, and optionally R2_PREFIX.
`pull` and `list` work with a read-only token.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pipelines.transfermarkt import versions

#: Collections kept for review: the newest ones, and anything recent.
KEEP_RUNS, KEEP_RUN_DAYS = 8, 90
ENV = (
    "TRANSFERMARKT_ENVIRONMENT",
    "R2_ENDPOINT_URL",
    "R2_BUCKET",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
)
#: Ids and file names read from the bucket become local paths: nothing else passes.
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class Bucket:
    def __init__(self, client: Any, name: str, environment: str, prefix: str = "") -> None:
        self.client, self.name, self.prefix = client, name, prefix
        self.environment = environment

    def get(self, key: str) -> bytes | None:
        try:
            answer = self.client.get_object(Bucket=self.name, Key=self.prefix + key)
        except self.client.exceptions.NoSuchKey:
            return None
        return answer["Body"].read()

    def put(self, key: str, data: bytes, *, new: bool = False) -> None:
        extra = {"IfNoneMatch": "*"} if new else {}
        self.client.put_object(Bucket=self.name, Key=self.prefix + key, Body=data, **extra)

    def names(self, under: str = "") -> list[str]:
        pages = self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.name, Prefix=self.prefix + under
        )
        return [o["Key"][len(self.prefix) :] for page in pages for o in page.get("Contents", [])]

    def modified(self, under: str = "") -> dict[str, datetime]:
        pages = self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.name, Prefix=self.prefix + under
        )
        return {
            o["Key"][len(self.prefix) :]: o["LastModified"]
            for page in pages
            for o in page.get("Contents", [])
        }

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.name, Key=self.prefix + key)


def connect(env: dict[str, str] | None = None) -> Bucket:
    env = dict(os.environ) if env is None else env
    missing = [name for name in ENV if not env.get(name)]
    if missing:
        raise SystemExit(f"storage is not configured; set {', '.join(missing)}")
    import boto3
    from botocore.config import Config

    client = boto3.client(
        "s3",
        endpoint_url=env["R2_ENDPOINT_URL"],
        aws_access_key_id=env["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=env["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
        # R2 does not implement every checksum newer boto3 adds by default; the
        # hashes in version.json are what actually guard the content.
        config=Config(
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )
    return Bucket(client, env["R2_BUCKET"], versions.environment(env), env.get("R2_PREFIX", ""))


def guard(bucket: Bucket, *, mark: bool = False) -> None:
    """Refuse a bucket that belongs to the other environment."""
    held = bucket.get("environment.json")
    if held is None:
        if bucket.names("versions/") or bucket.names("runs/"):
            raise SystemExit("this bucket has content but no environment mark")
        if mark:
            bucket.put("environment.json", json.dumps(bucket.environment).encode(), new=True)
    elif json.loads(held) != bucket.environment:
        raise SystemExit(
            f"this bucket is for {json.loads(held)}, not {bucket.environment}; nothing was done"
        )


def _same_environment(bucket: Bucket, record: dict) -> None:
    made = record.get("environment")
    if made != bucket.environment:
        raise SystemExit(
            f"version {record['id']} was made for {made}, not {bucket.environment}; refused"
        )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe(name: str) -> str:
    if not isinstance(name, str) or not SAFE_NAME.fullmatch(name):
        raise SystemExit(f"refusing an unsafe name from storage: {name!r}")
    return name


def _expected(record: dict) -> dict[str, str]:
    """Every file of a version and the hash it must have."""
    files = record["files"]
    strange = set(files) - set(versions.FILES)
    if strange:
        raise SystemExit(f"version {record['id']} lists unknown files: {sorted(strange)}")
    return {**files, versions.MANIFEST_COPY: record["manifest_sha256"]}


def _put_once(bucket: Bucket, key: str, data: bytes) -> None:
    """Write a key that must never change. An identical retry is fine."""
    held = bucket.get(key)
    if held is None:
        bucket.put(key, data, new=True)
    elif held != data:
        raise SystemExit(f"{key} exists with other content; a version is never overwritten")


def _events(data: bytes | None) -> list[str]:
    return data.decode("utf-8").splitlines() if data else []


def _local_history(store: Path) -> bytes | None:
    path = store / "history.jsonl"
    return path.read_bytes() if path.exists() else None


def push(bucket: Bucket, store: Path) -> list[str]:
    """Upload what the bucket lacks and point it at the local active version."""
    active = versions.active(store)
    if active is None:
        raise SystemExit("nothing has been published locally")
    for record in versions.available(store):
        _same_environment(bucket, record)  # before anything is written
    guard(bucket, mark=True)
    local, remote = _local_history(store), bucket.get("history.jsonl")
    if _events(local)[: len(_events(remote))] != _events(remote):
        raise SystemExit("the bucket has history this machine does not; pull first")

    uploaded = []
    for record in versions.available(store):
        version = _safe(record["id"])
        folder = store / "versions" / version
        files = {name: (folder / name).read_bytes() for name in _expected(record)}
        if any(_sha(data) != _expected(record)[name] for name, data in files.items()):
            raise SystemExit(f"version {version} is damaged on disk; not uploaded")
        marker = f"versions/{version}/version.json"
        held = bucket.get(marker)
        if held is not None:
            if json.loads(held)["files"] != record["files"]:
                raise SystemExit(f"version {version} in the bucket holds other content")
            continue
        for name, data in files.items():
            _put_once(bucket, f"versions/{version}/{name}", data)
            if _sha(bucket.get(f"versions/{version}/{name}") or b"") != _sha(data):
                raise SystemExit(f"{version}/{name} did not arrive intact")
        _put_once(bucket, marker, (folder / "version.json").read_bytes())
        uploaded.append(version)

    bucket.put("history.jsonl", local or b"")
    pointer = {"version": active, "at": datetime.now(UTC).isoformat()}
    bucket.put("active.json", json.dumps(pointer).encode())
    prune(bucket)
    return uploaded


def remote_versions(bucket: Bucket) -> list[dict]:
    found = []
    for key in bucket.names("versions/"):
        if key.endswith("/version.json"):
            found.append(json.loads(bucket.get(key) or b"{}"))
    return sorted(found, key=lambda v: v["published_at"])


def active_version(bucket: Bucket) -> str:
    pointer = bucket.get("active.json")
    if pointer is None:
        raise SystemExit("the bucket has no active version")
    return _safe(json.loads(pointer)["version"])


def prune(bucket: Bucket) -> list[str]:
    """The same retention as on disk. A locked object stays and is reported."""
    items = remote_versions(bucket)
    keep = versions.retained(items, active_version(bucket))
    removed = []
    for record in items:
        if record["id"] in keep:
            continue
        try:
            # The marker goes first: what is left is never taken for a version.
            bucket.delete(f"versions/{record['id']}/version.json")
            for key in bucket.names(f"versions/{record['id']}/"):
                bucket.delete(key)
            removed.append(record["id"])
        except Exception as exc:  # a bucket lock refuses; publishing already worked
            print(f"::warning::could not remove {record['id']}: {type(exc).__name__}")
    return removed


def download(bucket: Bucket, store: Path, version: str) -> None:
    """Fetch one version into the store, complete and verified or not at all."""
    target = store / "versions" / _safe(version)
    marker = bucket.get(f"versions/{version}/version.json")
    if marker is None:
        raise SystemExit(f"no version {version} in the bucket")
    record = json.loads(marker)
    _same_environment(bucket, record)
    expected = _expected(record)
    if target.exists():
        if any(_sha((target / n).read_bytes()) != h for n, h in expected.items()):
            raise SystemExit(f"the local copy of {version} differs from the bucket")
        return
    staged = target.with_name(version + ".tmp")
    shutil.rmtree(staged, ignore_errors=True)
    staged.mkdir(parents=True)
    for name, digest in expected.items():
        data = bucket.get(f"versions/{version}/{name}")
        if data is None or _sha(data) != digest:
            shutil.rmtree(staged)
            raise SystemExit(f"{version}/{name} is missing or altered; nothing was changed")
        (staged / name).write_bytes(data)
    (staged / "version.json").write_bytes(marker)
    os.replace(staged, target)


def pull(
    bucket: Bucket, store: Path, tables: Path, manifest: Path, version: str | None = None
) -> str:
    """Make the bucket's active version (or `version`) the local tables."""
    guard(bucket)
    version = version or active_version(bucket)
    store.mkdir(parents=True, exist_ok=True)
    local, remote = _events(_local_history(store)), bucket.get("history.jsonl")
    theirs = _events(remote)
    if theirs[: len(local)] == local:
        download(bucket, store, version)
        (store / "history.jsonl").write_bytes(remote or b"")
    elif local[: len(theirs)] == theirs:
        download(bucket, store, version)  # this machine is ahead: keep its history
    else:
        raise SystemExit("local and remote history diverged; decide which is right by hand")
    tables.mkdir(parents=True, exist_ok=True)
    versions.restore(store, version, tables, manifest, "restore")
    return version


def push_run(bucket: Bucket, run: Path) -> int:
    """Upload a collection so it can be reviewed elsewhere. The cache stays behind."""
    guard(bucket, mark=True)
    files = [p for p in run.rglob("*") if p.is_file() and "cache" not in p.relative_to(run).parts]
    for path in files:
        bucket.put(f"runs/{_safe(run.name)}/{path.relative_to(run).as_posix()}", path.read_bytes())
    prune_runs(bucket)
    return len(files)


def prune_runs(bucket: Bucket, now: datetime | None = None) -> list[str]:
    """Drop collections older than KEEP_RUN_DAYS, always keeping the KEEP_RUNS newest.

    Published data lives on in versions/; this is only the material reviewed.
    """
    newest: dict[str, datetime] = {}
    keys: dict[str, list[str]] = {}
    for key, at in bucket.modified("runs/").items():
        name = key.split("/")[1]
        keys.setdefault(name, []).append(key)
        newest[name] = max(at, newest.get(name, at))
    limit = (now or datetime.now(UTC)) - timedelta(days=KEEP_RUN_DAYS)
    order = sorted(newest, key=lambda name: (newest[name], name))
    removed = [name for name in order[:-KEEP_RUNS] if newest[name] < limit]
    for name in removed:
        for key in keys[name]:
            bucket.delete(key)
    return removed


def pull_run(bucket: Bucket, store: Path, name: str) -> int:
    prefix = f"runs/{_safe(name)}/"
    keys = bucket.names(prefix)
    for key in keys:
        parts = [_safe(part) for part in key[len(prefix) :].split("/")]
        path = store.joinpath(name, *parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(bucket.get(key) or b"")
    return len(keys)


def check(bucket: Bucket) -> None:
    """A full round trip with made-up bytes, under its own prefix, then cleaned up."""
    guard(bucket)
    scratch = Bucket(
        bucket.client,
        bucket.name,
        bucket.environment,
        f"{bucket.prefix}_synthetic/{uuid.uuid4().hex}/",
    )
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        tables, manifest = root / "tables", root / "manifest.json"
        tables.mkdir()
        for name in versions.TABLES:
            (tables / f"{name}.csv.gz").write_bytes(f"synthetic {name}".encode())
        manifest.write_text("{}", encoding="utf-8")
        before = versions.digest(tables)
        before_env = os.environ.get("TRANSFERMARKT_ENVIRONMENT")
        os.environ["TRANSFERMARKT_ENVIRONMENT"] = bucket.environment
        try:
            versions.publish(root / "store", "synthetic", tables, tables, manifest, {})
            push(scratch, root / "store")
            pull(scratch, root / "copy", root / "restored", root / "restored.json")
            if versions.digest(root / "restored") != before:
                raise SystemExit("the restored files differ from the uploaded ones")
        finally:
            if before_env is None:
                del os.environ["TRANSFERMARKT_ENVIRONMENT"]
            else:
                os.environ["TRANSFERMARKT_ENVIRONMENT"] = before_env
            for key in scratch.names():
                scratch.delete(key)


def main(argv: list[str] | None = None) -> int:
    from pipelines.transfermarkt import refresh

    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "command", choices=["check", "push", "pull", "list", "push-run", "pull-run"]
    )
    parser.add_argument("--version", help="pull this version instead of the active one")
    parser.add_argument("--run", help="release name, for push-run and pull-run")
    args = parser.parse_args(argv)
    if args.command.endswith("-run") and not args.run:
        parser.error("--run is required")
    bucket = connect()
    store = refresh.RELEASES_DIR

    if args.command == "check":
        check(bucket)
        print("OK: upload, download, hashes, restore and delete work with synthetic data")
    elif args.command == "list":
        active = active_version(bucket)
        for item in remote_versions(bucket):
            mark = "*" if item["id"] == active else " "
            print(f"{mark} {item['id']}  published {item['published_at'][:19]}")
    elif args.command == "push-run":
        print(f"uploaded {push_run(bucket, store / args.run)} files")
    elif args.command == "pull-run":
        print(f"downloaded {pull_run(bucket, store, args.run)} files")
    else:
        with refresh.exclusive(store):
            if args.command == "push":
                print(f"uploaded versions: {', '.join(push(bucket, store)) or 'none'}")
            else:
                version = pull(bucket, store, refresh.TABLES_DIR, refresh.MANIFEST, args.version)
                print(f"active version: {version}")
                if os.environ.get("GITHUB_OUTPUT"):
                    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
                        out.write(f"version={version}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
