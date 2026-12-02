"""A position group for players whose provider label is generic.

FootyStats says `Defender`, not `Centre-Back`, for players it could not match to
Transfermarkt. Without a group a player cannot be ranked, so they were left out
of the site: about 7,000 player-seasons. This module estimates the group for the
two labels where the estimate was measured to be good enough, and says how sure
it is, so the caller can mark the result as an estimate.

It never overrides a group a source gave, and it never runs for `Midfielder`:
that label covers four groups and the same method reached 61% on it. See
`config/position_inference.yaml` for how the model was made and what it can and
cannot claim.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.analytics.metrics import DerivedMetrics
from app.core import paths
from app.schemas.canonical import PositionGroup

INFERENCE_PATH = paths.REPO_ROOT / "config" / "position_inference.yaml"


@dataclass(frozen=True)
class InferredPosition:
    """The group estimated for one player, and how sure the model was."""

    group: PositionGroup
    #: Probability of the chosen group, between 0.5 and 1.
    confidence: float


@dataclass(frozen=True)
class _Tier:
    """One fitted model over its own set of features."""

    features: tuple[str, ...]
    weights: tuple[float, ...]
    bias: float


@dataclass(frozen=True)
class _Model:
    classes: tuple[PositionGroup, PositionGroup]
    #: Richest first. A player is read by the first tier he has every feature of.
    tiers: tuple[_Tier, ...]


@dataclass(frozen=True)
class PositionInferrer:
    """Estimates a group from per-90 rates. Immutable, so safe to share."""

    min_confidence: float
    min_recorded_minutes: int
    models: dict[str, _Model]

    def infer(self, raw_position: str | None, metrics: DerivedMetrics) -> InferredPosition | None:
        """The estimated group, or None when the model should not speak.

        None for a label that is not configured (including every specific one),
        for a player with too little detailed football behind the rates, for a
        player missing the features of every tier, and for a result below
        `min_confidence`. Never a fallback to the likelier class, and never to a
        poorer tier after an unsure answer: an unsure answer is no answer.
        """
        model = self.models.get(raw_position or "")
        if model is None:
            return None
        if (metrics.minutes or 0) < self.min_recorded_minutes:
            return None

        tier = next(
            (t for t in model.tiers if all(getattr(metrics, f) is not None for f in t.features)),
            None,
        )
        if tier is None:
            return None
        score = tier.bias
        for weight, name in zip(tier.weights, tier.features, strict=True):
            value = getattr(metrics, name)
            if value < 0:
                return None
            score += weight * math.log1p(value)

        # A score above zero is the second class.
        second = 1.0 / (1.0 + math.exp(-score)) if score > -700 else 0.0
        group, confidence = (
            (model.classes[1], second) if second >= 0.5 else (model.classes[0], 1.0 - second)
        )
        if confidence < self.min_confidence:
            return None
        return InferredPosition(group=group, confidence=confidence)


def load_inferrer(path: Path = INFERENCE_PATH) -> PositionInferrer | None:
    """The configured model, or None when the file is absent.

    Absent means nobody is inferred, which is the behaviour before this existed.
    """
    if not path.exists():
        return None
    loaded: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    models: dict[str, _Model] = {}
    for label, spec in (loaded.get("models") or {}).items():
        tiers = []
        for tier in spec["tiers"]:
            features = tuple(str(name) for name in tier["features"])
            weights = tuple(float(w) for w in tier["weights"])
            if len(weights) != len(features):
                raise ValueError(f"{label}: {len(weights)} weights for {len(features)} features")
            tiers.append(_Tier(features=features, weights=weights, bias=float(tier["bias"])))
        first, second = (PositionGroup(c) for c in spec["classes"])
        models[str(label)] = _Model(classes=(first, second), tiers=tuple(tiers))
    return PositionInferrer(
        min_confidence=float(loaded["min_confidence"]),
        min_recorded_minutes=int(loaded["min_recorded_minutes"]),
        models=models,
    )


@lru_cache(maxsize=1)
def default_inferrer() -> PositionInferrer | None:
    return load_inferrer()
