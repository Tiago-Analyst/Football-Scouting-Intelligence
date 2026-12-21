"""The private version store, against an S3 that runs in memory. Synthetic bytes."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pipelines.transfermarkt import storage, versions

boto3 = pytest.importorskip("boto3")
moto = pytest.importorskip("moto")


@pytest.fixture
def bucket() -> Iterator[storage.Bucket]:
    with moto.mock_aws():
        client = boto3.client(
            "s3",
            region_name="us-east-1",
            aws_access_key_id="test",
            aws_secret_access_key="test",  # moto accepts anything
        )
        client.create_bucket(Bucket="private")
        yield storage.Bucket(client, "private", "pilot")


def _publish(root: Path, version: str, content: str) -> None:
    """One synthetic version in `root/store`, built from `root/tables`."""
    release = root / "release" / version
    release.mkdir(parents=True)
    tables = root / "tables"
    tables.mkdir(exist_ok=True)
    for name in versions.TABLES:
        (release / f"{name}.csv.gz").write_bytes(f"{content} {name}".encode())
        if not (tables / f"{name}.csv.gz").exists():
            (tables / f"{name}.csv.gz").write_bytes(f"original {name}".encode())
    versions.publish(root / "store", version, release, tables, root / "manifest.json", {})


def _pull(bucket: storage.Bucket, root: Path, version: str | None = None) -> str:
    return storage.pull(bucket, root / "store", root / "tables", root / "manifest.json", version)


def test_a_fresh_machine_restores_the_same_bytes(bucket, tmp_path: Path) -> None:
    here, there = tmp_path / "here", tmp_path / "there"
    _publish(here, "v1", "one")

    assert len(storage.push(bucket, here / "store")) == 2  # the original and v1
    assert storage.push(bucket, here / "store") == []  # again: nothing new
    assert _pull(bucket, there) == "v1"

    assert versions.digest(there / "tables") == versions.digest(here / "tables")
    assert (there / "manifest.json").read_bytes() == (here / "manifest.json").read_bytes()
    assert versions.active(there / "store") == "v1"


def test_rollback_travels_and_any_version_can_be_restored(bucket, tmp_path: Path) -> None:
    here, there = tmp_path / "here", tmp_path / "there"
    _publish(here, "v1", "one")
    first = versions.digest(here / "tables")
    _publish(here, "v2", "two")
    storage.push(bucket, here / "store")

    versions.rollback(here / "store", here / "tables", here / "manifest.json", "v1")
    storage.push(bucket, here / "store")

    assert _pull(bucket, there) == "v1"
    assert versions.digest(there / "tables") == first
    assert _pull(bucket, there, "v2") == "v2"
    assert (there / "tables" / "players.csv.gz").read_bytes() == b"two players"


def test_altered_content_is_refused_and_nothing_changes(bucket, tmp_path: Path) -> None:
    here, there = tmp_path / "here", tmp_path / "there"
    _publish(here, "v1", "one")
    storage.push(bucket, here / "store")
    bucket.put("versions/v1/players.csv.gz", b"tampered")

    with pytest.raises(SystemExit, match="missing or altered"):
        _pull(bucket, there)

    assert not (there / "store" / "versions" / "v1").exists()
    assert not (there / "tables" / "players.csv.gz").exists()


def test_a_stale_machine_cannot_overwrite_the_bucket(bucket, tmp_path: Path) -> None:
    here, other = tmp_path / "here", tmp_path / "other"
    _publish(here, "v1", "one")
    storage.push(bucket, here / "store")
    _publish(other, "v1", "different")

    with pytest.raises(SystemExit, match="pull first"):
        storage.push(bucket, other / "store")
    assert storage.active_version(bucket) == "v1"


@pytest.mark.parametrize("name", ["../escape", "a/b", "", ".hidden"])
def test_names_from_the_bucket_cannot_leave_the_store(bucket, tmp_path: Path, name: str) -> None:
    with pytest.raises(SystemExit, match="unsafe name"):
        storage.download(bucket, tmp_path, name)


def test_old_versions_leave_the_bucket_by_the_same_policy(
    bucket, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(1, 5):
        _publish(tmp_path, f"v{number}", str(number))
    monkeypatch.setattr(versions, "retained", lambda items, current: {current, "v3"})

    storage.push(bucket, tmp_path / "store")

    assert [v["id"] for v in storage.remote_versions(bucket)] == ["v3", "v4"]
    assert not bucket.names("versions/v1/")


def test_a_collection_can_be_reviewed_elsewhere(bucket, tmp_path: Path) -> None:
    run = tmp_path / "releases" / "2027-01-04"
    (run / "tables").mkdir(parents=True)
    (run / "cache").mkdir()
    (run / "report.json").write_text("{}", encoding="utf-8")
    (run / "tables" / "players.csv.gz").write_bytes(b"synthetic")
    (run / "cache" / "a.json").write_text("{}", encoding="utf-8")

    assert storage.push_run(bucket, run) == 2  # the cache stays behind
    assert storage.pull_run(bucket, tmp_path / "copy", "2027-01-04") == 2
    assert (tmp_path / "copy" / "2027-01-04" / "tables" / "players.csv.gz").read_bytes() == (
        b"synthetic"
    )


def test_the_self_test_leaves_nothing_behind(bucket) -> None:
    storage.check(bucket)
    assert bucket.names() == []


def test_missing_configuration_names_the_variables_only() -> None:
    with pytest.raises(SystemExit) as stopped:
        storage.connect({"R2_BUCKET": "b", "R2_ACCESS_KEY_ID": "a-real-looking-value"})
    assert "R2_SECRET_ACCESS_KEY" in str(stopped.value)
    assert "a-real-looking-value" not in str(stopped.value)


def test_a_pilot_version_cannot_reach_production(
    bucket, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bucket.client.create_bucket(Bucket="live")
    live = storage.Bucket(bucket.client, "live", "production")
    _publish(tmp_path, "v1", "pilot data")

    with pytest.raises(SystemExit, match="made for pilot"):
        storage.push(live, tmp_path / "store")
    assert live.names() == []

    # A pilot machine pointed at the production bucket is stopped by its mark.
    monkeypatch.setenv("TRANSFERMARKT_ENVIRONMENT", "production")
    _publish(tmp_path / "prod", "p1", "production data")
    storage.push(live, tmp_path / "prod" / "store")
    pilot_on_live = storage.Bucket(bucket.client, "live", "pilot")
    with pytest.raises(SystemExit, match="this bucket is for production"):
        _pull(pilot_on_live, tmp_path / "there")
    with pytest.raises(SystemExit, match="this bucket is for production"):
        storage.push_run(pilot_on_live, tmp_path / "prod" / "release" / "p1")


def test_an_unknown_environment_is_refused() -> None:
    with pytest.raises(SystemExit, match="pilot or production"):
        versions.environment({"TRANSFERMARKT_ENVIRONMENT": "prod"})


def test_old_collections_expire_and_recent_ones_stay(bucket, tmp_path: Path) -> None:
    for number in range(10):
        run = tmp_path / f"run{number}"
        run.mkdir()
        (run / "report.json").write_text("{}", encoding="utf-8")
        storage.push_run(bucket, run)
    assert len(bucket.names("runs/")) == 10  # all recent

    removed = storage.prune_runs(bucket, now=datetime.now(UTC) + timedelta(days=91))

    assert len(removed) == 10 - storage.KEEP_RUNS
    assert len(bucket.names("runs/")) == storage.KEEP_RUNS
    assert bucket.names("runs/run9/")


def test_the_workflow_loads_only_an_approved_production_version() -> None:
    workflow = Path(__file__).parents[2] / ".github" / "workflows" / "pipeline.yml"
    text = workflow.read_text(encoding="utf-8")

    assert 'storage pull --version "$APPROVED_VERSION"' in text
    assert "storage pull ;;" not in text
    assert "TRANSFERMARKT_ENVIRONMENT: production" in text
    assert "secrets.R2_PRODUCTION_BUCKET" in text
