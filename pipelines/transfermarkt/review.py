"""What a person has to look at before it reaches the site.

Two ledgers travel with the tables, so they are versioned and rolled back with
them:

- `transfer_ledger`: a new move that looks like another version of one already
  there is held here and NOT served, so the site never shows both. A replaced
  move is kept here in full (`superseded`), never just dropped.
- `position_ledger`: a change of position is held until somebody approves it.

Decisions are read from `<run>/transfer_decisions.csv` (`decision`:
`correction`, `distinct` or `reject`) and `<run>/position_decisions.csv`
(`approve` or `reject`). Without a decision the site keeps showing what it did.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

TRANSFER_KEY = ("player_id", "transfer_date", "from_club_id", "to_club_id")
POSITION_KEY = ("player_id", "from", "to")
STATE_COLUMNS = ["status", "kind", "related", "seen_at"]
POSITION_COLUMNS = [
    "status",
    "player_id",
    "name",
    "from",
    "to",
    "from_broad",
    "to_broad",
    "from_group",
    "to_group",
    "seen_at",
]
#: What moves with a player's club.
CLUB_FIELDS = (
    "current_club_id",
    "current_club_name",
    "current_club_domestic_competition_id",
    "contract_expiration_date",
)
CLUB_COLUMNS = ["player_id", "player_name", "kept_club", "offered_club", "reason"]
#: Placeholder or missing clubs say nothing about two moves being the same one.
NO_CLUB = {"", "515", "123"}


def _key(row: dict[str, str], columns: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(row.get(column, "") for column in columns)


def _days_apart(a: str, b: str) -> int:
    try:
        return abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days)
    except ValueError:
        return 10**6


def classify(
    new: dict[str, str], existing: list[dict[str, str]], upstream: set[tuple[str, ...]]
) -> tuple[str, list[dict[str, str]]]:
    """Why a new move cannot simply be served, and the moves it collides with.

    `("", [])` means confirmed. A history is fetched whole, so an existing move
    upstream no longer lists has probably been replaced. Two moves upstream
    does list are different facts, unless they cannot both be true.
    """
    replaced, duplicate = [], []
    for old in existing:
        same_day = old["transfer_date"] == new["transfer_date"]
        apart = _days_apart(old["transfer_date"], new["transfer_date"])
        same_from = old["from_club_id"] == new["from_club_id"]
        same_to = old["to_club_id"] == new["to_club_id"]
        if _key(old, TRANSFER_KEY) not in upstream:
            shared = {old["from_club_id"], old["to_club_id"]} & {
                new["from_club_id"],
                new["to_club_id"],
            }
            if same_day or (shared - NO_CLUB and apart <= 366):
                replaced.append(old)
        elif same_day:
            # A to B then B to C, or a loan and its return, are both real.
            chain = (
                old["to_club_id"] == new["from_club_id"] or new["to_club_id"] == old["from_club_id"]
            )
            if not chain and (same_from or same_to):
                duplicate.append(old)
        elif same_from and same_to and apart <= 7:
            duplicate.append(old)
    if replaced:
        return "suspected_correction", replaced
    if duplicate:
        return "possible_duplicate", duplicate
    return "", []


def read_decisions(path: Path, columns: tuple[str, ...], allowed: set[str]) -> dict:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = [row for row in csv.DictReader(handle) if (row.get("decision") or "").strip()]
    decisions = {_key(row, columns): row["decision"].strip().lower() for row in rows}
    wrong = set(decisions.values()) - allowed
    if wrong:
        raise SystemExit(f"{path.name}: unknown decision {sorted(wrong)}; use {sorted(allowed)}")
    return decisions


def _known(decisions: dict, ledger: dict, filename: str) -> None:
    """A mistyped key must not pass for a decision that was taken."""
    unknown = [key for key in decisions if key not in ledger]
    if unknown:
        raise SystemExit(f"{filename}: nothing is waiting under {unknown}")


def _ends_at(moves: list[dict[str, str]]) -> set[str]:
    """Where the latest day of a history leaves the player."""
    if not moves:
        return set()
    latest = max(row["transfer_date"] for row in moves)
    day = [row for row in moves if row["transfer_date"] == latest]
    arrivals = {row["to_club_id"] for row in day}
    # A to B then B to C ends at C; a loan and its return on one day could be either.
    return arrivals - {row["from_club_id"] for row in day} or arrivals


class Review:
    def __init__(
        self,
        transfer_ledger: list[dict[str, str]],
        position_ledger: list[dict[str, str]],
        run: Path,
        seen_at: str,
    ) -> None:
        # A move held only because the club disagreed is judged again every time.
        self.transfers = {
            _key(row, TRANSFER_KEY): dict(row)
            for row in transfer_ledger
            if not (row["status"] == "pending" and row["kind"] == "club_mismatch")
        }
        self.positions = {_key(row, POSITION_KEY): dict(row) for row in position_ledger}
        self.transfer_decisions = read_decisions(
            run / "transfer_decisions.csv", TRANSFER_KEY, {"correction", "distinct", "reject"}
        )
        self.position_decisions = read_decisions(
            run / "position_decisions.csv", POSITION_KEY, {"approve", "reject"}
        )
        self.seen_at = seen_at

    # -- Positions -------------------------------------------------------------

    def hold_position(
        self, row: dict[str, str], old: dict[str, str], groups: dict[str, str]
    ) -> None:
        """Blank a changed position (the known one then stays) until approved."""
        was, now = old.get("sub_position", ""), row["sub_position"]
        pid = row["player_id"]
        # A change upstream has since taken back is no longer waiting for anyone.
        for key in [k for k, e in self.positions.items() if now and k[0] == pid and k[2] != now]:
            if self.positions[key]["status"] == "pending":
                del self.positions[key]
        if was in ("", "Missing") or now == was or not now:
            return
        if now != "Missing":
            key = (pid, was, now)
            entry = self.positions.get(key)
            if entry is None or entry["status"] == "approved":
                self.positions[key] = {
                    "status": "pending",
                    "player_id": pid,
                    "name": row.get("name", ""),
                    "from": was,
                    "to": now,
                    "from_broad": old.get("position", ""),
                    "to_broad": row.get("position", ""),
                    "from_group": groups.get(was, ""),
                    "to_group": groups.get(now, ""),
                    "seen_at": self.seen_at,
                }
        row["sub_position"] = row["position"] = ""

    def apply_positions(self, table) -> None:
        _known(self.position_decisions, self.positions, "position_decisions.csv")
        for key, entry in self.positions.items():
            decision = self.position_decisions.get(key)
            if entry["status"] != "pending" or not decision:
                continue
            row = table.index.get((entry["player_id"],))
            if decision == "approve" and row and row["sub_position"] == entry["from"]:
                table.upsert(
                    {
                        "player_id": entry["player_id"],
                        "sub_position": entry["to"],
                        "position": entry["to_broad"],
                    }
                )
            entry["status"] = "approved" if decision == "approve" else "rejected"

    # -- Transfers -------------------------------------------------------------

    def holds(self, key: tuple[str, ...], served: dict) -> bool:
        """Whether an upstream move must stay out of the served table."""
        entry = self.transfers.get(key)
        if entry is None:
            return False
        if entry["status"] in ("pending", "rejected"):
            return True
        if entry["status"] == "superseded" and key not in served:
            if entry["kind"] == "superseded_listed":
                return True  # upstream listed it when it was replaced; decided
            # Upstream brought back a move that had been replaced: ask again.
            entry.update(status="pending", kind="returned", related="")
            return True
        if entry["status"] in ("gone_upstream", "withdrawn"):
            del self.transfers[key]
        return False

    def apply_transfers(self, table, had: int, upstream: set, day: str) -> None:
        """Hold doubtful additions, note vanished moves, apply decisions."""
        existing, added = table.rows[:had], table.rows[had:]
        by_player: dict[str, list[dict[str, str]]] = {}
        for row in existing:
            by_player.setdefault(row["player_id"], []).append(row)

        hidden: set[tuple[str, ...]] = set()
        linked: set[tuple[str, ...]] = set()
        for new in added:
            kind, others = classify(new, by_player.get(new["player_id"], []), upstream)
            if not kind:
                continue
            key = _key(new, TRANSFER_KEY)
            hidden.add(key)
            linked.update(_key(old, TRANSFER_KEY) for old in others)
            self.transfers[key] = {
                **new,
                "status": "pending",
                "kind": kind,
                "related": ";".join("|".join(_key(o, TRANSFER_KEY)[1:]) for o in others),
                "seen_at": self.seen_at,
            }
        # Never announced to the site, so not a change.
        table.changes[:] = [
            c
            for c in table.changes
            if not (c["table"] == "transfers" and tuple(c["key"].split("|")) in hidden)
        ]

        fetched = {key[0] for key in upstream}
        for key, entry in self.transfers.items():
            if entry["status"] != "pending":
                continue
            if key[0] in fetched and key not in upstream:
                entry["status"] = "withdrawn"  # upstream took it back; never served
            else:
                linked.update((key[0], *o.split("|")) for o in entry["related"].split(";") if o)
        for old in existing:
            key = _key(old, TRANSFER_KEY)
            if (
                old["player_id"] in fetched
                and old["transfer_date"][:10] <= day
                and key not in upstream
                and key not in linked
                and key not in self.transfers
            ):
                self.transfers[key] = {
                    **old,
                    "status": "gone_upstream",
                    "kind": "gone_upstream",
                    "related": "",
                    "seen_at": self.seen_at,
                }

        _known(self.transfer_decisions, self.transfers, "transfer_decisions.csv")
        rows = list(table.rows)
        for key, entry in list(self.transfers.items()):
            decision = self.transfer_decisions.get(key)
            if entry["status"] != "pending" or not decision:
                continue
            if decision == "reject":
                entry["status"] = "rejected"
                hidden.add(key)
                continue
            entry["status"] = "corrected" if decision == "correction" else "distinct"
            hidden.discard(key)
            if key not in {_key(row, TRANSFER_KEY) for row in rows}:
                rows.append({column: entry.get(column, "") for column in table.columns})
                table._log(key, "(row)", "", "added")
            if decision != "correction":
                continue
            replaced = {
                (entry["player_id"], *other.split("|"))
                for other in entry["related"].split(";")
                if other
            }
            for old in existing:
                old_key = _key(old, TRANSFER_KEY)
                if old_key in replaced:
                    self.transfers[old_key] = {
                        **old,
                        "status": "superseded",
                        "kind": "superseded_listed" if old_key in upstream else "superseded",
                        "related": "|".join(key[1:]),
                        "seen_at": self.seen_at,
                    }
                    hidden.add(old_key)
                    table._log(old_key, "(superseded)", "served", "kept in the ledger")
        table.rows = [row for row in rows if _key(row, TRANSFER_KEY) not in hidden]
        table.index = {_key(row, TRANSFER_KEY): row for row in table.rows}

    # -- Club and history ------------------------------------------------------

    def agree(
        self, players, transfers, known: dict, before: set, fetched: list[str], day: str
    ) -> list[dict[str, str]]:
        """Never publish a club that the served history contradicts, or the reverse.

        Only what this run would change is held back: where the base already
        disagrees with itself, it stays as it was. No movement is made up.
        """
        history: dict[str, list[dict[str, str]]] = {}
        for row in transfers.rows:
            if row["transfer_date"][:10] <= day:
                history.setdefault(row["player_id"], []).append(row)
        held: list[dict[str, str]] = []
        hidden: set[tuple[str, ...]] = set()

        for pid in fetched:
            row = players.index.get((pid,))
            if row is None:
                continue
            old = known.get(pid)
            mine = history.get(pid, [])

            def note(kept: str, offered: str, reason: str, row=row, pid=pid) -> None:
                held.append(
                    {
                        "player_id": pid,
                        "player_name": row.get("name", ""),
                        "kept_club": kept,
                        "offered_club": offered,
                        "reason": reason,
                    }
                )

            offered = row["current_club_id"]
            if old and offered != old["current_club_id"] and offered not in _ends_at(mine):
                for field in CLUB_FIELDS:
                    if field in row:
                        row[field] = old.get(field, "")
                players.changes[:] = [
                    c
                    for c in players.changes
                    if not (
                        c["table"] == "players" and c["key"] == pid and c["field"] in CLUB_FIELDS
                    )
                ]
                note(old["current_club_id"], offered, "no movement in the history leads there")

            # A new latest move to somewhere the record does not show.
            while mine and row["current_club_id"] not in _ends_at(mine):
                latest = max(r["transfer_date"] for r in mine)
                fresh = [
                    r
                    for r in mine
                    if r["transfer_date"] == latest
                    and _key(r, TRANSFER_KEY) not in before
                    and self.transfers.get(_key(r, TRANSFER_KEY), {}).get("status")
                    not in ("corrected", "distinct")
                ]
                if not fresh:
                    break
                for move in fresh:
                    key = _key(move, TRANSFER_KEY)
                    hidden.add(key)
                    mine.remove(move)
                    self.transfers[key] = {
                        **move,
                        "status": "pending",
                        "kind": "club_mismatch",
                        "related": "",
                        "seen_at": self.seen_at,
                    }
                    note(row["current_club_id"], move["to_club_id"], "move ahead of the record")

        if hidden:
            transfers.rows = [r for r in transfers.rows if _key(r, TRANSFER_KEY) not in hidden]
            transfers.index = {_key(r, TRANSFER_KEY): r for r in transfers.rows}
            transfers.changes[:] = [
                c
                for c in transfers.changes
                if not (c["table"] == "transfers" and tuple(c["key"].split("|")) in hidden)
            ]
        return held

    # -- What to write ---------------------------------------------------------

    def transfer_rows(self) -> list[dict[str, str]]:
        return [self.transfers[key] for key in sorted(self.transfers)]

    def position_rows(self) -> list[dict[str, str]]:
        return [self.positions[key] for key in sorted(self.positions)]

    def waiting(self) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
        """Rows for `review_transfers.csv` and `review_positions.csv`."""
        return (
            [
                r
                for r in self.transfer_rows()
                if r["status"] in ("pending", "gone_upstream") and r["kind"] != "club_mismatch"
            ],
            [r for r in self.position_rows() if r["status"] == "pending"],
        )


def summary(transfer_ledger: list[dict], position_ledger: list[dict], confirmed: int) -> dict:
    """The four kinds of transfer a reader has to tell apart, and positions."""
    status = [(row["status"], row["kind"]) for row in transfer_ledger]
    return {
        "transfers": {
            "confirmed_added": confirmed,
            "corrected": sum(1 for s, _ in status if s == "corrected"),
            "possible_duplicate": status.count(("pending", "possible_duplicate")),
            "pending_review": sum(
                1
                for s, k in status
                if s == "gone_upstream" or (s == "pending" and k != "possible_duplicate")
            ),
            "superseded_in_audit": sum(1 for s, _ in status if s == "superseded"),
            "rejected": sum(1 for s, _ in status if s == "rejected"),
        },
        "clubs_held": 0,
        "positions": {
            state: sum(1 for row in position_ledger if row["status"] == state)
            for state in ("pending", "approved", "rejected")
        },
    }
