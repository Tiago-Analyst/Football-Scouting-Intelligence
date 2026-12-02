"""A player whose group is an estimate is ranked, and is not part of the ranking.

The estimate is right about nineteen times in twenty. If those players joined
the population that gives everybody else their percentile, the wrong one in
twenty would sit among real centre-backs and move every real centre-back's
number. So an inferred player is placed against the population and never put
into it.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.analytics.position_inference import InferredPosition
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.repositories.analytics_repository import LoadedUniverse, load_universe
from app.schemas.canonical import PositionGroup
from app.services import analytics_service
from app.services.analytics_service import build_view

pytestmark = pytest.mark.integration

PROBE = "inference-probe"
#: A label of its own, so the stub answers for the probe and for nobody else.
PROBE_LABEL = "Probe Defender"


@pytest.fixture(scope="module")
def universe() -> LoadedUniverse:
    with get_session_factory()() as session:
        return load_universe(session)


def with_a_generic_defender(universe: LoadedUniverse) -> LoadedUniverse:
    """The loaded set plus one player whose provider label gives no group."""
    # Any player with recorded minutes: the stub decides the group, so the donor
    # only lends its numbers. The CI database holds mock players, not real ones.
    donor = next((p for p in universe.players if (p.stats.recorded_minutes or 0) > 0), None)
    if donor is None:
        pytest.skip("no loaded player has recorded minutes to copy")
    probe = replace(
        donor,
        player_key=PROBE,
        full_name="Inference Probe",
        position_group=None,
        raw_position=PROBE_LABEL,
    )
    return replace(universe, players=[*universe.players, probe])


class Stub:
    """An inferrer that gives one answer, so the test does not depend on data."""

    def __init__(self, answer: InferredPosition | None) -> None:
        self.answer = answer

    def infer(self, raw_position, metrics):  # type: ignore[no-untyped-def]
        return self.answer if raw_position == PROBE_LABEL else None


def built(monkeypatch, universe: LoadedUniverse, answer: InferredPosition | None):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(analytics_service, "load_universe", lambda session: universe)
    monkeypatch.setattr(analytics_service, "default_inferrer", lambda: Stub(answer))
    return build_view(get_settings())


@pytest.fixture(scope="module")
def baseline(universe: LoadedUniverse):  # type: ignore[no-untyped-def]
    """The same loaded set with nobody estimated and no probe added."""
    with pytest.MonkeyPatch.context() as patch:
        return built(patch, universe, None)


class TestAnInferredPlayer:
    def test_is_on_the_site_and_marked(self, monkeypatch, universe) -> None:  # type: ignore[no-untyped-def]
        view = built(
            monkeypatch,
            with_a_generic_defender(universe),
            InferredPosition(PositionGroup.CB, 0.91),
        )
        record = view.players[PROBE]
        assert record.position_group is PositionGroup.CB
        assert record.position_group_inferred is True
        assert record.position_inference_confidence == pytest.approx(0.91)
        assert view.players_with_inferred_position == 1

    def test_is_not_one_of_the_players_they_are_ranked_against(
        self, monkeypatch, universe, baseline
    ) -> None:  # type: ignore[no-untyped-def]
        view = built(
            monkeypatch,
            with_a_generic_defender(universe),
            InferredPosition(PositionGroup.CB, 0.91),
        )
        assert view.percentiles is not None and baseline.percentiles is not None
        assert view.percentiles.eligible_count == baseline.percentiles.eligible_count

    def test_is_still_ranked(self, monkeypatch, universe) -> None:  # type: ignore[no-untyped-def]
        view = built(
            monkeypatch,
            with_a_generic_defender(universe),
            InferredPosition(PositionGroup.CB, 0.91),
        )
        assert view.similarity is not None and PROBE in view.similarity.players
        assert PROBE in view.best_roles

    def test_does_not_change_anybody_elses_percentile(
        self, monkeypatch, universe, baseline
    ) -> None:  # type: ignore[no-untyped-def]
        view = built(
            monkeypatch,
            with_a_generic_defender(universe),
            InferredPosition(PositionGroup.CB, 0.91),
        )
        real = next(
            (
                key
                for key, record in baseline.players.items()
                if record.position_group is PositionGroup.CB and key in baseline.best_roles
            ),
            None,
        )
        if real is None:
            pytest.skip("no scored centre-back in this dataset")
        assert view.best_roles[real] == baseline.best_roles[real]


class TestAPlayerTheModelWillNotPlaceStaysOut:
    def test_is_excluded_and_counted_as_before(self, monkeypatch, universe, baseline) -> None:  # type: ignore[no-untyped-def]
        view = built(monkeypatch, with_a_generic_defender(universe), None)
        assert PROBE not in view.players
        assert view.players_with_inferred_position == 0
        assert view.players_without_position == baseline.players_without_position + 1
