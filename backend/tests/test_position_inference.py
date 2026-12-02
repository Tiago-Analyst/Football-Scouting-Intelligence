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

    def test_one_missing_rate_is_refused_rather_than_read_as_zero(
        self, inferrer: PositionInferrer
    ) -> None:
        for name in inferrer.features:
            incomplete = {k: v for k, v in CENTRE_BACK.items() if k != name}
            assert inferrer.infer("Defender", metrics(incomplete)) is None, name

    def test_an_unsure_estimate_is_no_estimate(self) -> None:
        """Never the likelier class: below the bar, nothing."""
        undecided = PositionInferrer(
            min_confidence=0.8,
            min_recorded_minutes=0,
            features=("crosses_per90",),
            models={
                "Defender": _Model(
                    classes=(PositionGroup.CB, PositionGroup.FB_WB), weights=(1.0,), bias=-0.7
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
    def test_each_model_has_one_weight_per_feature(self, inferrer: PositionInferrer) -> None:
        for label, model in inferrer.models.items():
            assert len(model.weights) == len(inferrer.features), label

    def test_every_feature_is_a_real_derived_metric(self, inferrer: PositionInferrer) -> None:
        for name in inferrer.features:
            assert name in DerivedMetrics.model_fields, name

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
            "min_confidence: 0.8\nmin_recorded_minutes: 900\nfeatures: [crosses_per90]\n"
            "models:\n  Defender:\n    classes: [CB, FB_WB]\n    weights: [1.0, 2.0]\n    bias: 0\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="weights"):
            load_inferrer(broken)
