"""Incremental update of the Transfermarkt snapshot through felipeall/transfermarkt-api.

The active tables are never edited by `cycle` or `merge`. Each run writes a
release under `data/raw/transfermarkt/releases/<run>/`:

    cache/        every upstream response, so a run can resume and be replayed (48h)
    bundle.json   what was collected
    tables/       the five tables, base plus changes, and the two ledgers
    changes.csv   every value added or altered
    skipped.csv   every value deliberately not applied, and why
    review_transfers.csv, review_positions.csv
                  what is waiting for a person (see `review.py`)
    report.json   validation errors, warnings and pilot measurements

Nothing is requested from Transfermarkt unless `--live` is given. A block, a
timeout or an exhausted request budget aborts the run; nothing is retried
and no block is worked around.

    python -m pipelines.transfermarkt.refresh cycle --run 2027-01-04 --competitions PO1 FI1
    python -m pipelines.transfermarkt.refresh merge --run 2027-01-04     # after deciding
    python -m pipelines.transfermarkt.refresh publish --run 2027-01-04
    python -m pipelines.transfermarkt.refresh versions
    python -m pipelines.transfermarkt.refresh rollback [--to <version>]
    python -m pipelines.transfermarkt.refresh status

`cycle` (fetch, merge, validate) is what a scheduler would call. It never
publishes. `publish` replaces the local tables only, refuses a release with
validation errors and keeps every version the retention policy covers (see
`versions.py`). One run at a time (a lock file), every run is appended to
`releases/runs.jsonl`, and `status` exits 2 when the last cycle failed, the last
success is too old or the tables are not the active version.
The library is needed only to fetch: `pip install transfermarkt-api==5.0.0`.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import gzip
import hashlib
import io
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

from pipelines.transfermarkt import review, versions

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw" / "transfermarkt"
TABLES_DIR = RAW_DIR / "tables"
MANIFEST = RAW_DIR / "transfermarkt-datasets.manifest.json"
RELEASES_DIR = RAW_DIR / "releases"

KEYS = {
    "players": ("player_id",),
    "clubs": ("club_id",),
    "competitions": ("competition_id",),
    "player_valuations": ("player_id", "date"),
    "transfers": ("player_id", "transfer_date", "from_club_id", "to_club_id"),
}
#: Transfermarkt's placeholder clubs. Being there is a fact about the player,
#: so it is the one case where a contract or competition is allowed to empty.
CLUBLESS = {"515": "Without Club", "123": "Retired"}
BROAD_POSITION = {
    "GOALKEEPER": "Goalkeeper",
    "DEFENDER": "Defender",
    "MIDFIELDER": "Midfield",
    "FORWARD": "Attack",
}
SINCE = "2026-07-01"
#: Rough size of a full update (44 competitions), used only for the estimate.
SCOPE_CLUBS, SCOPE_PLAYERS = 800, 17_000
AS_OF = "as_of.json"
#: A cached answer older than this is asked for again, never merged as current.
CACHE_HOURS = 48
#: A collection that returns less than this is partial and is not publishable.
MIN_RETURNED_SHARE, MIN_CLUB_SHARE = 0.9, 0.75
PILOT_RETURNED_SHARE = 0.95
PILOT_CLUBS = REPO_ROOT / "config" / "transfermarkt_pilot_clubs.yaml"
STALE_LOCK_HOURS = 12


class Refused(Exception):
    """A request this run was not allowed to make."""


# -- Tables -------------------------------------------------------------------


def read_table(tables: Path, name: str) -> tuple[list[str], list[dict[str, str]]]:
    with gzip.open(tables / f"{name}.csv.gz", "rt", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def write_table(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, columns, lineterminator="\n", restval="")
    writer.writeheader()
    writer.writerows(rows)
    # mtime=0 and no filename: the same content must give the same bytes.
    with path.open("wb") as raw, gzip.GzipFile("", "wb", fileobj=raw, mtime=0) as out:
        out.write(buffer.getvalue().encode("utf-8"))


def key_of(name: str, row: dict[str, str]) -> tuple[str, ...]:
    return tuple(row.get(column, "") for column in KEYS[name])


class Table:
    """One snapshot table, merged by key. Rows are never removed."""

    def __init__(self, tables: Path, name: str, changes: list[dict[str, str]]) -> None:
        self.name = name
        self.columns, self.rows = read_table(tables, name)
        self.index = {key_of(name, row): row for row in self.rows}
        self.changes = changes

    def upsert(
        self, new: dict[str, str], *, keep: tuple[str, ...] = (), clear: tuple[str, ...] = ()
    ) -> None:
        """Add `new`, or update the existing row.

        An empty new value never replaces a filled one unless its column is in
        `clear`. A column in `keep` is filled when empty and otherwise left.
        """
        new = {column: value for column, value in new.items() if column in self.columns}
        key = key_of(self.name, new)
        old = self.index.get(key)
        if old is None:
            row = {column: new.get(column, "") for column in self.columns}
            self.rows.append(row)
            self.index[key] = row
            self._log(key, "(row)", "", "added")
            return
        for column, value in new.items():
            before = old.get(column, "")
            if value == before or _same(before, value):
                continue
            if (not value and column not in clear) or (before and column in keep):
                continue
            old[column] = value
            self._log(key, column, before, value)

    def _log(self, key: tuple[str, ...], field: str, old: str, new: str) -> None:
        self.changes.append(
            {"table": self.name, "key": "|".join(key), "field": field, "old": old, "new": new}
        )


def _same(a: str, b: str) -> bool:
    """`1000000` and `1000000.000` are one value, as are two forms of a date."""
    if not a or not b:
        return False
    try:
        return float(a) == float(b)
    except ValueError:
        return a.removesuffix(" 00:00:00") == b.removesuffix(" 00:00:00")


# -- Upstream records -> rows -------------------------------------------------


def _money(money: dict | None) -> str:
    # 0 is how upstream writes "no valuation".
    value = (money or {}).get("value")
    return str(int(value)) if value else ""


def _day(value: str | None) -> str:
    return (value or "")[:10]


def _stamp(value: str | None) -> str:
    return f"{_day(value)} 00:00:00" if value else ""


def _slug(relative_url: str | None) -> str:
    parts = (relative_url or "").strip("/").split("/")
    return parts[0] if parts else ""


def _url(relative_url: str | None) -> str:
    return f"https://www.transfermarkt.co.uk{relative_url}" if relative_url else ""


def current_assignment(player: dict) -> dict:
    return next((a for a in player.get("clubAssignments") or [] if a.get("type") == "current"), {})


def completed_transfers(data: dict | None) -> list[dict]:
    # Pending moves can still be cancelled, so only completed ones are used.
    return ((data or {}).get("history") or {}).get("terminated") or []


def player_row(
    player: dict, countries: dict[int, str], club_comp: dict[str, str], club_names: dict[str, str]
) -> dict[str, str]:
    attributes = player.get("attributes") or {}
    life = player.get("lifeDates") or {}
    nationalities = (player.get("nationalityDetails") or {}).get("nationalities") or {}
    values = player.get("marketValueDetails") or {}
    club = str(current_assignment(player).get("clubId") or "")
    height = attributes.get("height")
    born = "" if life.get("isDateOfBirthUnknown") else _stamp(life.get("dateOfBirth"))
    return {
        "player_id": str(player["id"]),
        "name": player.get("name") or "",
        "date_of_birth": born,
        "country_of_citizenship": countries.get(nationalities.get("nationalityId"), ""),
        "foot": (attributes.get("preferredFoot") or {}).get("name") or "",
        "height_in_cm": str(round(height * 100)) if height else "",
        "position": BROAD_POSITION.get(attributes.get("positionGroup"), ""),
        "sub_position": (attributes.get("position") or {}).get("name") or "",
        "contract_expiration_date": ""
        if club in CLUBLESS
        else _stamp(attributes.get("contractUntil")),
        "current_club_id": club,
        "current_club_name": CLUBLESS.get(club) or club_names.get(club, ""),
        "current_club_domestic_competition_id": "" if club in CLUBLESS else club_comp.get(club, ""),
        "market_value_in_eur": _money(values.get("current")),
        "highest_market_value_in_eur": _money(values.get("highest")),
        "url": _url(player.get("relativeUrl")),
        "player_code": _slug(player.get("relativeUrl")),
    }


def data_as_of(tables: Path) -> str:
    """When the newest collection merged into these tables was made, if any."""
    path = tables / AS_OF
    return json.loads(path.read_text(encoding="utf-8"))["as_of"] if path.exists() else ""


def guard(
    row: dict[str, str],
    old: dict[str, str],
    player: dict,
    newest_value: str,
    last_move: tuple[str, str] | None,
    skipped: list[dict[str, str]],
) -> None:
    """Blank whatever must not be applied to a known player, and record why.

    A blanked value leaves the known one in place. `stale` (upstream answered
    with something older than what we hold) and `unknown` (upstream does not
    say) are kept apart from `removed` (upstream says there is no value any
    more, which is applied). A failed request never gets here: it aborts.
    """

    def note(field: str, reason: str) -> None:
        skipped.append(
            {
                "player_id": row["player_id"],
                "field": field,
                "reason": reason,
                "kept": "" if reason == "removed" else old.get(field, ""),
                "offered": row.get(field, ""),
            }
        )

    club = row["current_club_id"]
    moved = bool(club) and club != old.get("current_club_id")
    current = (player.get("marketValueDetails") or {}).get("current") or {}
    determined = _day(current.get("determined"))
    if row["market_value_in_eur"] and determined and determined < newest_value:
        note("market_value_in_eur", "stale")
        row["market_value_in_eur"] = ""

    # Upstream still has them where they were before a move we already hold.
    started = _day(current_assignment(player).get("start"))
    if (
        moved
        and started
        and last_move
        and last_move[1] == old.get("current_club_id")
        and started < last_move[0]
    ):
        for field in (
            "current_club_id",
            "current_club_name",
            "current_club_domestic_competition_id",
            "contract_expiration_date",
        ):
            note(field, "stale")
            row[field] = ""
        return

    removed = set()
    if club in CLUBLESS:
        removed.add("contract_expiration_date")
    for field in (
        "date_of_birth",
        "country_of_citizenship",
        "foot",
        "height_in_cm",
        "sub_position",
        "market_value_in_eur",
        "contract_expiration_date",
        "current_club_id",
    ):
        if old.get(field) and not row.get(field):
            if field in removed:
                note(field, "removed")
            elif field == "contract_expiration_date" and moved:
                # Kept, but it belongs to the previous club: somebody should look.
                note(field, "unknown_after_move")
            else:
                note(field, "unknown")


def _write_csv(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, columns)
        writer.writeheader()
        writer.writerows(rows)


def read_ledger(tables: Path, name: str) -> list[dict[str, str]]:
    return read_table(tables, name)[1] if (tables / f"{name}.csv.gz").exists() else []


def position_groups() -> dict[str, str]:
    path = REPO_ROOT / "config" / "position_mapping.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))["transfermarkt"]["sub_position"]


def merge(bundle: dict, base: Path, out: Path) -> list[dict[str, str]]:
    """Write `out/tables` as the base tables plus what `bundle` collected."""
    collected = str(bundle.get("fetched_at") or "")
    if collected < data_as_of(base):
        raise SystemExit(
            f"collected {collected}, older than the data already merged "
            f"({data_as_of(base)}); refusing to go back in time"
        )
    changes: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    tables = {name: Table(base, name, changes) for name in KEYS}
    held = review.Review(
        read_ledger(base, "transfer_ledger"),
        read_ledger(base, "position_ledger"),
        out,
        collected,
    )
    groups = position_groups()
    attributes = bundle.get("attributes") or {}
    countries = {c["id"]: c["name"] for c in attributes.get("countries", [])}
    clubs = bundle.get("clubs", {})
    club_comp = {
        cid: (club.get("baseDetails") or {}).get("primaryCompetitionId") or ""
        for cid, club in clubs.items()
    }
    season = str(bundle.get("season") or "")

    for comp in bundle.get("competitions", []):
        tables["competitions"].upsert(
            {
                "competition_id": comp["id"],
                "competition_code": _slug(comp.get("relativeUrl")),
                "name": _slug(comp.get("relativeUrl")) or comp.get("name", ""),
                "type": "domestic_league",
                "country_name": countries.get(
                    (comp.get("originDetails") or {}).get("countryId"), ""
                ),
                "url": _url(comp.get("relativeUrl")),
            },
            # What the dataset already says about a competition stays.
            keep=("competition_code", "name", "type", "country_name", "url"),
        )

    member_of = {cid: comp for comp, ids in bundle.get("comp_clubs", {}).items() for cid in ids}
    for cid, comp_id in member_of.items():
        club = clubs.get(cid)
        if not club:
            continue
        squad = (club.get("squadDetails") or {}).get("squadSize")
        tables["clubs"].upsert(
            {
                "club_id": cid,
                "club_code": _slug(club.get("relativeUrl")),
                "name": club.get("name") or "",
                "domestic_competition_id": comp_id,
                "squad_size": str(squad or ""),
                "last_season": season,
                "url": _url(club.get("relativeUrl")),
            },
            # Identity resolution matches on the club name the dataset uses.
            keep=("name", "club_code", "url"),
        )

    # A player can move outside the collected competitions. Without a row for the
    # club the loader cannot name it, and the site would show no club at all.
    at_clubs = {
        str(current_assignment(player).get("clubId") or "")
        for player in bundle.get("players", {}).values()
    }
    for cid in sorted(at_clubs - set(member_of) - set(CLUBLESS)):
        club = clubs.get(cid)
        if not club or not club.get("name"):
            continue
        tables["clubs"].upsert(
            {
                "club_id": cid,
                "club_code": _slug(club.get("relativeUrl")),
                "name": club["name"],
                "domestic_competition_id": club_comp.get(cid, ""),
                "url": _url(club.get("relativeUrl")),
            },
            keep=("name", "club_code", "url", "domestic_competition_id"),
        )

    club_names = {cid: club.get("name") or "" for cid, club in clubs.items()}
    club_names.update({row["club_id"]: row["name"] for row in tables["clubs"].rows})

    newest_value: dict[str, str] = {}
    for point in tables["player_valuations"].rows:
        pid = point["player_id"]
        newest_value[pid] = max(newest_value.get(pid, ""), point["date"])
    # The latest move already made: announced future ones say nothing about now.
    last_move: dict[str, tuple[str, str]] = {}
    for moved in tables["transfers"].rows:
        day, pid = moved["transfer_date"], moved["player_id"]
        if day <= collected[:10] and day >= last_move.get(pid, ("", ""))[0]:
            last_move[pid] = (day, moved["to_club_id"])

    for pid, player in bundle.get("players", {}).items():
        row = player_row(player, countries, club_comp, club_names)
        known = tables["players"].index.get((str(pid),))
        if known is None:
            row["last_season"] = season
        else:
            guard(
                row,
                dict(known),
                player,
                newest_value.get(str(pid), ""),
                last_move.get(str(pid)),
                skipped,
            )
            held.hold_position(row, dict(known), groups)
        clubless = row["current_club_id"] in CLUBLESS
        clear: tuple[str, ...] = ()
        if clubless:
            clear = ("contract_expiration_date", "current_club_domestic_competition_id")
        tables["players"].upsert(row, keep=("name", "url", "player_code"), clear=clear)
        values = player.get("marketValueDetails") or {}
        history = (bundle.get("mv", {}).get(pid) or {}).get("history") or []
        points = [(e.get("marketValue"), str(e.get("clubId") or "")) for e in history]
        points += [(values.get("previous"), ""), (values.get("current"), row["current_club_id"])]
        for money, club_id in points:
            day, amount = _day((money or {}).get("determined")), _money(money)
            if not day or not amount:
                continue
            tables["player_valuations"].upsert(
                {
                    "player_id": str(pid),
                    "date": day,
                    "market_value_in_eur": amount,
                    "current_club_id": club_id,
                    "current_club_name": club_names.get(club_id, ""),
                    "player_club_domestic_competition_id": club_comp.get(club_id, ""),
                },
                keep=(
                    "current_club_id",
                    "current_club_name",
                    "player_club_domestic_competition_id",
                ),
            )

    held.apply_positions(tables["players"])
    names = {row["player_id"]: row["name"] for row in tables["players"].rows}
    had = len(tables["transfers"].rows)
    upstream: set[tuple[str, ...]] = set()
    for pid, data in bundle.get("transfers", {}).items():
        for record in completed_transfers(data):
            details = record["details"]
            if not _day(details.get("date")):
                continue
            source = str(record["transferSource"].get("clubId") or "")
            target = str(record["transferDestination"].get("clubId") or "")
            fee = details.get("fee") or {}
            amount = fee.get("value")
            label = ((fee.get("compact") or {}).get("content") or "").strip().lower()
            if amount is None and label == "free transfer":
                amount = 0
            value = (details.get("marketValue") or {}).get("value")
            key = (str(pid), _day(details.get("date")), source, target)
            upstream.add(key)
            if held.holds(key, tables["transfers"].index):
                continue
            tables["transfers"].upsert(
                {
                    "player_id": str(pid),
                    "transfer_date": _day(details.get("date")),
                    "transfer_season": (details.get("season") or {}).get("display") or "",
                    "from_club_id": source,
                    "to_club_id": target,
                    "from_club_name": CLUBLESS.get(source) or club_names.get(source, ""),
                    "to_club_name": CLUBLESS.get(target) or club_names.get(target, ""),
                    "transfer_fee": "" if amount is None else f"{float(amount):.3f}",
                    "market_value_in_eur": f"{float(value):.3f}" if value else "",
                    "player_name": names.get(str(pid), ""),
                },
                keep=("from_club_name", "to_club_name", "player_name", "transfer_season"),
            )

    # A pending move is still listed upstream, so what we hold is not "gone".
    upstream |= {
        (
            str(pid),
            _day(r["details"].get("date")),
            str(r["transferSource"].get("clubId") or ""),
            str(r["transferDestination"].get("clubId") or ""),
        )
        for pid, data in bundle.get("transfers", {}).items()
        for r in ((data or {}).get("history") or {}).get("pending") or []
    }
    before = {key_of("transfers", row) for row in tables["transfers"].rows[:had]}
    held.apply_transfers(tables["transfers"], had, upstream, collected[:10])
    _, base_players = read_table(base, "players")
    disagreeing = held.agree(
        tables["players"],
        tables["transfers"],
        {row["player_id"]: row for row in base_players},
        before,
        [str(pid) for pid in bundle.get("players", {})],
        collected[:10],
    )
    # A valuation must not name the club that was held back either.
    offered = {
        row["player_id"]: row["offered_club"]
        for row in disagreeing
        if row["reason"].startswith("no movement")
    }
    _, base_values = read_table(base, "player_valuations")
    valued = {key_of("player_valuations", row) for row in base_values}
    for point in tables["player_valuations"].rows:
        if (
            point.get("current_club_id")
            and point["current_club_id"] == offered.get(point["player_id"])
            and key_of("player_valuations", point) not in valued
        ):
            for field in (
                "current_club_id",
                "current_club_name",
                "player_club_domestic_competition_id",
            ):
                if field in point:
                    point[field] = ""

    (out / "tables").mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        write_table(out / "tables" / f"{name}.csv.gz", table.columns, table.rows)
    (out / "tables" / AS_OF).write_text(json.dumps({"as_of": collected}), encoding="utf-8")
    _write_csv(out / "changes.csv", ["table", "key", "field", "old", "new"], changes)
    _write_csv(out / "review_clubs.csv", review.CLUB_COLUMNS, disagreeing)
    _write_csv(out / "skipped.csv", ["player_id", "field", "reason", "kept", "offered"], skipped)
    ledgers = {
        "transfer_ledger": (
            review.STATE_COLUMNS + tables["transfers"].columns,
            held.transfer_rows(),
        ),
        "position_ledger": (review.POSITION_COLUMNS, held.position_rows()),
    }
    for name, (columns, rows) in ledgers.items():
        write_table(out / "tables" / f"{name}.csv.gz", columns, rows)
    waiting_transfers, waiting_positions = held.waiting()
    for filename, columns, rows in (
        ("review_transfers.csv", ledgers["transfer_ledger"][0], waiting_transfers),
        ("review_positions.csv", review.POSITION_COLUMNS, waiting_positions),
    ):
        _write_csv(
            out / filename,
            [*columns, "decision"],
            [{**row, "decision": ""} for row in rows],
        )
    return changes


# -- Validation ---------------------------------------------------------------


def _duplicates(name: str, rows: list[dict[str, str]]) -> int:
    return len(rows) - len({key_of(name, row) for row in rows})


def validate(base: Path, release: Path, bundle: dict) -> dict[str, Any]:
    """Compare a release with its base. Any error blocks publication."""
    errors: list[str] = []
    warnings: list[str] = []
    mapping = position_groups()
    transfer_ledger = read_ledger(release / "tables", "transfer_ledger")
    position_ledger = read_ledger(release / "tables", "position_ledger")
    # The one way a row may leave a table: replaced by decision, and kept in the ledger.
    superseded = {
        key_of("transfers", row) for row in transfer_ledger if row["status"] == "superseded"
    }
    fetched = {str(pid) for pid in bundle.get("players", {})}
    today = date.today().isoformat()

    for name in KEYS:
        _, before = read_table(base, name)
        _, after = read_table(release / "tables", name)
        new_rows = {key_of(name, row): row for row in after}
        lost = sum(
            1
            for row in before
            if key_of(name, row) not in new_rows
            and not (name == "transfers" and key_of(name, row) in superseded)
        )
        if lost:
            errors.append(f"{name}: {lost} rows of the base are missing")
        if _duplicates(name, after) > _duplicates(name, before):
            errors.append(f"{name}: new duplicate keys")
        emptied: Counter = Counter()
        for row in before:
            new = new_rows.get(key_of(name, row))
            if new is None:
                continue
            allowed: set[str] = set()
            if name == "players" and new.get("current_club_id") in CLUBLESS:
                allowed = {"contract_expiration_date", "current_club_domestic_competition_id"}
            emptied.update(c for c, v in row.items() if v and not new.get(c) and c not in allowed)
        if emptied:
            errors.append(f"{name}: filled values became empty: {dict(emptied)}")
        if name == "players":
            unknown = Counter(
                new_rows[(pid,)]["sub_position"]
                for pid in fetched
                if (pid,) in new_rows
                and new_rows[(pid,)]["sub_position"] not in ("", "Missing", *mapping)
            )
            if unknown:
                errors.append(f"players: positions not in position_mapping.yaml: {dict(unknown)}")
        if name == "player_valuations":
            future = sum(1 for row in after if row["date"] > today)
            if future:
                errors.append(f"player_valuations: {future} dated in the future")

    requested = {str(pid) for pid in bundle.get("requested_players", [])}
    missing = requested - fetched
    if missing:
        warnings.append(f"{len(missing)} requested players were not returned; kept as they were")
    errors += partial(base, bundle, requested, fetched)
    warnings += below_pilot_bar(bundle, requested, fetched)
    errors += [
        f"players: record {pid} carries id {record.get('id')}"
        for pid, record in bundle.get("players", {}).items()
        if str(record.get("id")) != str(pid)
    ]
    # One corrected birth date is normal; many mean ids no longer mean the same people.
    born = {row["player_id"]: row["date_of_birth"] for row in read_table(base, "players")[1]}
    reborn = [
        row["player_id"]
        for row in read_table(release / "tables", "players")[1]
        if born.get(row["player_id"]) and row["date_of_birth"] != born[row["player_id"]]
    ]
    if len(reborn) > max(2, len(fetched) // 50):
        errors.append(f"players: {len(reborn)} birth dates changed; ids may not match")
    elif reborn:
        warnings.append(f"players: birth date changed for {', '.join(reborn)}; check them")
    named = {row["club_id"] for row in read_table(release / "tables", "clubs")[1]}
    unnamed = sum(
        1
        for row in read_table(release / "tables", "players")[1]
        if row["player_id"] in fetched
        and row["current_club_id"] not in ("", *CLUBLESS)
        and row["current_club_id"] not in named
    )
    if unnamed:
        warnings.append(f"{unnamed} players are at a club with no record; no club would show")
    pending = [row for row in position_ledger if row["status"] == "pending"]
    strange = sorted({row["to"] for row in pending if row["to"] not in mapping})
    if strange:
        errors.append(f"players: positions not in position_mapping.yaml: {strange}")
    regrouped = [row for row in pending if row["from_group"] != row["to_group"]]
    if len(regrouped) > max(10, len(fetched) // 20):
        errors.append(
            f"players: {len(regrouped)} group changes at once; upstream may have relabelled"
        )
    keepers = [r["name"] for r in regrouped if "GK" in (r["from_group"], r["to_group"])]
    if keepers:
        warnings.append(f"goalkeeper to or from outfield, check carefully: {', '.join(keepers)}")
    if pending:
        warnings.append(f"{len(pending)} position changes wait for approval; not applied")
    with (release / "review_clubs.csv").open(encoding="utf-8", newline="") as handle:
        clubs_held = len({row["player_id"] for row in csv.DictReader(handle)})
    if clubs_held:
        warnings.append(f"{clubs_held} players keep their club or latest move: the two disagreed")
    waiting = Counter(
        row["kind"]
        for row in transfer_ledger
        if row["status"] in ("pending", "gone_upstream") and row["kind"] != "club_mismatch"
    )
    if waiting:
        warnings.append(f"transfers waiting for review: {dict(waiting)}")
    if bundle.get("histories_skipped"):
        warnings.append(f"{bundle['histories_skipped']} changed players still lack their history")

    if not errors:
        sys.path.insert(0, str(REPO_ROOT / "backend"))
        from app.providers.transfermarkt import TransfermarktDatasetProvider

        try:
            TransfermarktDatasetProvider(tables_dir=release / "tables").get_players()
        except Exception as exc:  # any failure here would fail the real load
            errors.append(f"the adapter cannot read the release: {exc}")

    return {"errors": errors, "warnings": warnings}


def partial(base: Path, bundle: dict, requested: set[str], fetched: set[str]) -> list[str]:
    """Signs that a collection is incomplete even though no request failed."""
    found = []
    returned = len(requested & fetched)
    if returned < MIN_RETURNED_SHARE * len(requested):
        found.append(f"partial: {returned} of {len(requested)} requested players returned")
    _, clubs = read_table(base, "clubs")
    for comp, ids in bundle.get("comp_clubs", {}).items():
        had = sum(
            1
            for club in clubs
            if club.get("domestic_competition_id") == comp and club.get("last_season", "") >= "2025"
        )
        if len(ids) < max(1, MIN_CLUB_SHARE * had):
            found.append(f"partial: {comp} returned {len(ids)} clubs, the base has {had}")
    empty = sorted(club for club, size in bundle.get("squad_sizes", {}).items() if not size)
    if empty:
        found.append(f"partial: empty squad for clubs {', '.join(empty)}")
    return found


def below_pilot_bar(bundle: dict, requested: set[str], fetched: set[str]) -> list[str]:
    """Publishable is not the same as good enough to pass the pilot.

    `partial` blocks a release below 90% of players or 75% of the snapshot's club
    count. The pilot asks for 95% and exactly the clubs listed for the season, so
    this says when a week does not count.
    """
    found = []
    if requested and len(requested & fetched) < PILOT_RETURNED_SHARE * len(requested):
        found.append(f"pilot bar: under {PILOT_RETURNED_SHARE:.0%} of requested players returned")
    listed = yaml.safe_load(PILOT_CLUBS.read_text(encoding="utf-8"))
    season = str(bundle.get("season") or "")
    for comp, ids in bundle.get("comp_clubs", {}).items():
        expected = {str(c) for c in (listed.get("competitions") or {}).get(comp, [])}
        if not expected or str(listed.get("season")) != season:
            found.append(f"pilot bar: no expected club list for {comp} in season {season or '?'}")
            continue
        returned = {str(c) for c in ids}
        for label, odd in (
            ("is missing clubs", expected - returned),
            ("returned unlisted clubs", returned - expected),
        ):
            if odd:
                found.append(f"pilot bar: {comp} {label} {', '.join(sorted(odd))}")
    return found


def compare(base: Path, release: Path, competitions: list[str]) -> dict:
    """Before and after, player by player and per collected competition."""
    mapping = yaml.safe_load(
        (REPO_ROOT / "config" / "position_mapping.yaml").read_text(encoding="utf-8")
    )["transfermarkt"]["sub_position"]
    _, before = read_table(base, "players")
    _, after = read_table(release / "tables", "players")
    old = {row["player_id"]: row for row in before}
    both = [(old[row["player_id"]], row) for row in after if row["player_id"] in old]

    def coverage(rows: list[dict[str, str]], comp: str) -> dict:
        mine = [
            row
            for row in rows
            if row["current_club_domestic_competition_id"] == comp
            and row.get("last_season", "") >= "2025"
        ]

        def share(field: str) -> float | None:
            return round(100 * sum(1 for r in mine if r[field]) / len(mine), 1) if mine else None

        return {
            "players": len(mine),
            "with_value_pct": share("market_value_in_eur"),
            "with_contract_pct": share("contract_expiration_date"),
            "with_position_pct": share("sub_position"),
        }

    return {
        "players_added": len(after) - len(before),
        "players_changed": {
            field: sum(
                1
                for was, now in both
                if was[field] != now[field] and not _same(was[field], now[field])
            )
            for field in ("current_club_id", "market_value_in_eur", "contract_expiration_date")
        },
        "position_changes": [
            {
                "player_id": now["player_id"],
                "name": now["name"],
                "from": was["sub_position"],
                "to": now["sub_position"],
                "from_group": mapping.get(was["sub_position"]),
                "to_group": mapping.get(now["sub_position"]),
            }
            for was, now in both
            if was["sub_position"] != now["sub_position"]
        ],
        "coverage": {
            comp: {"before": coverage(before, comp), "after": coverage(after, comp)}
            for comp in competitions
        },
    }


def measure(base: Path, release: Path, bundle: dict, changes: list[dict[str, str]]) -> dict:
    """The figures the pilot has to report."""
    _, base_players = read_table(base, "players")
    _, new_players = read_table(release / "tables", "players")
    old = {row["player_id"]: row for row in base_players}
    fetched = {str(pid) for pid in bundle.get("players", {})}
    rows = [row for row in new_players if row["player_id"] in fetched]
    known = [row for row in rows if row["player_id"] in old]
    dates = [
        _day(p["marketValueDetails"]["current"].get("determined"))
        for p in bundle.get("players", {}).values()
        if ((p.get("marketValueDetails") or {}).get("current") or {}).get("value")
    ]
    moves = [
        record
        for data in bundle.get("transfers", {}).values()
        for record in completed_transfers(data)
        if _day(record["details"].get("date")) >= SINCE
    ]
    fields = (
        "date_of_birth",
        "country_of_citizenship",
        "foot",
        "height_in_cm",
        "sub_position",
        "market_value_in_eur",
        "contract_expiration_date",
        "current_club_id",
    )
    _, base_clubs = read_table(base, "clubs")
    member = {cid for ids in bundle.get("comp_clubs", {}).values() for cid in ids}
    estimate = None
    if bundle.get("requests") and rows:
        changed = len(bundle.get("mv", {})) + (bundle.get("histories_skipped") or 0)
        requests = SCOPE_CLUBS + SCOPE_PLAYERS // 100 + 60
        requests += round(2 * SCOPE_PLAYERS * changed / len(rows))
        estimate = {
            "requests": requests,
            "hours": round(requests * bundle["seconds"] / bundle["requests"] / 3600, 1),
        }
    return {
        "competitions": sorted(bundle.get("comp_clubs", {})),
        "clubs_fetched": len(bundle.get("clubs", {})),
        "competition_clubs": len(member),
        "competition_clubs_already_in_dataset": len(member & {c["club_id"] for c in base_clubs}),
        # Same id, different birth date: the sign that an id means someone else.
        "id_birth_date_mismatches": sum(
            1
            for c in changes
            if c["table"] == "players" and c["field"] == "date_of_birth" and c["old"]
        ),
        "players_fetched": len(rows),
        "players_already_in_dataset": len(known),
        "players_new": len(rows) - len(known),
        "players_with_value": len(dates),
        "values_dated_since_july_2026": sum(1 for d in dates if d >= SINCE),
        "latest_value_date": max(dates, default=None),
        "club_changes": sum(
            1 for r in known if r["current_club_id"] != old[r["player_id"]]["current_club_id"]
        ),
        "without_club_or_retired": sum(1 for r in rows if r["current_club_id"] in CLUBLESS),
        "contracts_ending_after_july_2026": sum(
            1 for r in rows if r["contract_expiration_date"] > SINCE
        ),
        "transfers_since_july_2026": dict(Counter(r["typeDetails"]["type"] for r in moves)),
        "completeness_pct": {
            f: round(100 * sum(1 for r in rows if r[f]) / len(rows), 1) if rows else None
            for f in fields
        },
        "rows_added": dict(Counter(c["table"] for c in changes if c["field"] == "(row)")),
        "values_altered": sum(1 for c in changes if c["field"] != "(row)"),
        "requests": bundle.get("requests"),
        "seconds": bundle.get("seconds"),
        "histories_skipped": bundle.get("histories_skipped"),
        "full_update_estimate": estimate,
    }


# -- Collection ---------------------------------------------------------------


def caching_transport(
    cache: Path,
    *,
    live: bool,
    max_requests: int,
    delay: float,
    inner=None,
    max_age_hours: float = CACHE_HOURS,
):
    """Answer from `cache`; go upstream only when `live`, within a budget."""
    import httpx

    class CachingTransport(httpx.AsyncBaseTransport):
        def __init__(self) -> None:
            self.sent = 0
            self.inner = inner
            #: When the oldest answer used was given: the collection is that old.
            self.oldest: str | None = None

        def used(self, fetched_at: str) -> None:
            self.oldest = min(self.oldest or fetched_at, fetched_at)

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            path = cache / f"{hashlib.sha256(url.encode()).hexdigest()}.json"
            if path.exists():
                saved = json.loads(path.read_text(encoding="utf-8"))
                age = datetime.now(UTC) - datetime.fromisoformat(saved["fetched_at"])
                if age.total_seconds() <= max_age_hours * 3600:
                    self.used(saved["fetched_at"])
                    return httpx.Response(saved["status"], content=saved["body"].encode("utf-8"))
            if not live:
                raise Refused(f"not cached and --live not given: {url}")
            if self.sent >= max_requests:
                raise Refused(f"request budget of {max_requests} exhausted")
            self.sent += 1
            await asyncio.sleep(delay)
            if self.inner is None:
                self.inner = httpx.AsyncHTTPTransport()
            response = await self.inner.handle_async_request(request)
            await response.aread()
            # Only real answers are cached; a block must never be replayed as data.
            blocked = "x-amzn-waf-action" in response.headers
            if response.status_code in (200, 404) and not blocked:
                saved = {
                    "url": url,
                    "status": response.status_code,
                    "body": response.text,
                    "fetched_at": datetime.now(UTC).isoformat(),
                }
                self.used(saved["fetched_at"])
                temporary = path.with_suffix(".tmp")
                temporary.write_text(json.dumps(saved), encoding="utf-8")
                os.replace(temporary, path)
            return response

        async def aclose(self) -> None:
            if self.inner is not None:
                await self.inner.aclose()

    cache.mkdir(parents=True, exist_ok=True)
    return CachingTransport()


async def collect(client: Any, base: Path, competitions: list[str], history_limit: int) -> dict:
    """Fetch what changed for the clubs of `competitions`.

    `client` is the library's `TfmktClient`. Any failed request propagates, so a
    partial collection is never merged.
    """
    _, base_players = read_table(base, "players")
    old = {row["player_id"]: row for row in base_players}
    comp_clubs: dict[str, list[str]] = {}
    season = None
    for comp in competitions:
        data = await client.competition_clubs(comp)
        comp_clubs[comp] = [str(c) for c in data["clubIds"]]
        season = data.get("seasonId") or season
    member = {cid for ids in comp_clubs.values() for cid in ids}

    squad_ids: set[str] = set()
    squad_sizes: dict[str, int] = {}
    for club in sorted(member):
        squad = await client.club_squad(club)
        squad_sizes[club] = len(squad.get("squad") or [])
        squad_ids.update(str(m["playerId"]) for m in squad.get("squad") or [])
    # Players the dataset still has at these clubs may have left since.
    stayed = {
        pid
        for pid, row in old.items()
        if row["current_club_id"] in member and row.get("last_season", "") >= "2025"
    }
    requested = sorted(squad_ids | stayed)
    players = await client.players(requested)

    def priority(pid: str) -> int:
        """Which players need their histories: moved, then new, then revalued."""
        row = old.get(pid)
        if row is None:
            return 1
        if str(current_assignment(players[pid]).get("clubId") or "") != row["current_club_id"]:
            return 0
        current = (players[pid].get("marketValueDetails") or {}).get("current")
        return 2 if _money(current) != row["market_value_in_eur"] else 3

    changed = sorted((p for p in players if priority(p) < 3), key=lambda p: (priority(p), p))
    chosen = changed[:history_limit]
    mv = {pid: await client.player_market_value_history(pid) for pid in chosen}
    transfers = {pid: await client.player_transfer_history(pid) for pid in chosen}

    club_ids = set(member)
    club_ids.update(str(current_assignment(p).get("clubId") or "") for p in players.values())
    for data in transfers.values():
        for record in completed_transfers(data):
            if _day(record["details"].get("date")) >= SINCE:
                club_ids.add(str(record["transferSource"].get("clubId") or ""))
                club_ids.add(str(record["transferDestination"].get("clubId") or ""))

    return {
        "fetched_at": datetime.now(UTC).isoformat(),
        "season": season,
        "attributes": await client.attributes(),
        "competitions": list((await client.competitions(competitions)).values()),
        "comp_clubs": comp_clubs,
        "clubs": await client.clubs(sorted(club_ids - {""})),
        "squad_sizes": squad_sizes,
        "requested_players": requested,
        "players": players,
        "mv": mv,
        "transfers": transfers,
        "histories_skipped": len(changed) - len(chosen),
    }


async def fetch(args: argparse.Namespace, run: Path) -> dict:
    try:
        from transfermarkt_api.tfmkt import TfmktClient
    except ImportError as exc:
        raise SystemExit(f"fetching needs transfermarkt-api==5.0.0 ({exc})") from exc

    transport = caching_transport(
        run / "cache", live=args.live, max_requests=args.max_requests, delay=args.delay
    )
    client = TfmktClient(transport=transport, max_concurrency=1, cache=None)
    started = time.monotonic()
    try:
        bundle = await collect(client, TABLES_DIR, args.competitions, args.history_limit)
    finally:
        await client.aclose()
        print(f"requests sent upstream: {transport.sent}")
    bundle["fetched_at"] = transport.oldest or bundle["fetched_at"]
    bundle["requests"] = len(list((run / "cache").glob("*.json")))
    bundle["seconds"] = round(time.monotonic() - started)
    (run / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
    return bundle


# -- Publication --------------------------------------------------------------


def build(run: Path, base: Path, bundle: dict) -> dict:
    """Merge and validate one collected bundle."""
    changes = merge(bundle, base, run)
    report = validate(base, run, bundle)
    report["base_sha256"] = versions.digest(base)
    report["pilot"] = measure(base, run, bundle, changes)
    report["compare"] = compare(base, run, sorted(bundle.get("comp_clubs", {})))
    ledger = read_ledger(run / "tables", "transfer_ledger")
    # Confirmed means added without ever needing anybody: nothing in the ledger.
    reviewed = {"|".join(key_of("transfers", row)) for row in ledger}
    with (run / "review_clubs.csv").open(encoding="utf-8", newline="") as handle:
        clubs_held = len({row["player_id"] for row in csv.DictReader(handle)})
    report["compare"]["review"] = review.summary(
        ledger,
        read_ledger(run / "tables", "position_ledger"),
        sum(
            1
            for c in changes
            if c["table"] == "transfers" and c["field"] == "(row)" and c["key"] not in reviewed
        ),
    )
    report["compare"]["review"]["clubs_held"] = clubs_held
    (run / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def publish(run: Path, tables: Path, manifest: Path) -> None:
    """Make a validated release the active version. The store is `run.parent`."""
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    if report["errors"]:
        raise SystemExit("release has validation errors; not published")
    if (run.parent / "versions" / run.name).exists():
        raise SystemExit(f"version {run.name} is already published")
    if report["base_sha256"] != versions.digest(tables):
        raise SystemExit("the tables changed since this release was merged; merge again")
    bundle = run / "bundle.json"
    collected = json.loads(bundle.read_text(encoding="utf-8")) if bundle.exists() else {}
    provenance = {
        "as_of": data_as_of(run / "tables"),
        "library": "transfermarkt-api 5.0.0",
        "competitions": sorted(collected.get("comp_clubs", {})),
        "requests": collected.get("requests"),
        "review": report["compare"].get("review"),
    }
    versions.publish(run.parent, run.name, run / "tables", tables, manifest, provenance)
    removed = versions.prune(run.parent)
    if removed:
        print(f"retention: removed the files of {', '.join(removed)}")


# -- Scheduling ---------------------------------------------------------------


@contextmanager
def exclusive(releases: Path) -> Iterator[None]:
    """One run at a time. A lock left behind by a killed process expires."""
    releases.mkdir(parents=True, exist_ok=True)
    lock = releases / ".lock"
    if lock.exists() and time.time() - lock.stat().st_mtime > STALE_LOCK_HOURS * 3600:
        print(f"::warning::removing a lock older than {STALE_LOCK_HOURS}h")
        lock.unlink(missing_ok=True)
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise SystemExit(f"another run holds {lock}: {lock.read_text()}") from None
    try:
        os.write(handle, f"pid {os.getpid()} since {datetime.now(UTC).isoformat()}".encode())
        os.close(handle)
        yield
    finally:
        lock.unlink(missing_ok=True)


def record_run(releases: Path, entry: dict) -> None:
    with (releases / "runs.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def health(
    releases: Path,
    max_age_days: float,
    now: datetime | None = None,
    tables: Path | None = None,
) -> list[str]:
    """Why somebody should be alerted. Empty means all is well."""
    log = releases / "runs.jsonl"
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    runs = [run for run in map(json.loads, lines) if run["command"] == "cycle"]
    drift = versions.mismatch(releases, tables) if tables else None
    alerts = [drift] if drift else []
    if not runs:
        return [*alerts, "no cycle has ever run"]
    if runs[-1]["outcome"] != "ok":
        alerts.append(f"the last cycle ({runs[-1]['run']}) ended {runs[-1]['outcome']}")
    good = [run for run in runs if run["outcome"] == "ok"]
    if not good:
        alerts.append("no cycle has ever succeeded")
    else:
        age = (now or datetime.now(UTC)) - datetime.fromisoformat(good[-1]["finished"])
        if age.total_seconds() > max_age_days * 86400:
            alerts.append(f"no successful cycle for {age.days} days")
    return alerts


def execute(args: argparse.Namespace, run: Path) -> int:
    if args.command == "publish":
        publish(run, TABLES_DIR, MANIFEST)
        return 0
    if args.command == "rollback":
        restored = versions.rollback(RELEASES_DIR, TABLES_DIR, MANIFEST, args.to)
        print(f"active version: {restored}")
        return 0
    if (RELEASES_DIR / "versions" / run.name).exists():
        raise SystemExit("this release is published; use a new --run name")
    run.mkdir(parents=True, exist_ok=True)
    if args.command == "cycle":
        bundle = asyncio.run(fetch(args, run))
    else:
        bundle = json.loads((run / "bundle.json").read_text(encoding="utf-8"))
    report = build(run, TABLES_DIR, bundle)
    print(json.dumps({k: report[k] for k in ("errors", "warnings", "pilot", "compare")}, indent=2))
    for error in report["errors"]:
        print(f"::error::{error}")
    return 1 if report["errors"] else 0


def show_versions() -> int:
    current = versions.active(RELEASES_DIR)
    for item in versions.available(RELEASES_DIR):
        mark = "*" if item["id"] == current else " "
        print(
            f"{mark} {item['id']}  published {item['published_at'][:19]}  "
            f"data as of {item.get('as_of') or 'original snapshot'}  parent {item['parent']}"
        )
    print(versions.mismatch(RELEASES_DIR, TABLES_DIR) or f"active: {current or 'none'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "command", choices=["cycle", "merge", "publish", "rollback", "status", "versions"]
    )
    parser.add_argument("--run", help="release name")
    parser.add_argument("--to", help="version to roll back to; default: the previous one")
    parser.add_argument("--competitions", nargs="+", default=["PO1", "FI1"])
    parser.add_argument("--live", action="store_true", help="allow requests to Transfermarkt")
    parser.add_argument("--max-requests", type=int, default=120)
    parser.add_argument("--delay", type=float, default=1.5, help="seconds between requests")
    parser.add_argument("--history-limit", type=int, default=30, help="players with full history")
    parser.add_argument("--max-age-days", type=float, default=8, help="for status")
    args = parser.parse_args(argv)

    if args.command == "status":
        alerts = health(RELEASES_DIR, args.max_age_days, tables=TABLES_DIR)
        for alert in alerts:
            print(f"::error::{alert}")
        print("ALERT" if alerts else "OK")
        return 2 if alerts else 0
    if args.command == "versions":
        return show_versions()
    if args.command == "rollback":
        args.run = args.run or args.to or "previous"
    if not args.run:
        parser.error("--run is required")

    entry = {"command": args.command, "run": args.run, "started": datetime.now(UTC).isoformat()}
    with exclusive(RELEASES_DIR):
        outcome = "failed"
        try:
            code = execute(args, RELEASES_DIR / args.run)
            outcome = "ok" if code == 0 else "invalid"
            return code
        except BaseException as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            entry |= {"finished": datetime.now(UTC).isoformat(), "outcome": outcome}
            record_run(RELEASES_DIR, entry)


if __name__ == "__main__":
    sys.exit(main())
