"""Estimating a position group for players whose provider label is generic.

Three promises are pinned here. The model speaks only when it is sure and only
for the two labels it was measured on. The estimate never reaches the population
that gives other players their percentile (the other half, in
`test_inferred_players_are_not_counted.py`). And the configuration cannot drift
into a shape the code would silently misread.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.analytics.metrics import DerivedMetrics
from app.analytics.position_inference import (
    InferredPosition,
    PositionInferrer,
    _Model,
    _Tier,
    default_inferrer,
    load_inferrer,
)
from app.schemas.canonical import PositionGroup

CENTRE_BACK = dict(
    crosses_per90=0.35,
    clearances_per90=5.0,
    aerial_duels_won_per90=2.9,
    tackles_per90=1.3,
    interceptions_per90=1.2,
    blocks_per90=0.7,
    dribbles_per90=0.37,
    dispossessed_per90=0.2,
    key_passes_per90=0.3,
    passes_per90=52.0,
    shots_per90=0.6,
    fouls_drawn_per90=0.6,
)
FULL_BACK = dict(
    crosses_per90=2.4,
    clearances_per90=2.4,
    aerial_duels_won_per90=0.9,
    tackles_per90=1.7,
    interceptions_per90=1.0,
    blocks_per90=0.3,
    dribbles_per90=1.1,
    dispossessed_per90=0.5,
    key_passes_per90=1.0,
    passes_per90=38.0,
    shots_per90=0.7,
    fouls_drawn_per90=0.9,
)
WINGER = dict(
    crosses_per90=2.7,
    clearances_per90=0.8,
    aerial_duels_won_per90=0.6,
    tackles_per90=1.2,
    interceptions_per90=0.5,
    blocks_per90=0.15,
    dribbles_per90=2.1,
    dispossessed_per90=1.0,
    key_passes_per90=1.5,
    passes_per90=29.0,
    shots_per90=1.8,
    fouls_drawn_per90=1.3,
)
STRIKER = dict(
    crosses_per90=0.6,
    clearances_per90=0.8,
    aerial_duels_won_per90=1.8,
    tackles_per90=0.7,
    interceptions_per90=0.25,
    blocks_per90=0.15,
    dribbles_per90=1.4,
    dispossessed_per90=1.1,
    key_passes_per90=0.9,
    passes_per90=19.0,
    shots_per90=2.6,
    fouls_drawn_per90=1.3,
)


def metrics(profile: dict[str, float], *, minutes: int = 1000) -> DerivedMetrics:
    return DerivedMetrics(minutes=minutes, **profile)


@pytest.fixture(scope="module")
def inferrer() -> PositionInferrer:
    loaded = default_inferrer()
    assert loaded is not None, "config/position_inference.yaml is missing"
    return loaded


class TestWhatItEstimates:
    @pytest.mark.parametrize(
        ("label", "profile", "expected"),
        [
            ("Defender", CENTRE_BACK, PositionGroup.CB),
            ("Defender", FULL_BACK, PositionGroup.FB_WB),
            ("Forward", WINGER, PositionGroup.WINGER),
            ("Forward", STRIKER, PositionGroup.FORWARD),
        ],
    )
    def test_a_typical_profile_is_read_correctly(
        self, inferrer: PositionInferrer, label: str, profile: dict, expected: PositionGroup
    ) -> None:
        found = inferrer.infer(label, metrics(profile))
        assert found is not None
        assert found.group is expected
        assert found.confidence >= inferrer.min_confidence

    def test_the_confidence_is_the_probability_of_the_chosen_group(
        self, inferrer: PositionInferrer
    ) -> None:
        found = inferrer.infer("Defender", metrics(CENTRE_BACK))
        assert found is not None
        assert 0.5 <= found.confidence <= 1.0


class TestAPlayerWithFewerRates:
    """FootyStats leaves a rate out when it is zero, so a centre-back who never
    crosses has no crosses at all. He is read by the tier without it."""

    @pytest.mark.parametrize(
        ("label", "profile", "missing", "expected"),
        [
            ("Defender", CENTRE_BACK, ("crosses_per90", "dispossessed_per90"), PositionGroup.CB),
            ("Defender", FULL_BACK, ("crosses_per90", "dispossessed_per90"), PositionGroup.FB_WB),
            ("Forward", WINGER, ("blocks_per90",), PositionGroup.WINGER),
            ("Forward", STRIKER, ("blocks_per90",), PositionGroup.FORWARD),
        ],
    )
    def test_the_lower_tier_reads_the_same_player_the_same_way(
        self,
        inferrer: PositionInferrer,
        label: str,
        profile: dict,
        missing: tuple[str, ...],
        expected: PositionGroup,
    ) -> None:
        reduced = {k: v for k, v in profile.items() if k not in missing}
        found = inferrer.infer(label, metrics(reduced))
        assert found is not None
        assert found.group is expected

    def test_the_richest_tier_wins_when_a_player_has_everything(
        self, inferrer: PositionInferrer
    ) -> None:
        """A full profile is read by tier 1 even though tier 2 could read it."""
        model = inferrer.models["Defender"]
        only_the_lower = replace(
            inferrer, models={"Defender": replace(model, tiers=model.tiers[1:])}
        )
        full = inferrer.infer("Defender", metrics(CENTRE_BACK))
        lower = only_the_lower.infer("Defender", metrics(CENTRE_BACK))
        assert full is not None and lower is not None
        assert full.confidence != lower.confidence

    def test_an_unsure_answer_does_not_fall_through_to_a_poorer_tier(self) -> None:
        unsure_then_sure = PositionInferrer(
            min_confidence=0.8,
            min_recorded_minutes=0,
            models={
                "Defender": _Model(
                    classes=(PositionGroup.CB, PositionGroup.FB_WB),
                    tiers=(
                        _Tier(features=("crosses_per90",), weights=(1.0,), bias=0.0),
                        _Tier(features=("clearances_per90",), weights=(1.0,), bias=9.0),
                    ),
                )
            },
        )
        rates = DerivedMetrics(minutes=1, crosses_per90=0.0, clearances_per90=0.0)
        assert unsure_then_sure.infer("Defender", rates) is None


class TestWhenItStaysSilent:
    def test_a_midfielder_is_never_estimated(self, inferrer: PositionInferrer) -> None:
        """The label covers four groups and the method reached 61% on it."""
        assert "Midfielder" not in inferrer.models
        assert inferrer.infer("Midfielder", metrics(CENTRE_BACK)) is None

    @pytest.mark.parametrize("label", ["Goalkeeper", "Centre-Back", "Coach", "Unknown", None, ""])
    def test_any_other_label_is_left_alone(
        self, inferrer: PositionInferrer, label: str | None
    ) -> None:
        assert inferrer.infer(label, metrics(CENTRE_BACK)) is None

    def test_too_little_football_behind_the_rates_is_refused(
        self, inferrer: PositionInferrer
    ) -> None:
        just_short = inferrer.min_recorded_minutes - 1
        assert inferrer.infer("Defender", metrics(CENTRE_BACK, minutes=just_short)) is None
        assert inferrer.infer("Defender", metrics(CENTRE_BACK, minutes=0)) is None
        assert inferrer.infer("Defender", DerivedMetrics(**CENTRE_BACK)) is None

    def test_a_rate_every_tier_needs_is_refused_rather_than_read_as_zero(
        self, inferrer: PositionInferrer
    ) -> None:
        for label, profile in (("Defender", CENTRE_BACK), ("Forward", STRIKER)):
            tiers = inferrer.models[label].tiers
            needed = set(tiers[0].features)
            for tier in tiers[1:]:
                needed &= set(tier.features)
            assert needed, label
            for name in needed:
                incomplete = {k: v for k, v in profile.items() if k != name}
                assert inferrer.infer(label, metrics(incomplete)) is None, (label, name)

    def test_an_unsure_estimate_is_no_estimate(self) -> None:
        """Never the likelier class: below the bar, nothing."""
        undecided = PositionInferrer(
            min_confidence=0.8,
            min_recorded_minutes=0,
            models={
                "Defender": _Model(
                    classes=(PositionGroup.CB, PositionGroup.FB_WB),
                    tiers=(_Tier(features=("crosses_per90",), weights=(1.0,), bias=-0.7),),
                )
            },
        )
        # log1p(0) is 0, so the score is the bias: P(second) = 0.33, the CB at 0.67.
        rate = DerivedMetrics(minutes=1, crosses_per90=0.0)
        assert undecided.infer("Defender", rate) is None
        lenient = replace(undecided, min_confidence=0.6)
        found = lenient.infer("Defender", rate)
        assert isinstance(found, InferredPosition)
        assert found.group is PositionGroup.CB


class TestTheConfiguration:
    def test_each_tier_has_one_weight_per_feature(self, inferrer: PositionInferrer) -> None:
        for label, model in inferrer.models.items():
            for tier in model.tiers:
                assert len(tier.weights) == len(tier.features), label

    def test_every_feature_is_a_real_derived_metric(self, inferrer: PositionInferrer) -> None:
        for model in inferrer.models.values():
            for tier in model.tiers:
                for name in tier.features:
                    assert name in DerivedMetrics.model_fields, name

    def test_tiers_run_from_the_richest_and_each_lower_one_asks_for_less(
        self, inferrer: PositionInferrer
    ) -> None:
        """The order is the rule: reading them the other way round would send
        every full profile to the poorest model."""
        for label, model in inferrer.models.items():
            richest = set(model.tiers[0].features)
            for tier in model.tiers[1:]:
                assert set(tier.features) < richest, label
                assert len(tier.features) < len(model.tiers[0].features), label

    def test_the_estimated_groups_are_the_two_it_was_measured_on(
        self, inferrer: PositionInferrer
    ) -> None:
        assert inferrer.models["Defender"].classes == (PositionGroup.CB, PositionGroup.FB_WB)
        assert inferrer.models["Forward"].classes == (PositionGroup.FORWARD, PositionGroup.WINGER)

    def test_a_missing_file_means_nobody_is_estimated(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        assert load_inferrer(tmp_path / "absent.yaml") is None

    def test_a_weight_count_that_does_not_match_is_refused(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        broken = tmp_path / "broken.yaml"
        broken.write_text(
            "min_confidence: 0.8\nmin_recorded_minutes: 900\n"
            "models:\n  Defender:\n    classes: [CB, FB_WB]\n    tiers:\n"
            "      - features: [crosses_per90]\n        weights: [1.0, 2.0]\n        bias: 0\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="weights"):
            load_inferrer(broken)
