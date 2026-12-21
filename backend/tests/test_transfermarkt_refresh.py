"""The incremental Transfermarkt update, on synthetic data and without a network."""

from __future__ import annotations

import asyncio
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pipelines.transfermarkt import refresh, review, versions

PLAYER_COLUMNS = [
    "player_id",
    "name",
    "date_of_birth",
    "country_of_citizenship",
    "foot",
    "height_in_cm",
    "position",
    "sub_position",
    "contract_expiration_date",
    "current_club_id",
    "current_club_name",
    "current_club_domestic_competition_id",
    "market_value_in_eur",
    "highest_market_value_in_eur",
    "last_season",
    "url",
    "player_code",
]


def _player(pid: str, club: str) -> dict[str, str]:
    return {
        "player_id": pid,
        "name": f"Player {pid}",
        "date_of_birth": "1998-01-01 00:00:00",
        "country_of_citizenship": "Portugal",
        "foot": "right",
        "height_in_cm": "180",
        "position": "Midfield",
        "sub_position": "Central Midfield",
        "contract_expiration_date": "2027-06-30 00:00:00",
        "current_club_id": club,
        "current_club_name": f"Club {club}",
        "current_club_domestic_competition_id": "PO1",
        "market_value_in_eur": "500000",
        "highest_market_value_in_eur": "900000",
        "last_season": "2025",
    }


@pytest.fixture
def base(tmp_path: Path) -> Path:
    tables = tmp_path / "base"
    tables.mkdir()

    def write(name: str, columns: str, rows: list[dict[str, str]]) -> None:
        refresh.write_table(tables / f"{name}.csv.gz", columns.split(), rows)

    write(
        "players",
        " ".join(PLAYER_COLUMNS),
        [_player("1", "10"), _player("2", "10"), _player("3", "11")],
    )
    write(
        "clubs",
        "club_id name domestic_competition_id",
        [
            {"club_id": club, "name": f"Club {club}", "domestic_competition_id": "PO1"}
            for club in ("10", "11")
        ],
    )
    write(
        "competitions",
        "competition_id name country_name type",
        [{"competition_id": "PO1", "name": "liga", "type": "domestic_league"}],
    )
    write(
        "player_valuations",
        "player_id date market_value_in_eur current_club_name current_club_id "
        "player_club_domestic_competition_id",
        [{"player_id": "1", "date": "2026-05-01", "market_value_in_eur": "500000"}],
    )
    write(
        "transfers",
        "player_id transfer_date transfer_season from_club_id to_club_id from_club_name "
        "to_club_name transfer_fee market_value_in_eur player_name",
        [
            {
                "player_id": "1",
                "transfer_date": "2025-07-01",
                "transfer_season": "25/26",
                "from_club_id": "11",
                "to_club_id": "10",
                "transfer_fee": "0.000",
            }
        ],
    )
    return tables


def _record(pid: str, club: str, *, value: int | None = 800000, **extra: Any) -> dict:
    record: dict[str, Any] = {
        "id": pid,
        "name": f"Player {pid}",
        "lifeDates": {"dateOfBirth": "1998-01-01"},
        "nationalityDetails": {"nationalities": {"nationalityId": 1}},
        "attributes": {
            "height": 1.8,
            "preferredFoot": {"name": "right"},
            "positionGroup": "MIDFIELDER",
            "position": {"name": "Central Midfield"},
            "contractUntil": "2028-06-30",
        },
        "clubAssignments": [{"type": "current", "clubId": club}],
        "marketValueDetails": {"current": {"value": value, "determined": "2026-10-01"}},
    }
    record.update(extra)
    return record


def _movement(day: str, source: str, target: str, kind: str = "STANDARD") -> dict:
    return {
        "transferSource": {"clubId": source},
        "transferDestination": {"clubId": target},
        "typeDetails": {"type": kind},
        "details": {"date": day},
    }


def _bundle() -> dict:
    move = {
        "transferSource": {"clubId": "10"},
        "transferDestination": {"clubId": "11"},
        "details": {"date": "2026-08-01T00:00:00+02:00", "season": {"display": "26/27"}},
        "typeDetails": {"type": "ACTIVE_LOAN_TRANSFER"},
    }
    pending = {**move, "details": {"date": "2027-06-30", "isPending": True}}
    club = {"name": "Renamed", "baseDetails": {"primaryCompetitionId": "PO1"}}
    return {
        "fetched_at": "2026-12-21T00:00:00+00:00",
        "season": 2026,
        "attributes": {"countries": [{"id": 1, "name": "Portugal"}]},
        "competitions": [{"id": "PO1", "name": "Liga"}],
        "comp_clubs": {"PO1": ["10", "11"]},
        "clubs": {"10": club, "11": club},
        "requested_players": ["1", "2", "4"],
        "players": {
            "1": _record("1", "11"),  # moved, and revalued
            "2": _record("2", "515"),  # without a club
            "4": _record("4", "10"),  # new to the dataset
        },
        "transfers": {
            "1": {"history": {"terminated": [move], "pending": [pending]}},
            "2": {"history": {"terminated": [_movement("2026-07-01", "10", "515")]}},
        },
    }


def _rows(tables: Path, name: str) -> dict[tuple[str, ...], dict[str, str]]:
    return {refresh.key_of(name, row): row for row in refresh.read_table(tables, name)[1]}


def test_merge_updates_adds_and_keeps_history(base: Path, tmp_path: Path) -> None:
    report = refresh.build(tmp_path / "run", base, _bundle())

    assert report["errors"] == []
    tables = tmp_path / "run" / "tables"
    players = _rows(tables, "players")
    assert players[("1",)]["current_club_id"] == "11"
    assert players[("1",)]["market_value_in_eur"] == "800000"
    assert players[("2",)]["current_club_name"] == "Without Club"
    assert players[("2",)]["contract_expiration_date"] == ""
    assert players[("3",)] == _rows(base, "players")[("3",)]  # not returned: untouched
    assert players[("4",)]["last_season"] == "2026"
    assert _rows(tables, "clubs")[("10",)]["name"] == "Club 10"  # names are not rewritten
    assert set(_rows(base, "player_valuations")) < set(_rows(tables, "player_valuations"))
    transfers = _rows(tables, "transfers")
    assert ("1", "2026-08-01", "10", "11") in transfers
    assert len(transfers) == 3  # the pending move is not recorded
    assert report["pilot"]["players_new"] == 1
    assert report["pilot"]["club_changes"] == 2
    # The base move upstream no longer lists is flagged, and stays.
    assert [w for w in report["warnings"] if not w.startswith("pilot bar:")] == [
        "transfers waiting for review: {'gone_upstream': 1}"
    ]
    assert report["compare"]["players_changed"]["current_club_id"] == 2
    assert report["compare"]["players_changed"]["market_value_in_eur"] == 2  # not all rows


def test_missing_upstream_values_never_replace_known_ones(base: Path, tmp_path: Path) -> None:
    bundle = _bundle()
    bundle["players"] = {"1": _record("1", "10", value=None, attributes={}, lifeDates={})}
    bundle["requested_players"] = ["1"]

    report = refresh.build(tmp_path / "run", base, bundle)

    assert report["errors"] == []
    after = _rows(tmp_path / "run" / "tables", "players")[("1",)]
    before = _rows(base, "players")[("1",)]
    for column in (
        "market_value_in_eur",
        "sub_position",
        "height_in_cm",
        "date_of_birth",
        "contract_expiration_date",
        "foot",
    ):
        assert after[column] == before[column], column


def test_merging_the_same_bundle_twice_changes_nothing(base: Path, tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    refresh.build(first, base, _bundle())
    refresh.build(second, first / "tables", _bundle())

    for name in refresh.KEYS:
        assert (first / "tables" / f"{name}.csv.gz").read_bytes() == (
            second / "tables" / f"{name}.csv.gz"
        ).read_bytes(), name
    with (second / "changes.csv").open(encoding="utf-8") as handle:
        assert list(csv.DictReader(handle)) == []


def test_unknown_position_blocks_publication(base: Path, tmp_path: Path) -> None:
    bundle = _bundle()
    bundle["players"]["1"]["attributes"]["position"]["name"] = "Box-to-Box"

    run = tmp_path / "run"
    report = refresh.build(run, base, bundle)

    assert any("Box-to-Box" in error for error in report["errors"])
    with pytest.raises(SystemExit):
        refresh.publish(run, base, tmp_path / "manifest.json")


def test_publish_then_rollback_restores_the_base(base: Path, tmp_path: Path) -> None:
    run, manifest = tmp_path / "run", tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"retrieved_at": "2026-08-27T00:00:00"}), encoding="utf-8")
    original = {p.name: p.read_bytes() for p in base.iterdir()}
    refresh.build(run, base, _bundle())
    (run / "bundle.json").write_text(json.dumps(_bundle()), encoding="utf-8")

    refresh.publish(run, base, manifest)
    assert ("4",) in _rows(base, "players")
    assert json.loads(manifest.read_text(encoding="utf-8"))["retrieved_at"].startswith("2026-12-21")

    versions.rollback(tmp_path, base, manifest)
    assert {p.name: p.read_bytes() for p in base.iterdir()} == original
    assert "2026-08-27" in manifest.read_text(encoding="utf-8")


def test_nothing_goes_upstream_without_permission_and_blocks_are_not_cached(
    tmp_path: Path,
) -> None:
    answers = iter([httpx.Response(403), httpx.Response(200, text="{}")])
    inner = httpx.MockTransport(lambda request: next(answers))
    request = httpx.Request("GET", "https://example.invalid/player/1")

    async def scenario() -> None:
        closed = refresh.caching_transport(
            tmp_path, live=False, max_requests=9, delay=0, inner=inner
        )
        with pytest.raises(refresh.Refused):
            await closed.handle_async_request(request)
        live = refresh.caching_transport(tmp_path, live=True, max_requests=2, delay=0, inner=inner)
        assert (await live.handle_async_request(request)).status_code == 403
        assert list(tmp_path.glob("*.json")) == []
        assert (await live.handle_async_request(request)).status_code == 200
        assert (await live.handle_async_request(request)).status_code == 200  # from cache
        assert live.sent == 2

    asyncio.run(scenario())


class _Client:
    """The methods of the library's `TfmktClient` that `collect` uses."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def competition_clubs(self, comp: str) -> dict:
        return {"clubIds": ["10"], "seasonId": 2026}

    async def club_squad(self, club: str) -> dict:
        return {"squad": [{"playerId": "4"}]}

    async def players(self, ids: list[str]) -> dict:
        return {pid: _record(pid, "10" if pid == "4" else "11") for pid in ids}

    async def player_market_value_history(self, pid: str) -> dict:
        if self.fail:
            raise RuntimeError("blocked")
        return {"history": []}

    async def player_transfer_history(self, pid: str) -> None:
        return None

    async def attributes(self) -> dict:
        return {}

    async def competitions(self, ids: list[str]) -> dict:
        return {}

    async def clubs(self, ids: list[str]) -> dict:
        return {}


def test_collect_looks_for_players_who_left_and_fails_whole(base: Path) -> None:
    bundle = asyncio.run(refresh.collect(_Client(), base, ["PO1"], history_limit=1))

    assert bundle["requested_players"] == ["1", "2", "4"]  # 1 and 2 left the squad
    assert list(bundle["mv"]) == ["1"]  # moved players come first
    assert bundle["histories_skipped"] == 2
    with pytest.raises(RuntimeError):
        asyncio.run(refresh.collect(_Client(fail=True), base, ["PO1"], history_limit=1))


def _move(day: str, source: str, target: str) -> dict:
    return {
        "transferSource": {"clubId": source},
        "transferDestination": {"clubId": target},
        "details": {"date": day},
        "typeDetails": {"type": "STANDARD"},
    }


def _skipped(run: Path) -> dict[tuple[str, str], str]:
    with (run / "skipped.csv").open(encoding="utf-8") as handle:
        return {(r["player_id"], r["field"]): r["reason"] for r in csv.DictReader(handle)}


def test_a_partial_collection_cannot_be_published(base: Path, tmp_path: Path) -> None:
    bundle = _bundle()
    bundle["requested_players"] = ["1", "2", "3", "4"]  # 3 was not returned
    bundle["comp_clubs"] = {"PO1": []}
    bundle["squad_sizes"] = {"10": 25, "11": 0}

    errors = refresh.build(tmp_path / "run", base, bundle)["errors"]

    assert len([e for e in errors if e.startswith("partial")]) == 3
    with pytest.raises(SystemExit):
        refresh.publish(tmp_path / "run", base, tmp_path / "manifest.json")


def test_older_answers_never_replace_newer_data(base: Path, tmp_path: Path) -> None:
    bundle = _bundle()
    old = _record("1", "11")
    # Valued before the value we hold, and still at the club left in 2025.
    old["marketValueDetails"]["current"]["determined"] = "2026-01-01"
    old["clubAssignments"][0]["start"] = "2024-07-01"
    bundle["players"], bundle["requested_players"], bundle["transfers"] = {"1": old}, ["1"], {}
    run = tmp_path / "run"

    refresh.build(run, base, bundle)

    after = _rows(run / "tables", "players")[("1",)]
    assert after["market_value_in_eur"] == "500000"
    assert after["current_club_id"] == "10"
    assert after["contract_expiration_date"] == "2027-06-30 00:00:00"
    assert _skipped(run)[("1", "market_value_in_eur")] == "stale"
    assert _skipped(run)[("1", "current_club_id")] == "stale"
    assert ("1", "2026-01-01") in _rows(run / "tables", "player_valuations")  # still history

    bundle["fetched_at"] = "2026-11-01T00:00:00+00:00"
    with pytest.raises(SystemExit):  # collected before what `run` already holds
        refresh.build(tmp_path / "later", run / "tables", bundle)


def test_a_cached_answer_expires(tmp_path: Path) -> None:
    inner = httpx.MockTransport(lambda request: httpx.Response(200, text="{}"))
    request = httpx.Request("GET", "https://example.invalid/player/1")

    async def scenario() -> None:
        live = refresh.caching_transport(tmp_path, live=True, max_requests=1, delay=0, inner=inner)
        await live.handle_async_request(request)
        later = refresh.caching_transport(
            tmp_path, live=False, max_requests=1, delay=0, max_age_hours=0
        )
        with pytest.raises(refresh.Refused):
            await later.handle_async_request(request)

    asyncio.run(scenario())


def test_removed_and_unknown_are_told_apart(base: Path, tmp_path: Path) -> None:
    bundle = _bundle()
    moved = _record("1", "11")
    del moved["attributes"]["contractUntil"]
    bundle["players"] = {"1": moved, "2": _record("2", "123", value=None)}
    bundle["requested_players"] = ["1", "2"]
    bundle["transfers"]["2"] = {"history": {"terminated": [_movement("2026-07-01", "10", "123")]}}
    run = tmp_path / "run"

    report = refresh.build(run, base, bundle)

    assert report["errors"] == []
    retired = _rows(run / "tables", "players")[("2",)]
    assert retired["contract_expiration_date"] == ""
    assert retired["market_value_in_eur"] == "500000"  # the dataset keeps the last value
    assert _skipped(run)[("2", "market_value_in_eur")] == "unknown"
    assert _skipped(run)[("2", "contract_expiration_date")] == "removed"
    assert _skipped(run)[("1", "contract_expiration_date")] == "unknown_after_move"


def test_inconsistent_records_block_publication(base: Path, tmp_path: Path) -> None:
    bundle = _bundle()
    bundle["players"] = {
        pid: _record(pid, "10", lifeDates={"dateOfBirth": "1970-01-01"}) for pid in "123"
    }
    bundle["players"]["4"] = _record("999", "10")  # asked for 4, answered 999
    bundle["requested_players"] = ["1", "2", "3"]

    errors = refresh.build(tmp_path / "run", base, bundle)["errors"]

    assert any("birth dates" in e for e in errors)
    assert any("carries id 999" in e for e in errors)


def test_a_failure_while_publishing_leaves_the_base_as_it_was(
    base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, manifest = tmp_path / "run", tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    original = {p.name: p.read_bytes() for p in base.iterdir()}
    refresh.build(run, base, _bundle())
    replace, calls = versions._replace, []

    def failing(source: Path, target: Path) -> None:
        calls.append(target.name)
        if len(calls) == 3:
            raise OSError("disk full")
        replace(source, target)

    monkeypatch.setattr(versions, "_replace", failing)
    with pytest.raises(OSError, match="disk full"):
        refresh.publish(run, base, manifest)

    assert {p.name: p.read_bytes() for p in base.iterdir()} == original
    assert not (tmp_path / "versions" / "run").exists()
    refresh.publish(run, base, manifest)  # and it can simply be tried again


def test_runs_do_not_overlap_and_failures_raise_an_alert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with refresh.exclusive(tmp_path), pytest.raises(SystemExit), refresh.exclusive(tmp_path):
        pass
    assert not (tmp_path / ".lock").exists()

    monkeypatch.setattr(refresh, "RELEASES_DIR", tmp_path)
    assert refresh.main(["status"]) == 2  # nothing has run
    with pytest.raises(FileNotFoundError):
        refresh.main(["merge", "--run", "empty"])
    assert refresh.health(tmp_path, 8) == ["no cycle has ever run"]

    done = {
        "command": "cycle",
        "run": "a",
        "outcome": "ok",
        "finished": "2026-12-01T00:00:00+00:00",
    }
    refresh.record_run(tmp_path, done)
    day = datetime.fromisoformat
    assert refresh.health(tmp_path, 8, day("2026-12-02T00:00:00+00:00")) == []
    assert refresh.health(tmp_path, 8, day("2026-12-20T00:00:00+00:00"))
    refresh.record_run(tmp_path, {**done, "run": "b", "outcome": "failed"})
    assert "(b) ended failed" in refresh.health(tmp_path, 8, day("2026-12-02T00:00:00+00:00"))[0]


def test_a_move_outside_the_collected_competitions_keeps_a_club_name(
    base: Path, tmp_path: Path
) -> None:
    bundle = _bundle()
    bundle["clubs"]["99"] = {"name": "Elsewhere", "baseDetails": {"primaryCompetitionId": "L2"}}
    bundle["players"]["1"] = _record("1", "99")
    bundle["players"]["4"] = _record("4", "77")  # no record of this club

    report = refresh.build(tmp_path / "run", base, bundle)

    assert _rows(tmp_path / "run" / "tables", "clubs")[("99",)]["name"] == "Elsewhere"
    assert "1 players are at a club with no record; no club would show" in report["warnings"]


# -- Review of transfers and positions ----------------------------------------


def _move(day: str, source: str, target: str) -> dict[str, str]:
    return {"player_id": "1", "transfer_date": day, "from_club_id": source, "to_club_id": target}


@pytest.mark.parametrize(
    ("new", "old", "old_listed", "expected"),
    [
        (
            _move("2026-07-01", "20", "30"),
            _move("2026-07-01", "10", "30"),
            False,
            "suspected_correction",
        ),
        (
            _move("2010-07-01", "20", "30"),
            _move("2011-07-01", "20", "40"),
            False,
            "suspected_correction",
        ),
        (
            _move("2026-07-01", "20", "30"),
            _move("2026-07-01", "10", "30"),
            True,
            "possible_duplicate",
        ),
        (
            _move("2026-07-03", "10", "30"),
            _move("2026-07-01", "10", "30"),
            True,
            "possible_duplicate",
        ),
        # A loan and the return from it, or two moves on one day.
        (_move("2026-07-01", "30", "10"), _move("2026-07-01", "10", "30"), True, ""),
        (_move("2026-07-01", "30", "40"), _move("2026-07-01", "10", "30"), True, ""),
        # The same loan a season later.
        (_move("2026-07-01", "10", "30"), _move("2025-07-01", "10", "30"), True, ""),
        # Only the retirement placeholder in common.
        (_move("2026-07-01", "20", "515"), _move("2026-01-01", "30", "515"), False, ""),
    ],
)
def test_a_new_move_is_confirmed_or_held(new, old, old_listed, expected) -> None:
    upstream = {tuple(new.values())} | ({tuple(old.values())} if old_listed else set())
    assert review.classify(new, [old], upstream)[0] == expected


def _corrected_bundle() -> dict:
    """Upstream now says the move of 2025-07-01 started at club 12, not 11."""
    bundle = _bundle()
    record = {
        "transferSource": {"clubId": "12"},
        "transferDestination": {"clubId": "10"},
        "typeDetails": {"type": "STANDARD"},
        "details": {"date": "2025-07-01"},
    }
    bundle["transfers"] = {"1": {"history": {"terminated": [record]}}}
    return bundle


OLD, NEW = ("1", "2025-07-01", "11", "10"), ("1", "2025-07-01", "12", "10")


def _decide(run: Path, name: str, key: tuple[str, ...], columns, decision: str) -> None:
    run.mkdir(parents=True, exist_ok=True)
    with (run / name).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([*columns, "decision"])
        writer.writerow([*key, decision])


@pytest.mark.parametrize(
    ("decision", "served", "status"),
    [
        (None, [OLD], {NEW: "pending"}),
        ("correction", [NEW], {NEW: "corrected", OLD: "superseded"}),
        ("distinct", [OLD, NEW], {NEW: "distinct"}),
        ("reject", [OLD], {NEW: "rejected"}),
    ],
)
def test_a_suspected_correction_is_never_served_twice_by_default(
    base: Path, tmp_path: Path, decision, served, status
) -> None:
    run = tmp_path / "run"
    if decision:
        _decide(run, "transfer_decisions.csv", NEW, review.TRANSFER_KEY, decision)

    report = refresh.build(run, base, _corrected_bundle())

    assert report["errors"] == []
    assert sorted(_rows(run / "tables", "transfers")) == sorted(served)
    ledger = {
        refresh.key_of("transfers", r): r["status"]
        for r in refresh.read_ledger(run / "tables", "transfer_ledger")
    }
    assert ledger == status
    assert report["compare"]["review"]["transfers"]["confirmed_added"] == 0
    # A second collection gives the same answer: no decision is lost or undone.
    again = tmp_path / "again"
    refresh.build(again, run / "tables", _corrected_bundle())
    assert sorted(_rows(again / "tables", "transfers")) == sorted(served)


def test_a_decision_about_nothing_is_refused(base: Path, tmp_path: Path) -> None:
    run = tmp_path / "run"
    _decide(run, "transfer_decisions.csv", ("9", "x", "y", "z"), review.TRANSFER_KEY, "reject")
    with pytest.raises(SystemExit, match="nothing is waiting"):
        refresh.build(run, base, _bundle())


@pytest.mark.parametrize(
    ("decision", "expected"), [(None, "old"), ("approve", "new"), ("reject", "old")]
)
def test_a_position_change_waits_for_approval(
    base: Path, tmp_path: Path, decision, expected
) -> None:
    old = _rows(base, "players")[("1",)]["sub_position"]
    new = "Centre-Back" if old != "Centre-Back" else "Right Winger"
    bundle = _bundle()
    bundle["players"]["1"]["attributes"]["position"] = {"name": new}
    run = tmp_path / "run"
    if decision:
        _decide(run, "position_decisions.csv", ("1", old, new), review.POSITION_KEY, decision)

    report = refresh.build(run, base, bundle)

    assert report["errors"] == []
    served = _rows(run / "tables", "players")[("1",)]["sub_position"]
    assert served == {"old": old, "new": new}[expected]
    assert bool(report["compare"]["position_changes"]) == (expected == "new")


def test_any_retained_version_can_be_restored_and_old_ones_are_pruned(
    base: Path, tmp_path: Path
) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    store = tmp_path / "releases"
    digests = []
    for number in range(4):
        bundle = _bundle()
        bundle["players"]["1"] = _record("1", "11", value=900000 + number)
        run = store / f"v{number}"
        refresh.build(run, base, bundle)
        refresh.publish(run, base, manifest)
        digests.append(versions.digest(base))
    assert versions.active(store) == "v3"
    assert versions.mismatch(store, base) is None

    versions.rollback(store, base, manifest, "v1")
    assert versions.digest(base) == digests[1]
    assert json.loads(manifest.read_text(encoding="utf-8"))["release"] == "v1"

    (base / "players.csv.gz").write_bytes(
        (store / "versions" / "v0" / "players.csv.gz").read_bytes()
    )
    assert "not the active version v1" in versions.mismatch(store, base)

    removed = versions.prune(store, keep_last=1, months=1)
    kept = [v["id"] for v in versions.available(store)]
    assert "v0" in removed and "v1" in kept and "v3" in kept
    assert any(v.startswith("original-") for v in kept)
    assert [e["event"] for e in versions.history(store)] == ["baseline"] + ["publish"] * 4 + [
        "rollback"
    ]


# -- The club shown and the history shown must agree ---------------------------


def _one_player(club: str, moves: list[dict] | None) -> dict:
    """Player 1 as upstream has them: at `club`, with `moves` as their history."""
    bundle = _bundle()
    bundle["players"] = {"1": _record("1", club)}
    bundle["requested_players"] = ["1"]
    history = [_movement("2025-07-01", "11", "10"), *(moves or [])]
    bundle["transfers"] = {} if moves is None else {"1": {"history": {"terminated": history}}}
    return bundle


@pytest.mark.parametrize(
    ("club", "moves", "shown", "new_moves"),
    [
        # A transfer, and a loan: the history explains the club.
        ("11", [_movement("2026-08-01", "10", "11")], "11", 1),
        ("11", [_movement("2026-08-01", "10", "11", "ACTIVE_LOAN_TRANSFER")], "11", 1),
        # A loan and the return from it.
        (
            "10",
            [_movement("2026-07-01", "10", "11"), _movement("2026-09-01", "11", "10")],
            "10",
            2,
        ),
        # Two moves on one day end at the second club.
        (
            "99",
            [_movement("2026-08-01", "10", "11"), _movement("2026-08-01", "11", "99")],
            "99",
            2,
        ),
        # An announced return does not change where the player is today.
        (
            "11",
            [_movement("2026-08-01", "10", "11"), _movement("2027-06-30", "11", "10")],
            "11",
            2,
        ),
        # Without a club, and retired, with the movement that says so.
        ("515", [_movement("2026-07-01", "10", "515")], "515", 1),
        ("123", [_movement("2026-07-01", "10", "123")], "123", 1),
        # No movement explains it, or the history was not collected: keep the old club.
        ("515", [], "10", 0),
        ("11", None, "10", 0),
        # The history is ahead of the record: the move waits.
        ("10", [_movement("2026-08-01", "10", "11")], "10", 0),
    ],
)
def test_club_and_history_never_contradict_each_other(
    base: Path, tmp_path: Path, club, moves, shown, new_moves
) -> None:
    report = refresh.build(tmp_path / "run", base, _one_player(club, moves))

    assert report["errors"] == []
    tables = tmp_path / "run" / "tables"
    player = _rows(tables, "players")[("1",)]
    assert player["current_club_id"] == shown
    assert len(_rows(tables, "transfers")) == 1 + new_moves
    if shown == "10" and club != "10":
        assert player["contract_expiration_date"].startswith("2027-06-30")
        assert report["compare"]["review"]["clubs_held"] == 1


def test_a_pending_move_holds_the_club_until_it_is_approved(base: Path, tmp_path: Path) -> None:
    # Upstream drops the move we hold and says the player left for 99 instead.
    bundle = _one_player("99", [])
    bundle["transfers"] = {"1": {"history": {"terminated": [_movement("2025-07-01", "11", "99")]}}}
    key = ("1", "2025-07-01", "11", "99")

    refresh.build(tmp_path / "held", base, bundle)
    assert _rows(tmp_path / "held" / "tables", "players")[("1",)]["current_club_id"] == "10"
    assert list(_rows(tmp_path / "held" / "tables", "transfers")) == [OLD]

    run = tmp_path / "approved"
    _decide(run, "transfer_decisions.csv", key, review.TRANSFER_KEY, "correction")
    refresh.build(run, base, bundle)
    assert _rows(run / "tables", "players")[("1",)]["current_club_id"] == "99"
    assert list(_rows(run / "tables", "transfers")) == [key]


def test_a_week_below_the_pilot_bar_is_flagged_without_being_blocked(
    base: Path, tmp_path: Path
) -> None:
    bundle = _bundle()
    for number in range(100, 193):  # with the three above, 96 returned of 103: 93%
        bundle["players"][str(number)] = _record(str(number), "10")
    missing = [str(number) for number in range(900, 907)]
    bundle["requested_players"] = [*bundle["players"], *missing]

    report = refresh.build(tmp_path / "run", base, bundle)

    assert report["errors"] == []
    assert any("requested players" in w for w in report["warnings"])


@pytest.mark.parametrize(
    ("listed", "season", "expected"),
    [
        (["10", "11"], "2026", []),
        (["10", "11", "12"], "2026", ["pilot bar: PO1 is missing clubs 12"]),
        # Same number of clubs, but not the same clubs.
        (
            ["10", "12"],
            "2026",
            ["pilot bar: PO1 is missing clubs 12", "pilot bar: PO1 returned unlisted clubs 11"],
        ),
        (["10", "11"], "2025", ["pilot bar: no expected club list for PO1 in season 2026"]),
        ([], "2026", ["pilot bar: no expected club list for PO1 in season 2026"]),
    ],
)
def test_the_pilot_checks_which_clubs_answered_not_how_many(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listed, season, expected
) -> None:
    path = tmp_path / "clubs.yaml"
    path.write_text(f'season: "{season}"\ncompetitions: {{PO1: {listed}}}\n', encoding="utf-8")
    monkeypatch.setattr(refresh, "PILOT_CLUBS", path)
    bundle = {"season": "2026", "comp_clubs": {"PO1": ["10", "11"]}}

    assert refresh.below_pilot_bar(bundle, set(), set()) == expected
