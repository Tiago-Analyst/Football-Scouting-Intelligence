"""Assembles the analytical view the API serves.

Everything the website shows — percentiles, intelligence scores, role fit,
similarity — is derived from the same population, so it is built once and held
in memory rather than recomputed per request (spec section 27).

The cost of building it is real: roughly 1,700 players, each with 43 derived
metrics, ranked against position-scoped distributions and scored against up to
four roles. Doing that inside a request handler would make every page load
proportional to the size of the database.

**It reads PostgreSQL, in every mode.** It used to call the providers directly,
which meant the loader wrote tables nothing read: the loader's refusal to commit
a failing load - "corrupted data is never published" - guarded a database no
reader consulted, and a provider call sat inside the serving process. Demo mode
is no different now; the demo load writes the mock provider's output to the
database, and the site serves that.

A consequence worth stating: **the API needs a load to have happened.** An empty
database is reported as empty rather than rendered as a working but deserted
site.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from functools import lru_cache

from app.analytics.contracts import reference_date
from app.analytics.intelligence import IntelligenceScore, IntelligenceScoreEngine
from app.analytics.metrics import DerivedMetric, DerivedMetrics, compute_derived
from app.analytics.percentiles import (
    PercentileEngine,
    PercentileResult,
    PercentileScope,
    PlayerMetrics,
)
from app.analytics.position_inference import InferredPosition, default_inferrer
from app.analytics.roles import RoleEngine, RoleFit, normalise_fits
from app.analytics.sample import SampleBand, classify_minutes
from app.analytics.similarity import (
    MINIMUM_SIMILARITY,
    SimilarityCandidate,
    SimilarityEngine,
    SimilarityFilters,
    SimilarityResult,
)
from app.core.config import AppMode, Settings, get_settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.repositories.analytics_repository import (
    UniverseFingerprint,
    fingerprint,
    load_universe,
)
from app.schemas.canonical import PlayerSeasonStats, PositionGroup, PreferredFoot

log = get_logger(__name__)

#: Kept as a name so callers read `reference_date()` rather than `date.today()`
#: scattered about, and so a test can pass its own date instead.
#:
#: This was a fixed 1 January 2027, chosen so the demo universe produced stable
#: ages. Against real data it put 28% of players at an age they had not reached.


@dataclass(frozen=True)
class PlayerRecord:
    """Everything the API knows about one player-season."""

    player_key: str
    full_name: str
    position_group: PositionGroup
    raw_position: str | None
    #: -- Performance context -------------------------------------------------
    #: The competition, the season and every metric below belong together and
    #: describe football that has been played. See `LoadedPlayer`.
    competition_id: str
    competition_name: str
    competition_country: str | None
    performance_club_name: str | None
    #: -- Current market context ----------------------------------------------
    #: Where the player is now, which is a different question with a different
    #: answer and used to share the name `club` with the one above.
    current_club_id: str | None
    current_club_name: str | None
    current_competition_name: str | None
    current_competition_country: str | None
    nationality: str | None
    preferred_foot: PreferredFoot | None
    height_cm: int | None
    date_of_birth: date | None
    age: int | None
    market_value_eur: int | None
    contract_expires: date | None
    minutes: int | None
    sample_band: SampleBand
    stats: PlayerSeasonStats
    metrics: DerivedMetrics
    #: The real season, used to group comparison populations. Kept on the record
    #: because it is needed wherever a `PlayerMetrics` is built, and building it
    #: from `stats.season_id` in one place and from here in another is how the
    #: two silently stopped agreeing.
    comparable_season: str = ""
    #: The group is an estimate, not something a source said. See
    #: `app.analytics.position_inference`. Such a player is ranked against the
    #: players of the group they were estimated into, but is not one of them: the
    #: population that gives everybody else their percentile stays made of
    #: players whose group a source supplied.
    position_group_inferred: bool = False
    #: Probability the model gave the chosen group, when it is an estimate.
    position_inference_confidence: float | None = None

    @property
    def slug(self) -> str:
        return self.player_key


@dataclass
class AnalyticsView:
    """The assembled, queryable analytical universe."""

    players: dict[str, PlayerRecord] = field(default_factory=dict)
    competitions: dict[str, str] = field(default_factory=dict)
    clubs: dict[str, str] = field(default_factory=dict)
    percentiles: PercentileEngine | None = None
    intelligence: IntelligenceScoreEngine | None = None
    roles: RoleEngine | None = None
    similarity: SimilarityEngine | None = None
    #: Best role per player, precomputed because player search shows it in a
    #: column and computing it per row would make the list quadratic.
    best_roles: dict[str, RoleFit] = field(default_factory=dict)
    build_seconds: float = 0.0
    is_mock: bool = True
    #: Which loaded sources the view was built from. Empty before a first load.
    sources: frozenset[str] = field(default_factory=frozenset)
    #: Loaded player-seasons left out because they carry no position group, and
    #: so cannot be ranked against a comparison population.
    players_without_position: int = 0
    #: Players in the view whose group is an estimate, counted among
    #: `len(players)` and not in addition to it.
    players_with_inferred_position: int = 0
    #: Player-seasons belonging to a player who has more than one, less the one
    #: the site shows. The third term of
    #:
    #:     len(players) + players_without_position + superseded_player_seasons
    #:
    #: which is every player-season the pipeline loaded. It reached a log line
    #: and nothing else, so a reader of `/health` saw the first two, added
    #: them, and got a universe short by this - see `backend/app/api/v1/
    #: health.py` for the day that cost.
    superseded_player_seasons: int = 0
    #: When this view was assembled, and what the database held at the time.
    built_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    fingerprint: UniverseFingerprint | None = None
    #: Memoised answer to `unproducible_scores`. Computed on first use and
    #: discarded with the view, which is rebuilt whenever the data changes -
    #: so it cannot go stale without the thing it describes going with it.
    _unproducible: dict[str, tuple[str, ...]] | None = field(default=None, repr=False)
    _applicable: dict[PositionGroup, frozenset[DerivedMetric]] | None = field(
        default=None, repr=False
    )

    @property
    def is_empty(self) -> bool:
        """No data has been loaded.

        Callers must say so rather than serving an empty site as a working one:
        a search returning nothing looks the same whether the filter was narrow
        or the database was never filled.
        """
        return not self.players

    # -- Lookups ------------------------------------------------------------

    def get(self, player_key: str) -> PlayerRecord | None:
        return self.players.get(player_key)

    def unproducible_scores(self) -> dict[str, tuple[str, ...]]:
        """Intelligence scores this load cannot give to anybody.

        A profile weighting one of them matches nobody, however wide the
        filters are, and the recruitment builder could only say so after the
        search had run and come back empty. The question is answerable before
        anybody clicks, and this is what answers it.

        The population is scanned once per view rather than per request: one
        pass over five thousand players is cheap, and the view is rebuilt
        whenever the data changes.
        """
        if self._unproducible is None:
            if self.intelligence is None:
                return {}
            present: set[DerivedMetric] = set()
            for record in self.players.values():
                present |= record.metrics.available()
            self._unproducible = self.intelligence.unproducible(frozenset(present))
        return self._unproducible

    def applicable_metrics(self, group: PositionGroup) -> frozenset[DerivedMetric]:
        """Which metrics a profile in this position group can be expected to carry.

        The denominator for analytical completeness. It has to come from the
        population rather than from a hand-written list: goalkeeping metrics do
        not apply to a full-back, and counting them would report every outfield
        profile as two thirds complete. A metric belongs to a group when at
        least one player in that group carries a value for it.

        Scanned once per view, like `unproducible_scores`, and for the same
        reason: one pass over the population is cheap and the view is rebuilt
        whenever the data changes.
        """
        if self._applicable is None:
            found: dict[PositionGroup, set[DerivedMetric]] = {}
            for record in self.players.values():
                found.setdefault(record.position_group, set()).update(record.metrics.available())
            self._applicable = {g: frozenset(m) for g, m in found.items()}
        return self._applicable.get(group, frozenset())

    def player_metrics(self, player_key: str) -> PlayerMetrics | None:
        record = self.players.get(player_key)
        if record is None:
            return None
        return PlayerMetrics(
            player_key=record.player_key,
            position_group=record.position_group,
            competition_id=record.competition_id,
            season_id=record.comparable_season or record.stats.season_id,
            metrics=record.metrics,
        )

    def rank(
        self,
        player_key: str,
        metrics: list[DerivedMetric],
        *,
        scope: PercentileScope = PercentileScope.COMPETITION,
    ) -> dict[DerivedMetric, PercentileResult]:
        record = self.player_metrics(player_key)
        if record is None or self.percentiles is None:
            return {}
        return self.percentiles.rank_all(record, metrics, scope=scope)

    def scores(
        self,
        player_key: str,
        *,
        scope: PercentileScope = PercentileScope.COMPETITION,
        keys: Iterable[str] | None = None,
    ) -> dict[str, IntelligenceScore]:
        """Intelligence scores for one player; `keys` narrows which are computed.

        Narrowing is for a caller that ranks a whole population against a few
        of the eight - see `IntelligenceScoreEngine.score_all`. It changes no
        score's value, only whether the ones nobody reads are computed.
        """
        record = self.player_metrics(player_key)
        if record is None or self.intelligence is None:
            return {}
        return self.intelligence.score_all(record, scope=scope, keys=keys)

    def role_fit(
        self, player_key: str, *, scope: PercentileScope = PercentileScope.COMPETITION
    ) -> RoleFit | None:
        if scope is PercentileScope.COMPETITION and player_key in self.best_roles:
            return self.best_roles[player_key]
        record = self.player_metrics(player_key)
        if record is None or self.roles is None:
            return None
        return self.roles.fit(record, scope=scope)

    def similar(
        self,
        player_key: str,
        *,
        filters: SimilarityFilters | None = None,
        limit: int = 20,
        # No floor. Similarity across a young season compares players who are
        # all equally short of minutes, and excluding them leaves nobody to
        # compare. The profile strength ratio and the minutes are reported with
        # every match, which is the honest way to carry the same warning.
        minimum_minutes: int | None = 0,
        minimum_similarity: float = MINIMUM_SIMILARITY,
    ) -> list[SimilarityResult]:
        if self.similarity is None:
            return []
        try:
            return self.similarity.similar_to(
                player_key,
                filters=filters,
                limit=limit,
                minimum_minutes=minimum_minutes,
                minimum_similarity=minimum_similarity,
                today=reference_date(),
            )
        except KeyError:
            return []


def _age_at(born: date | None, reference: date) -> int | None:
    if born is None:
        return None
    return reference.year - born.year - ((reference.month, reference.day) < (born.month, born.day))


def build_view(settings: Settings) -> AnalyticsView:
    """Assemble the analytical universe from what the pipeline loaded."""
    started = time.perf_counter()
    today = reference_date()

    with get_session_factory()() as session:
        loaded_fingerprint = fingerprint(session)
        universe = load_universe(session)

    view = AnalyticsView(
        is_mock=settings.app_mode is AppMode.DEMO,
        sources=universe.sources,
        fingerprint=loaded_fingerprint,
    )
    # Only competitions and clubs that actually have players in the view. The
    # dimension tables hold every competition any source has ever mentioned -
    # 65 of them arrive with the Transfermarkt market data and carry no
    # performance stats at all - and listing those as searchable would offer
    # filters that can only ever return nothing.
    view.clubs.update(universe.clubs)

    if universe.is_empty:
        # Not an error. A database before its first load is a normal state, and
        # the engines below would otherwise rank nobody against nobody.
        view.build_seconds = time.perf_counter() - started
        log.warning("analytics_view_empty", reason="no player-seasons loaded")
        return view

    population: list[PlayerMetrics] = []
    candidates: dict[str, SimilarityCandidate] = {}
    player_metrics: dict[str, PlayerMetrics] = {}

    skipped_no_position = 0
    #: Player-seasons belonging to a player who has more than one. Every one of
    #: them still shapes the comparison populations; only the row the site shows
    #: is chosen between.
    superseded = 0

    inferrer = default_inferrer()

    for loaded in universe.players:
        metrics = compute_derived(loaded.stats)
        group = loaded.position_group
        inferred: InferredPosition | None = None
        if group is None and inferrer is not None:
            inferred = inferrer.infer(loaded.raw_position, metrics)
            group = inferred.group if inferred else None
        if group is None:
            # Percentiles are scoped to a position group, so a player without
            # one cannot be ranked against anybody. Including them would put a
            # player in the site with no comparison population behind their
            # numbers, which is worse than leaving them out and saying so.
            skipped_no_position += 1
            continue

        record = PlayerRecord(
            player_key=loaded.player_key,
            full_name=loaded.full_name,
            position_group=group,
            position_group_inferred=inferred is not None,
            position_inference_confidence=inferred.confidence if inferred else None,
            raw_position=loaded.raw_position,
            competition_id=loaded.competition_id,
            competition_name=loaded.competition_name,
            competition_country=loaded.competition_country,
            performance_club_name=loaded.performance_club_name,
            current_club_id=loaded.current_club_id,
            current_club_name=loaded.current_club_name,
            current_competition_name=loaded.current_competition_name,
            current_competition_country=loaded.current_competition_country,
            nationality=loaded.nationality,
            preferred_foot=loaded.preferred_foot,
            height_cm=loaded.height_cm,
            date_of_birth=loaded.date_of_birth,
            age=_age_at(loaded.date_of_birth, today),
            market_value_eur=loaded.market_value_eur,
            contract_expires=loaded.contract_expires,
            minutes=loaded.stats.minutes,
            # Time on the pitch, not the minutes the detailed feed covers.
            #
            # These are two questions and the band answers only one of them:
            # how much football is behind this player's season. A player with
            # 1,200 minutes played and 300 recorded in detail has an
            # established sample and a limited detailed record, and collapsing
            # that into one figure told the reader neither.
            #
            # It used to divide by recorded minutes, which made the band a
            # statement about the provider's coverage wearing the name of a
            # statement about the player. Detailed coverage is reported
            # separately, beside it, by `app.analytics.coverage`.
            sample_band=classify_minutes(loaded.stats.minutes),
            stats=loaded.stats,
            metrics=metrics,
            comparable_season=loaded.comparable_season or loaded.stats.season_id,
        )
        # A player can hold several player-seasons at once - a domestic league
        # and a cup, or a league and a continental competition. The view shows
        # one row per player, so one has to be chosen, and until now it was
        # whichever happened to be read last: 133 of 8,701 player-seasons were
        # discarded by insertion order, and a player with 184 league minutes
        # could be represented by their 9 minutes in the Champions League.
        #
        # The season with the most minutes played is the one that describes the
        # player. Ties break on competition id so the choice is stable across
        # runs rather than merely deterministic within one.
        existing = view.players.get(record.player_key)
        if existing is not None:
            superseded += 1
            incumbent = (existing.minutes or 0, existing.competition_id)
            challenger = (record.minutes or 0, record.competition_id)
            if challenger <= incumbent:
                view.competitions[record.competition_id] = record.competition_name
                if inferred is None:
                    population.append(
                        PlayerMetrics(
                            player_key=record.player_key,
                            position_group=record.position_group,
                            competition_id=record.competition_id,
                            season_id=record.comparable_season,
                            metrics=metrics,
                            # Still in its own competition's population, and not
                            # in any cross-competition one: the player is already
                            # there once, through the row below.
                            is_primary=False,
                        )
                    )
                continue

        if existing is not None:
            # The challenger won, so the row already in `population` for this
            # player is no longer the one that represents them. Demote it:
            # leaving it primary would put the player into every global
            # population twice, which is the whole defect this flag addresses.
            for index in range(len(population) - 1, -1, -1):
                candidate = population[index]
                if candidate.player_key == record.player_key and candidate.is_primary:
                    population[index] = replace(candidate, is_primary=False)
                    break

        view.players[record.player_key] = record
        view.competitions[record.competition_id] = record.competition_name

        record_metrics = PlayerMetrics(
            player_key=record.player_key,
            position_group=record.position_group,
            competition_id=record.competition_id,
            # The real season, not the provider's identifier for it. Percentile
            # populations are grouped by this, and grouping by the provider's id
            # partitioned every competition into its own island.
            season_id=record.comparable_season,
            metrics=metrics,
        )
        # An estimated group is a ranking applied TO the player, not a fact the
        # group is made of: about one in twenty is wrong, and a wrong one in the
        # population would move the percentile of every real member beside it.
        if inferred is None:
            population.append(record_metrics)
        player_metrics[record.player_key] = record_metrics
        candidates[record.player_key] = SimilarityCandidate(
            player_key=record.player_key,
            display_name=record.full_name,
            position_group=record.position_group,
            competition_id=record.competition_id,
            # The current club, which is what `exclude_same_club` means: a
            # filter that stops a search suggesting the target's own team-mate
            # is asking where they play now, not who they played for in May.
            # Unchanged in meaning - only the field's name stopped being
            # ambiguous about which club it held.
            club_id=record.current_club_id,
            age=record.age,
            market_value_eur=record.market_value_eur,
            contract_expires=record.contract_expires,
            nationality=record.nationality,
        )

    view.superseded_player_seasons = superseded
    if superseded:
        log.info(
            "player_seasons_superseded",
            count=superseded,
            note="players with more than one competition; the most-played season is shown",
        )

    view.players_with_inferred_position = sum(
        1 for record in view.players.values() if record.position_group_inferred
    )
    view.players_without_position = skipped_no_position
    if skipped_no_position:
        log.warning(
            "players_excluded_without_position",
            count=skipped_no_position,
            of=len(universe.players),
        )

    view.percentiles = PercentileEngine(population)
    view.intelligence = IntelligenceScoreEngine(view.percentiles)
    view.roles = RoleEngine(view.intelligence)
    view.similarity = SimilarityEngine(view.percentiles, candidates, players=player_metrics)

    # Precomputed because player search lists a best-role column: resolving it
    # per row would make a page of results cost as much as the whole database.
    raw_fits = {
        key: view.roles.fit(metrics_record) for key, metrics_record in player_metrics.items()
    }
    # Then placed within each role's own distribution, which needs every
    # player's raw score and so cannot happen one player at a time. This is
    # what decides `best`: raw scores from differently weighted roles do not
    # share a scale, and comparing them directly compares distributions rather
    # than players. See `normalise_fits`.
    view.best_roles = normalise_fits(
        raw_fits,
        not_in_distribution=frozenset(
            key for key, record in view.players.items() if record.position_group_inferred
        ),
    )

    view.build_seconds = time.perf_counter() - started
    log.info(
        "analytics_view_built",
        players=len(view.players),
        competitions=len(view.competitions),
        seconds=round(view.build_seconds, 2),
        is_mock=view.is_mock,
    )
    return view


class _SingleBuild:
    """The cached view, built by one caller at a time.

    `lru_cache` alone does not hold a second caller back: two requests arriving
    before the view exists each built one, at twice the memory and CPU. Building
    at startup makes that overlap the normal case, so the others now wait for
    the one build in progress.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # A lambda, so a test that replaces `build_view` is honoured.
        self._cached = lru_cache(maxsize=1)(lambda: build_view(get_settings()))

    def __call__(self) -> AnalyticsView:
        with self._lock:
            return self._cached()

    def cache_clear(self) -> None:
        # Under the same lock: a reload that arrives during a build must not
        # keep that build's result, which may predate the load.
        with self._lock:
            self._cached.cache_clear()


get_analytics_view = _SingleBuild()
"""Process-wide analytical view. Tests clear with `.cache_clear()`."""


def refresh_analytics_view() -> AnalyticsView:
    """Rebuild the view from the database.

    Held in memory for the life of the process, so a load that happens while
    the API is running does not reach it on its own. Rather than rebuild on a
    timer - which would make the site briefly disagree with itself for reasons
    nobody could see - staleness is *reported* by `is_stale`, and this is the
    explicit way to act on it.

    The order of these two lines is load-bearing, and the reason is memory
    rather than correctness. Clearing the cache first drops the last reference
    to the outgoing view, so it is freed before the incoming one is allocated
    and the process never holds two. Building first and assigning afterwards
    would need room for both, which on the 512 MB production instance is not
    there - that is what killed the service on 9 November, from a caller that
    kept its own reference across this call.

    No explicit collection here. A `gc.collect()` was tried and removed: the
    view is freed by reference counting alone, measured, so a collection
    changed nothing except to hide from
    `test_a_real_view_is_freed_before_the_next_one_is_allocated` the one thing
    that test exists to catch - a future cycle among the engines.
    """
    get_analytics_view.cache_clear()
    return get_analytics_view()


def view_is_stale() -> bool:
    """Whether the database has been loaded since this view was built."""
    view = get_analytics_view()
    if view.fingerprint is None:
        return True
    with get_session_factory()() as session:
        return fingerprint(session) != view.fingerprint
