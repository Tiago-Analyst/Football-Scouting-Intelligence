"""Shortlist endpoints.

Every route here requires an account and operates only on what that account
owns. `VerifiedUser` supplies the identity; the service layer scopes every query
to it, so there is no route that can read a shortlist by id alone.

Two things the spec is specific about (sections 16 and 26) are enforced here
rather than left to the UI:

- **A comparison holds at most five players.** Beyond that the table stops
  being readable, which was the reason to compare instead of listing.
- **The CSV export covers the requester's own selection and nothing else.**
  It carries the columns already visible on screen plus the note its owner
  wrote. It does not carry the underlying per-metric statistics, and there is
  no endpoint that exports the player database.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from app.analytics.percentiles import PercentileScope
from app.api.deps import SessionDep
from app.api.v1.auth import VerifiedUser
from app.api.v1.players import (
    PROFILE_METRICS,
    ranked_context,
    read_profile,
    to_metric,
    to_sample,
    to_score,
    to_summary,
)
from app.core.errors import NotFoundError
from app.models.shortlists import STATUS_LABELS, ShortlistStatus
from app.schemas.api import (
    ComparedPlayer,
    ComparisonResponse,
    Message,
    ShortlistDetail,
    ShortlistEntryOut,
    ShortlistOut,
)
from app.services import shortlist_service as svc
from app.services.analytics_service import AnalyticsView, get_analytics_view

router = APIRouter(prefix="/api/v1/shortlists", tags=["shortlists"])

#: Shown against an entry whose player is no longer in the analytical view.
UNRESOLVED_REASON = (
    "This player is not in the current data. They may belong to a competition or "
    "season that is no longer loaded."
)

#: Attached to a comparison whose players are not all ranked against the same
#: population, so the columns cannot simply be read across.
MIXED_POSITION_CAVEAT = (
    "These players are compared against different populations, because percentiles "
    "are calculated within a position group. Percentile columns are not directly "
    "comparable across players in different positions."
)
MIXED_COMPETITION_CAVEAT = (
    "These players play in different competitions. Percentiles are calculated within "
    "each competition and are not adjusted for differences in competition strength."
)

#: The same two warnings as message codes, so the interface can say them in the
#: reader's language. The prose above stays for any client already reading it.
_CAVEAT_CODES = {
    "comparison_caveat_mixed_position": MIXED_POSITION_CAVEAT,
    "comparison_caveat_mixed_competition": MIXED_COMPETITION_CAVEAT,
}


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------


class CreateShortlistRequest(BaseModel):
    name: str = Field(max_length=svc.MAX_NAME_LENGTH)
    description: str | None = Field(default=None, max_length=svc.MAX_DESCRIPTION_LENGTH)


class UpdateShortlistRequest(BaseModel):
    name: str | None = Field(default=None, max_length=svc.MAX_NAME_LENGTH)
    description: str | None = Field(default=None, max_length=svc.MAX_DESCRIPTION_LENGTH)
    #: Distinguishes "leave the description alone" from "remove it". Omitting a
    #: field and setting it to null are the same JSON, so the intent needs a flag.
    clear_description: bool = False


class AddEntryRequest(BaseModel):
    player_id: str = Field(max_length=128)
    note: str | None = Field(default=None, max_length=svc.MAX_NOTE_LENGTH)


class NoteRequest(BaseModel):
    note: str | None = Field(default=None, max_length=svc.MAX_NOTE_LENGTH)


class AssessmentRequest(BaseModel):
    """What the owner has decided about a saved player.

    A replacement, not a patch. The form that sends this shows all four fields
    at once, so a field left out means the person emptied it; merging would
    make a cleared box impossible to express.
    """

    status: str
    note: str | None = Field(default=None, max_length=svc.MAX_NOTE_LENGTH)
    pros: str | None = Field(default=None, max_length=svc.MAX_ASSESSMENT_LENGTH)
    concerns: str | None = Field(default=None, max_length=svc.MAX_ASSESSMENT_LENGTH)


# ---------------------------------------------------------------------------
# Conversion
# ---------------------------------------------------------------------------


def to_shortlist(summary: svc.ShortlistSummary) -> ShortlistOut:
    return ShortlistOut(
        shortlist_id=summary.shortlist_id,
        name=summary.name,
        description=summary.description,
        entry_count=summary.entry_count,
        created_at=summary.created_at,
        updated_at=summary.updated_at,
    )


def to_entry(entry: svc.ShortlistEntry, view: AnalyticsView) -> ShortlistEntryOut:
    record = view.get(entry.player_key)
    status = ShortlistStatus(entry.status)
    return ShortlistEntryOut(
        player_key=entry.player_key,
        player=to_summary(record, view) if record else None,
        saved_as=entry.player_name,
        status=status.value,
        status_label=STATUS_LABELS[status],
        note=entry.note,
        pros=entry.pros,
        concerns=entry.concerns,
        last_reviewed_at=entry.last_reviewed_at,
        added_at=entry.added_at,
        unavailable_reason=None if record else UNRESOLVED_REASON,
    )


# ---------------------------------------------------------------------------
# Shortlists
# ---------------------------------------------------------------------------


@router.get("", response_model=list[ShortlistOut])
def list_shortlists(user: VerifiedUser, db: SessionDep) -> list[ShortlistOut]:
    """Your shortlists, most recently changed first."""
    return [to_shortlist(s) for s in svc.list_shortlists(db, user_id=user.user_id)]


@router.post("", response_model=ShortlistOut, status_code=status.HTTP_201_CREATED)
def create_shortlist(
    request: CreateShortlistRequest, user: VerifiedUser, db: SessionDep
) -> ShortlistOut:
    shortlist = svc.create_shortlist(
        db, user_id=user.user_id, name=request.name, description=request.description
    )
    db.commit()
    return ShortlistOut(
        shortlist_id=shortlist.shortlist_id,
        name=shortlist.name,
        description=shortlist.description,
        entry_count=0,
        created_at=shortlist.created_at,
        updated_at=shortlist.updated_at,
    )


@router.get("/{shortlist_id}", response_model=ShortlistDetail)
def get_shortlist(shortlist_id: int, user: VerifiedUser, db: SessionDep) -> ShortlistDetail:
    """One shortlist with its players resolved against the current data."""
    shortlist = svc.get_shortlist(db, user_id=user.user_id, shortlist_id=shortlist_id)
    entries = svc.list_entries(db, shortlist_id=shortlist_id)
    view = get_analytics_view()

    return ShortlistDetail(
        shortlist_id=shortlist.shortlist_id,
        name=shortlist.name,
        description=shortlist.description,
        entry_count=len(entries),
        created_at=shortlist.created_at,
        updated_at=shortlist.updated_at,
        entries=[to_entry(e, view) for e in entries],
    )


@router.patch("/{shortlist_id}", response_model=ShortlistOut)
def update_shortlist(
    shortlist_id: int, request: UpdateShortlistRequest, user: VerifiedUser, db: SessionDep
) -> ShortlistOut:
    shortlist = svc.update_shortlist(
        db,
        user_id=user.user_id,
        shortlist_id=shortlist_id,
        name=request.name,
        description=request.description,
        clear_description=request.clear_description,
    )
    entries = svc.list_entries(db, shortlist_id=shortlist_id)
    db.commit()
    return ShortlistOut(
        shortlist_id=shortlist.shortlist_id,
        name=shortlist.name,
        description=shortlist.description,
        entry_count=len(entries),
        created_at=shortlist.created_at,
        updated_at=shortlist.updated_at,
    )


@router.delete("/{shortlist_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_shortlist(shortlist_id: int, user: VerifiedUser, db: SessionDep) -> Response:
    svc.delete_shortlist(db, user_id=user.user_id, shortlist_id=shortlist_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Entries
# ---------------------------------------------------------------------------


@router.post(
    "/{shortlist_id}/entries",
    response_model=ShortlistEntryOut,
    status_code=status.HTTP_201_CREATED,
)
def add_entry(
    shortlist_id: int, request: AddEntryRequest, user: VerifiedUser, db: SessionDep
) -> ShortlistEntryOut:
    """Save a player. Saving one that is already saved is not an error."""
    view = get_analytics_view()
    record = view.get(request.player_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Player not found")

    entry = svc.add_entry(
        db,
        user_id=user.user_id,
        shortlist_id=shortlist_id,
        player_key=request.player_id,
        # Captured now so the entry can still name them if the key stops
        # resolving later.
        player_name=record.full_name,
        note=request.note,
    )
    db.commit()
    return to_entry(entry, view)


@router.put("/{shortlist_id}/entries/{player_id}/note", response_model=ShortlistEntryOut)
def set_note(
    shortlist_id: int, player_id: str, request: NoteRequest, user: VerifiedUser, db: SessionDep
) -> ShortlistEntryOut:
    """Write, replace or clear your note on a saved player."""
    entry = svc.set_note(
        db,
        user_id=user.user_id,
        shortlist_id=shortlist_id,
        player_key=player_id,
        note=request.note,
    )
    db.commit()
    return to_entry(entry, get_analytics_view())


@router.put("/{shortlist_id}/entries/{player_id}/assessment", response_model=ShortlistEntryOut)
def set_assessment(
    shortlist_id: int,
    player_id: str,
    request: AssessmentRequest,
    user: VerifiedUser,
    db: SessionDep,
) -> ShortlistEntryOut:
    """Record where a player has got to, and the case for and against.

    Stamps the review date every time, including when nothing changed: looking
    at a player again and concluding the same thing is a review, and on a list
    of forty players it is the fact most worth showing.

    None of this reaches the analytics. A player marked Rejected still ranks
    wherever the numbers put them.
    """
    entry = svc.set_assessment(
        db,
        user_id=user.user_id,
        shortlist_id=shortlist_id,
        player_key=player_id,
        status=request.status,
        note=request.note,
        pros=request.pros,
        concerns=request.concerns,
    )
    db.commit()
    return to_entry(entry, get_analytics_view())


@router.delete("/{shortlist_id}/entries/{player_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_entry(shortlist_id: int, player_id: str, user: VerifiedUser, db: SessionDep) -> Response:
    removed = svc.remove_entry(
        db, user_id=user.user_id, shortlist_id=shortlist_id, player_key=player_id
    )
    db.commit()
    if not removed:
        raise NotFoundError("That player is not on this shortlist.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


@router.get("/{shortlist_id}/compare", response_model=ComparisonResponse)
def compare(
    shortlist_id: int,
    user: VerifiedUser,
    db: SessionDep,
    players: Annotated[list[str] | None, Query(alias="player")] = None,
    scope: str = Query(default="competition"),
) -> ComparisonResponse:
    """Compare up to five saved players side by side.

    `scope` picks the population the percentiles are measured against. It is
    the same engine and the same call the profile makes - one argument, no
    second percentile path - and it is what answers the warning this response
    already carries: ranked within each player's own competition the columns
    cannot be read across, and ranked across every loaded competition they can.
    Neither adjusts for league strength; nothing here does.

    Only players on this shortlist can be compared through it, so the endpoint
    cannot be used to assemble an arbitrary multi-player extract.
    """
    try:
        percentile_scope = PercentileScope(scope)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Unknown comparison scope") from exc

    svc.get_shortlist(db, user_id=user.user_id, shortlist_id=shortlist_id)
    entries = {e.player_key: e for e in svc.list_entries(db, shortlist_id=shortlist_id)}

    selected = players or list(entries)[: svc.MAX_COMPARE]
    if not selected:
        raise HTTPException(status_code=422, detail="Choose at least one player to compare.")
    if len(selected) > svc.MAX_COMPARE:
        raise HTTPException(
            status_code=422,
            detail=f"Compare at most {svc.MAX_COMPARE} players at a time.",
        )

    unknown = [key for key in selected if key not in entries]
    if unknown:
        raise HTTPException(status_code=404, detail="Those players are not on this shortlist.")

    view = get_analytics_view()
    columns: list[ComparedPlayer] = []
    context = None

    for key in selected:
        record = view.get(key)
        if record is None:
            # An unresolvable player has no numbers to compare. Skipped here and
            # still visible on the shortlist itself, where the gap is explained.
            continue

        ranked = view.rank(key, PROFILE_METRICS, scope=percentile_scope)
        metrics = [to_metric(ranked[m]) for m in PROFILE_METRICS if m in ranked]
        metrics = [m for m in metrics if m.value is not None]
        if context is None:
            # The population of a metric that was actually ranked, not of
            # whichever metric comes first in the list. The profile learned
            # this and this endpoint did not: on 6 November 2026 production
            # showed one goalkeeper against "Population: 53" on his profile
            # and "Population: 0" here, with identical percentiles either
            # side. One rule, one place.
            context = ranked_context(ranked, view)

        fit = view.role_fit(key)
        definitions = view.intelligence.definitions if view.intelligence else None
        column_scores = [
            to_score(s, record.stats, definitions)
            for s in view.scores(key, scope=percentile_scope).values()
        ]
        entry = entries[key]
        entry_status = ShortlistStatus(entry.status)
        columns.append(
            ComparedPlayer(
                player=to_summary(record, view),
                sample=to_sample(record, view),
                status=entry_status.value,
                status_label=STATUS_LABELS[entry_status],
                note=entry.note,
                pros=entry.pros,
                concerns=entry.concerns,
                metrics=metrics,
                scores=column_scores,
                role=to_score(fit.best) if fit and fit.best else None,
                interpretation=read_profile(
                    best_role=to_score(fit.best) if fit and fit.best else None,
                    alternatives=[a.label for a in fit.alternatives[:3]] if fit else [],
                    alternative_keys=[a.key for a in fit.alternatives[:3]] if fit else [],
                    scores=column_scores,
                    metrics=metrics,
                    sample=to_sample(record, view),
                    position_label=record.position_group.value if record.position_group else None,
                ),
            )
        )

    if not columns:
        raise HTTPException(
            status_code=404, detail="None of those players are in the current data."
        )

    return ComparisonResponse(
        context=context,
        players=columns,
        caveat=_comparison_caveat(columns, percentile_scope),
        caveat_messages=_comparison_caveat_messages(columns, percentile_scope),
    )


def _comparison_caveat_codes(columns: list[ComparedPlayer], scope: PercentileScope) -> list[str]:
    """Which warnings apply, as message codes, in the order they are read.

    Percentiles are computed within a position group and a competition. Putting
    two such columns beside each other invites reading across them, and section
    25 forbids leaving that unqualified.
    """
    positions = {c.player.position_group for c in columns}
    competitions = {c.player.competition for c in columns}
    codes = []
    if len(positions) > 1:
        codes.append("comparison_caveat_mixed_position")
    # Only while each column is ranked inside its own competition. Asked for
    # global percentiles they share one population, and repeating the warning
    # would be a false one - which is worse than none, because it trains a
    # reader to scroll past the warnings that are true.
    if len(competitions) > 1 and scope is PercentileScope.COMPETITION:
        codes.append("comparison_caveat_mixed_competition")
    return codes


def _comparison_caveat_messages(
    columns: list[ComparedPlayer], scope: PercentileScope
) -> list[Message]:
    """The same warnings as `Message`s, in the same order as the prose.

    Written with literal codes rather than a comprehension over the list above:
    `test_message_placeholders` reads the `Message(` call sites with `ast`, and
    a code taken from a variable is a call site it cannot check.
    """
    codes = _comparison_caveat_codes(columns, scope)
    messages: list[Message] = []
    if "comparison_caveat_mixed_position" in codes:
        messages.append(Message(code="comparison_caveat_mixed_position"))
    if "comparison_caveat_mixed_competition" in codes:
        messages.append(Message(code="comparison_caveat_mixed_competition"))
    return messages


def _comparison_caveat(columns: list[ComparedPlayer], scope: PercentileScope) -> str | None:
    """Say so when the columns are not measured against the same population."""
    codes = _comparison_caveat_codes(columns, scope)
    return " ".join(_CAVEAT_CODES[code] for code in codes) if codes else None


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

#: Exactly the columns a shortlist already shows, plus the owner's own
#: assessment. Deliberately no per-metric statistics: this is a record of one
#: person's selection, not an extract of the underlying data (spec section 26).
#:
#: `status` is the owner's workflow state and `data_status` is whether the
#: player still resolves in the current data. The second used to be called
#: `status`, which was unambiguous only while there was one kind of status to
#: report; two columns a spreadsheet cannot tell apart is worse than a rename.
EXPORT_COLUMNS = [
    "player_name",
    "age",
    "position_group",
    "club",
    "competition",
    "nationality",
    "minutes",
    "sample_band",
    "market_value_eur",
    "contract_expires",
    "best_role",
    "best_role_score",
    "status",
    "note",
    "pros",
    "concerns",
    "last_reviewed",
    "added_at",
    "data_status",
]


#: A spreadsheet reads a cell that starts with one of these as a formula. A tab
#: or carriage return is on the list because Excel strips it before deciding.
_FORMULA_LEADERS = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str) and value.startswith(_FORMULA_LEADERS):
        # Text only: a note typed as `=HYPERLINK(...)` would run when the file is
        # opened. The apostrophe is what Excel, LibreOffice and Sheets all treat
        # as "this is text" and then hide. Numbers never reach this branch, so a
        # negative figure is not touched.
        return "'" + value
    if isinstance(value, float):
        return f"{value:.1f}"
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


@router.get("/{shortlist_id}/export.csv")
def export_csv(shortlist_id: int, user: VerifiedUser, db: SessionDep) -> Response:
    """Download this shortlist as CSV.

    Scoped to one shortlist owned by the requester. Unresolvable entries are
    included, marked as such, rather than silently omitted — an export that
    quietly drops rows misrepresents what the person saved.
    """
    shortlist = svc.get_shortlist(db, user_id=user.user_id, shortlist_id=shortlist_id)
    entries = svc.list_entries(db, shortlist_id=shortlist_id)
    view = get_analytics_view()

    buffer = io.StringIO()
    # QUOTE_ALL so a note containing a comma, a quote or a newline cannot shift
    # the columns of the row it is on.
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow(EXPORT_COLUMNS)

    for entry in entries:
        record = view.get(entry.player_key)
        owner = _assessment_cells(entry)
        if record is None:
            # Everything the provider would have supplied is blank; what the
            # owner wrote is theirs and survives the player going missing.
            blanks = len(EXPORT_COLUMNS) - 2 - len(owner) - 1
            writer.writerow(
                [
                    _cell(entry.player_name or entry.player_key),
                    *[""] * blanks,
                    *owner,
                    _cell(entry.added_at),
                    "not in current data",
                ]
            )
            continue

        summary = to_summary(record, view)
        writer.writerow(
            [
                _cell(summary.name),
                _cell(summary.age),
                _cell(summary.position_group),
                _cell(summary.club),
                _cell(summary.competition),
                _cell(summary.nationality),
                _cell(summary.minutes),
                _cell(summary.sample_band),
                _cell(summary.market_value_eur),
                _cell(summary.contract_expires),
                _cell(summary.best_role),
                _cell(summary.best_role_score),
                *owner,
                _cell(entry.added_at),
                "ok",
            ]
        )

    filename = _safe_filename(shortlist.name)
    # A BYTE ORDER MARK, FOR THE PROGRAM THIS FILE IS ACTUALLY OPENED IN.
    #
    # The bytes were already correct UTF-8 and the header already said so.
    # Excel on Windows ignores both for a .csv opened by double-click: with no
    # BOM it falls back to the system code page, so "Fernández" arrives as
    # "FernÃ¡ndez". Measured on the live export, 6 November 2026 - every
    # accented surname in a Colombian, Argentine or Portuguese shortlist,
    # which is most of them.
    #
    # The BOM is what tells Excel to read UTF-8. `utf-8-sig` encodes it, and
    # csv, pandas and R all strip it on the way in, so nothing else changes.
    return Response(
        content=buffer.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _assessment_cells(entry: svc.ShortlistEntry) -> list[str]:
    """The owner's own columns, in export order.

    Built in one place so the resolvable and unresolvable rows cannot disagree
    about how many cells they are writing - which is the shape of bug that
    shifts every later column by one and is invisible until someone sorts the
    spreadsheet.
    """
    return [
        _cell(STATUS_LABELS[ShortlistStatus(entry.status)]),
        _cell(entry.note),
        _cell(entry.pros),
        _cell(entry.concerns),
        _cell(entry.last_reviewed_at),
    ]


def _safe_filename(name: str) -> str:
    """A filename that cannot break out of the Content-Disposition header.

    User-controlled text goes into a response header here. Anything but plain
    characters is replaced, so a name containing a quote, a newline or a
    semicolon cannot inject header directives.
    """
    cleaned = "".join(ch if ch.isalnum() or ch in {" ", "-", "_"} else "-" for ch in name)
    collapsed = "-".join(cleaned.split()) or "shortlist"
    return f"{collapsed[:60]}.csv"
