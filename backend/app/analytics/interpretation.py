"""Turn a profile's numbers into sentences a scout can read, and nothing more.

WHAT THIS IS FOR
================

The profile is explainable and it is also forty numbers. A reader has to hold
the role fit, its percentile, eight intelligence scores, thirty metric
percentiles, two coverage figures and a sample band in their head and do the
translation themselves. Everyone does it slightly differently, and the person
reading it at five o'clock does it worse than the person who built it.

So this does the translation once, deterministically, from the figures that
are already on the page. It is a reading of the numbers, not a second opinion
about the player.

WHAT IT IS NOT
==============

Not a model. Nothing here computes a score, weights anything, or reaches any
conclusion the page does not already contain - every sentence is a threshold
applied to a number the reader can see above it. Remove this module and no
analysis changes; only the reading gets slower.

Not a language model. The vocabulary is a fixed list, chosen so that a
sentence cannot claim more than a percentile supports. The bands match the
ones the percentile bar already colours by, so the prose and the colours
cannot tell a reader different things.

WHAT IT REFUSES TO SAY
======================

Anything the data does not measure. A high interception percentile is
"a high rate of interceptions", never "reads the game well": the first is what
was counted, the second is why somebody thinks it happened, and the provider
counts events rather than reasons. The same for "press resistant", "mentally
strong", "elite" and every other word that sounds like scouting and is
actually inference.

A metric the provider does not supply is named as unavailable, never as a
weakness. Absent is not nought, here as everywhere else.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Bands
# ---------------------------------------------------------------------------
#
# The same thresholds `PercentileBar` colours by, deliberately: a metric the
# prose calls a strength must not be painted mid-range beside it.

#: At or above this, a percentile is worth naming as a strength.
STRONG = 70.0
#: At or below this, worth naming as a watch-out.
WEAK = 40.0
#: The top band, where the wording is allowed to be a little firmer.
VERY_STRONG = 90.0

#: How many findings of each kind. Enough to characterise, few enough to read;
#: a list of fifteen "strengths" is a list of none.
MAX_FINDINGS = 4

#: A role score needs this much of its definition present before the prose
#: describes the player *as* that role rather than as scoring well on what
#: could be measured of it.
ROLE_COVERAGE_FOR_A_PLAIN_CLAIM = 0.85


@dataclass(frozen=True)
class Finding:
    """One thing worth saying, with the number it came from.

    The evidence travels with the claim so the interface can show them
    together. A sentence without its figure is an opinion.
    """

    label: str
    #: The percentile behind it, oriented so higher is always better.
    percentile: float
    #: The claim, in the fixed vocabulary.
    reading: str
    #: The metric's identifier, so an interface can name it in its own
    #: language rather than printing the English column heading.
    metric: str = ""
    #: The claim as one of four codes.
    reading_code: str = ""


@dataclass(frozen=True)
class ScoutingInterpretation:
    """A profile, read aloud. Every list may be empty."""

    #: What shape of player this is, from the role fit and the scores.
    profile: list[str] = field(default_factory=list)
    strengths: list[Finding] = field(default_factory=list)
    watch_outs: list[Finding] = field(default_factory=list)
    #: What the data unavailability means for the reading above - named
    #: separately from the watch-outs, because a metric nobody supplied is not
    #: something the player does badly.
    unavailable: list[str] = field(default_factory=list)
    #: How much weight the reading carries: minutes, and how much of them the
    #: provider described.
    confidence: list[str] = field(default_factory=list)
    #: The same three lists as (code, values) pairs.
    #:
    #: Additive: the sentences above are unchanged and still correct English.
    #: These are what an interface with a language of its own renders, and the
    #: values carry identifiers - a role key, a metric key, a band code -
    #: rather than words, so nothing has to be matched and re-translated.
    profile_messages: list[tuple[str, dict[str, str | int | float]]] = field(default_factory=list)
    unavailable_messages: list[tuple[str, dict[str, str | int | float]]] = field(
        default_factory=list
    )
    confidence_messages: list[tuple[str, dict[str, str | int | float]]] = field(
        default_factory=list
    )

    @property
    def is_empty(self) -> bool:
        return not (self.profile or self.strengths or self.watch_outs or self.confidence)


#: What this model does not look at. Static, and returned with the reading
#: rather than written into a template, so an interface cannot show the
#: interpretation without it.
#:
#: Every line is something a recruitment decision turns on and this data cannot
#: see. The list is short on purpose: a wall of disclaimer gets skipped, and
#: the point is that these are read.
NOT_CAPTURED: tuple[str, ...] = (
    "Tactical role and responsibilities as observed on video",
    "Physical qualities the provider does not record",
    "Injury history and availability",
    "Temperament, and how a player handles a dressing room",
    "Wage demands, agent terms and whether the club would sell",
    "How well the player would adapt to a different league or system",
)


def _reading(percentile: float) -> str:
    """The claim a percentile supports, and no more than that."""
    if percentile >= VERY_STRONG:
        return "strong statistical output"
    if percentile >= STRONG:
        return "above-average output"
    if percentile <= 10.0:
        return "little statistical output"
    if percentile <= WEAK:
        return "below-average output"
    # Above the watch-out line and under the strength line. All of this used to
    # read "below-average", so a 69th percentile was called below average
    # although it sits above the median.
    return "mid-range output"


def _reading_code(percentile: float) -> str:
    """The same claim, as a code.

    Five values, decided by the same thresholds as the sentence above. Kept
    beside it rather than derived from it: matching the English string to work
    out which of four bands it is would be exactly the pattern-matching these
    codes exist to remove.
    """
    if percentile >= VERY_STRONG:
        return "reading_strong"
    if percentile >= STRONG:
        return "reading_above_average"
    if percentile <= 10.0:
        return "reading_little"
    if percentile <= WEAK:
        return "reading_below_average"
    return "reading_mid_range"


def _oriented(percentile: float, lower_is_better: bool) -> float:
    """A percentile turned so that higher always means better."""
    return 100.0 - percentile if lower_is_better else percentile


@dataclass(frozen=True)
class MetricReading:
    """One metric as the profile has it: what it is worth, and which way up."""

    label: str
    percentile: float | None
    lower_is_better: bool = False
    unavailable_reason: str | None = None
    #: The canonical key, so a reading can tell metrics apart by identity
    #: rather than by the words printed in a column heading.
    metric: str | None = None


#: Metrics that describe the team a player was on the pitch for, not the
#: player.
#:
#: Goals conceded per 90 is the team's concession rate while someone was
#: playing. For a goalkeeper that is close to a personal statistic and belongs
#: in the reading. For a winger it is the defence's record, and a validation
#: audit found it listed among Wilfried Zaha's and Brian White's strengths - a
#: forward credited for how few goals his team let in. The figure stays on the
#: profile, where a reader can see it for what it is; it stops being offered
#: as something the player did.
TEAM_CONTEXT_METRICS: frozenset[str] = frozenset({"goals_conceded_per90"})

#: For each score with an evidence rule in `config/intelligence_scores.yaml`,
#: the components that are rates over the counted event, and so say no more
#: than the count behind them. A test holds the keys to the config's.
LOW_EVIDENCE_RATES: dict[str, frozenset[str]] = {
    "finishing": frozenset({"shot_conversion", "shot_accuracy", "shot_quality"}),
    "one_v_one_threat": frozenset({"dribble_success_percentage"}),
}

#: Where a team-context metric is still worth reading as personal.
TEAM_CONTEXT_EXEMPT_POSITIONS: frozenset[str] = frozenset({"GK"})


@dataclass(frozen=True)
class ScoreReading:
    """One intelligence score or role fit, reduced to what the prose uses."""

    label: str
    score: float | None
    coverage: float = 1.0
    #: True when the score rests on too few countable events to be offered as
    #: a strength. It is still computed, still shown and still ranked; it is
    #: simply not the sentence that says what a player is good at.
    low_evidence: bool = False
    #: The count, so the prose can say what it is standing aside for.
    evidence_label: str | None = None
    #: The identifier behind the label. The prose is assembled from labels for
    #: the English sentence this has always produced, and from keys for the
    #: codes a localised interface renders. Defaulted so every existing caller
    #: keeps working.
    key: str = ""


@dataclass(frozen=True)
class RoleReading:
    """The best role, and how much of its definition was present."""

    label: str
    score: float | None
    percentile: float | None
    coverage: float = 1.0
    is_limited: bool = False
    missing: tuple[str, ...] = ()
    alternatives: tuple[str, ...] = ()
    #: The metric labels this role is actually built from. What makes a
    #: weakness worth naming: a goalkeeper ranks second percentile for key
    #: passes and nobody asked him to make any, so reporting it as a watch-out
    #: is true, useless, and reads as a deficiency.
    components: tuple[str, ...] = ()
    #: Alternatives and missing components as identifiers, beside the labels
    #: above, so a code can name them in the reader's language.
    alternative_keys: tuple[str, ...] = ()
    missing_keys: tuple[str, ...] = ()
    #: The role identifier, for the same reason `ScoreReading.key` exists.
    key: str = ""


def interpret(
    *,
    role: RoleReading | None,
    scores: list[ScoreReading],
    metrics: list[MetricReading],
    minutes: int | None,
    sample_band_label: str | None,
    sample_band: str | None = None,
    detailed_coverage_pct: float | None,
    position_label: str | None = None,
) -> ScoutingInterpretation:
    """Read a profile. Pure, and every branch is a test.

    Ordering is by evidence rather than by list position: the strongest
    percentile leads, because that is the thing a reader most wants first. Ties
    keep their input order, which is the order the page already shows them in.
    """
    # A strength outside the role is still worth knowing - a centre-back who
    # dribbles well is interesting whatever he is being read as. A weakness
    # outside it is not: it is a statistic about something nobody asked the
    # player to do.
    relevant = frozenset(role.components) if role and role.components else None

    # A rate over a handful of events is not a finding at either end. The score
    # built on it was already set aside; its rates were still listed as
    # highlights beside the sentence saying there was too little to go on.
    thin = frozenset().union(
        *(LOW_EVIDENCE_RATES.get(s.key, frozenset()) for s in scores if s.low_evidence)
    )
    supported = [m for m in metrics if m.metric not in thin]

    return ScoutingInterpretation(
        profile=_profile_lines(role, scores, supported, position_label),
        strengths=_findings(supported, strong=True, position_label=position_label),
        watch_outs=_findings(supported, strong=False, only=relevant, position_label=position_label),
        unavailable=_unavailable_lines(role, metrics),
        confidence=_confidence_lines(minutes, sample_band_label, detailed_coverage_pct),
        profile_messages=_profile_messages(role, scores, supported),
        unavailable_messages=_unavailable_messages(role, metrics),
        confidence_messages=_confidence_messages(minutes, sample_band, detailed_coverage_pct),
    )


def _in_prose(label: str) -> str:
    """A metric label as it would be spoken, not as a column heading.

    "driven mainly by interceptions /90 and blocks /90" is a sentence with
    table headings dropped into it. The per-90 suffix is a unit the reader
    already knows applies to every rate on the page, and a trailing percent
    sign is a symbol rather than a word.

    Only the suffix moves. The metric keeps its name, so a reader can still
    find the row the clause came from.
    """
    cleaned = label.removesuffix(" /90")
    if cleaned.endswith(" %"):
        cleaned = f"{cleaned.removesuffix(' %')} rate"

    # Lower-case the opening word only when it is an ordinary one. `npxG` is
    # not a sentence that happens to start with a capital, and "npxg" is a
    # different thing from the row it points at.
    head, _, tail = cleaned.partition(" ")
    if head[1:].islower() or head[1:] == "":
        cleaned = f"{head.lower()} {tail}".strip()
    return cleaned


def _drivers(role: RoleReading | None, metrics: list[MetricReading], limit: int = 2) -> list[str]:
    """The role's own components this player ranks highest on.

    What turns "scores well as a Defensive Stopper" into a sentence worth
    reading: the reader learns *why* without leaving the line. Drawn from the
    role's components only - a centre-back's dribbling is not what makes them
    a stopper, however good it is - and from metrics that actually have a
    percentile, so the clause names evidence or is omitted.
    """
    if role is None or not role.components:
        return []
    within = frozenset(role.components)
    ranked = sorted(
        (
            (_oriented(m.percentile, m.lower_is_better), m.label)
            for m in metrics
            if m.percentile is not None and m.label in within
        ),
        key=lambda item: -item[0],
    )
    return [_in_prose(label) for percentile, label in ranked[:limit] if percentile >= STRONG]


def _driver_keys(
    role: RoleReading | None, metrics: list[MetricReading], limit: int = 2
) -> list[str]:
    """The same drivers, as metric identifiers.

    `_drivers` returns the prose form of a label - "pass completion rate" for
    "Pass completion %" - which is right for the English sentence and useless
    as a key. Matching the prose back to a metric is the pattern-matching
    these codes exist to remove, so the selection is done again here against
    the identifiers.
    """
    if role is None or not role.components:
        return []
    within = frozenset(role.components)
    ranked = sorted(
        (
            (_oriented(m.percentile, m.lower_is_better), m.metric or m.label)
            for m in metrics
            if m.percentile is not None and m.label in within
        ),
        key=lambda item: -item[0],
    )
    return [key for percentile, key in ranked[:limit] if percentile >= STRONG]


def _profile_lines(
    role: RoleReading | None,
    scores: list[ScoreReading],
    metrics: list[MetricReading],
    position_label: str | None,
) -> list[str]:
    lines: list[str] = []

    if role is not None and role.score is not None:
        where = position_label or "their position group"
        # The role's components this player ranks highest on, said as exactly
        # that. It used to read "driven mainly by npxG ...: below-average
        # output" about a metric weighted 5%: the highest percentile is not what
        # produced the score, and the standing is the whole role's, not the
        # metric's. Omitted when nothing in the role's components is strong.
        drivers = _drivers(role, metrics)
        highest = f" Highest percentiles within it: {_list_of(drivers)}." if drivers else ""

        if role.percentile is not None:
            standing = _reading(role.percentile)
            if role.is_limited or role.coverage < ROLE_COVERAGE_FOR_A_PLAIN_CLAIM:
                # The score is real and the label is generous. Say what was
                # measured rather than what the role is called.
                lines.append(
                    f"Scores as {role.label} on the part of that definition the data "
                    f"covers - {standing} against others evaluated for the same role."
                    f"{highest}"
                )
            else:
                lines.append(
                    f"The statistical profile aligns best with the {role.label} role: "
                    f"{standing} against others evaluated for the same role.{highest}"
                )
        else:
            lines.append(
                f"The statistical profile aligns best with the {role.label} role. "
                f"Too few comparable players in {where} to place that score among others."
                f"{highest}"
            )

        if role.alternatives:
            lines.append("Also evaluated for " + _list_of(list(role.alternatives)) + ".")

    ranked = sorted(
        (s for s in scores if s.score is not None),
        key=lambda s: (-(s.score or 0.0),),
    )
    # A score built on a handful of events is not a strength, whatever its
    # percentile. An audit found Finishing announced as the single strongest
    # dimension of a centre-back who had taken about four shots in a season:
    # the percentile was correct and the sentence was wrong. It stays on the
    # page with its count beside it; it stops being the headline.
    strong_enough = [s for s in ranked if not s.low_evidence]
    top = [s for s in strong_enough if (s.score or 0.0) >= STRONG]
    bottom = [s for s in ranked if (s.score or 0.0) <= WEAK]
    set_aside = [s for s in ranked if s.low_evidence and (s.score or 0.0) >= STRONG]

    # Named as what they are. "Profile dimensions" is a word this product uses
    # nowhere else; the page beside this one calls them intelligence scores.
    if top:
        lines.append(
            "Strongest intelligence scores: "
            + _list_of([f"{s.label} ({round(s.score or 0)})" for s in top[:3]])
            + "."
        )
    if bottom:
        lines.append(
            "Weakest: "
            + _list_of([f"{s.label} ({round(s.score or 0)})" for s in bottom[-3:]])
            + "."
        )
    # Said out loud rather than quietly dropped. A high score that vanished
    # from the summary with no explanation is a worse failure than the one
    # this replaced: the reader would see it on the chart beside the prose and
    # have no way to reconcile the two.
    if set_aside:
        lines.append(
            "Scoring high but on too little to call a strength: "
            + _list_of(
                [
                    f"{s.label} ({round(s.score or 0)}, {s.evidence_label.lower()})"
                    if s.evidence_label
                    else f"{s.label} ({round(s.score or 0)})"
                    for s in set_aside[:3]
                ]
            )
            + "."
        )
    return lines


def _findings(
    metrics: list[MetricReading],
    *,
    strong: bool,
    only: frozenset[str] | None = None,
    position_label: str | None = None,
) -> list[Finding]:
    """The metrics at one end of the distribution, best evidence first.

    `only` narrows the pool to the metrics a role is built from, for the end
    where irrelevance would be read as a fault.
    """
    team_context_applies = (position_label or "").upper() not in TEAM_CONTEXT_EXEMPT_POSITIONS
    candidates: list[Finding] = []
    for metric in metrics:
        if metric.percentile is None:
            continue
        if team_context_applies and metric.metric in TEAM_CONTEXT_METRICS:
            # Not a thing this player did. See TEAM_CONTEXT_METRICS.
            continue
        if only is not None and metric.label not in only:
            continue
        oriented = _oriented(metric.percentile, metric.lower_is_better)
        at_this_end = oriented >= STRONG if strong else oriented <= WEAK
        if at_this_end:
            candidates.append(
                Finding(
                    metric.label,
                    oriented,
                    _reading(oriented),
                    metric.metric or "",
                    _reading_code(oriented),
                )
            )

    candidates.sort(key=lambda f: f.percentile, reverse=strong)
    return candidates[:MAX_FINDINGS]


def _unavailable_lines(role: RoleReading | None, metrics: list[MetricReading]) -> list[str]:
    lines: list[str] = []

    absent = [m.label for m in metrics if m.percentile is None]
    if absent:
        shown = _list_of(absent[:4])
        more = f", and {len(absent) - 4} more" if len(absent) > 4 else ""
        lines.append(f"Not ranked here because the provider does not supply them: {shown}{more}.")

    if role is not None and role.missing:
        lines.append(
            f"The {role.label} score was computed without "
            + _list_of(list(role.missing[:4]))
            + ". The remaining weights were renormalised, so the score is not lowered by "
            "the absence - but it describes less of the role than the name suggests."
        )
    return lines


def _profile_messages(
    role: RoleReading | None,
    scores: list[ScoreReading],
    metrics: list[MetricReading],
) -> list[tuple[str, dict[str, str | int | float]]]:
    """The profile paragraph as codes, decided by the same rules as the prose.

    THE ONE PLACE THIS DIFFERS FROM THE ENGLISH

    The English sentence embeds an optional clause - "driven mainly by x and
    y" - inside a larger one. A template with an optional fragment inside it
    cannot be translated reliably: Portuguese puts that clause somewhere else
    in the sentence, and a language that put it first would have no way to
    say so. So each sentence has two codes, one with drivers and one without,
    and the translation writes each as a whole sentence.

    Lists travel as comma-joined identifiers, because `values` is flat and the
    frontend translates and rejoins each item.
    """
    out: list[tuple[str, dict[str, str | int | float]]] = []

    if role is not None:
        driver_keys = _driver_keys(role, metrics)
        values: dict[str, str | int | float] = {"role": role.key or role.label}
        if driver_keys:
            values["drivers"] = ",".join(driver_keys)

        if role.percentile is not None:
            values["standing"] = _reading_code(role.percentile)
            limited = role.is_limited or role.coverage < ROLE_COVERAGE_FOR_A_PLAIN_CLAIM
            stem = "role_limited_claim" if limited else "role_aligns"
            out.append((f"{stem}_with_drivers" if driver_keys else stem, values))
        else:
            out.append(
                (
                    "role_aligns_no_population_with_drivers"
                    if driver_keys
                    else "role_aligns_no_population",
                    values,
                )
            )

        if role.alternatives:
            alts = role.alternative_keys or role.alternatives
            out.append(("also_evaluated_for", {"roles": ",".join(alts)}))

    ranked = sorted((s for s in scores if s.score is not None), key=lambda s: -(s.score or 0.0))
    strong_enough = [s for s in ranked if not s.low_evidence]
    top = [s for s in strong_enough if (s.score or 0.0) >= STRONG]
    bottom = [s for s in ranked if (s.score or 0.0) <= WEAK]
    set_aside = [s for s in ranked if s.low_evidence and (s.score or 0.0) >= STRONG]

    def scored(items: list[ScoreReading]) -> str:
        # "key:value" pairs, so the frontend can name the score and keep the
        # number beside it without parsing a sentence.
        return ",".join(f"{s.key or s.label}:{round(s.score or 0)}" for s in items)

    if top:
        out.append(("strongest_scores", {"scores": scored(top[:3])}))
    if bottom:
        out.append(("weakest_scores", {"scores": scored(bottom[-3:])}))
    if set_aside:
        out.append(("set_aside_scores", {"scores": scored(set_aside[:3])}))
    return out


def _confidence_messages(
    minutes: int | None, sample_band: str | None, detailed_coverage_pct: float | None
) -> list[tuple[str, dict[str, str | int | float]]]:
    """The same lines as codes, decided by the same thresholds.

    Returned as (code, values) pairs rather than as finished sentences, so the
    reader's own language composes them. The band arrives as its code, not as
    its English label, because the label is itself copy.
    """
    out: list[tuple[str, dict[str, str | int | float]]] = []

    if sample_band and minutes is not None:
        out.append(("confidence_band_and_minutes", {"band": sample_band, "minutes": minutes}))
    elif sample_band:
        out.append(("confidence_band_only", {"band": sample_band}))

    if detailed_coverage_pct is not None:
        pct = round(detailed_coverage_pct)
        if pct >= 80:
            out.append(("confidence_coverage_high", {"pct": pct}))
        elif pct >= 50:
            out.append(("confidence_coverage_mid", {"pct": pct}))
        else:
            out.append(("confidence_coverage_low", {"pct": pct}))
    else:
        out.append(("confidence_coverage_unknown", {}))
    return out


def _unavailable_messages(
    role: RoleReading | None, metrics: list[MetricReading]
) -> list[tuple[str, dict[str, str | int | float]]]:
    """The unavailable lines as codes, carrying metric KEYS rather than labels."""
    out: list[tuple[str, dict[str, str | int | float]]] = []

    absent = [m.metric or m.label for m in metrics if m.percentile is None]
    if absent:
        out.append(
            (
                "not_ranked_here" if len(absent) <= 4 else "not_ranked_here_more",
                {"metrics": ",".join(absent[:4]), "more": max(0, len(absent) - 4)},
            )
        )

    if role is not None and role.missing:
        keys = role.missing_keys or role.missing
        out.append(
            (
                "role_computed_without",
                {"role": role.key or role.label, "metrics": ",".join(keys[:4])},
            )
        )
    return out


def _confidence_lines(
    minutes: int | None, sample_band_label: str | None, detailed_coverage_pct: float | None
) -> list[str]:
    lines: list[str] = []

    if sample_band_label and minutes is not None:
        lines.append(f"{sample_band_label} - {minutes:,} minutes played.")
    elif sample_band_label:
        lines.append(sample_band_label)

    if detailed_coverage_pct is not None:
        pct = round(detailed_coverage_pct)
        if pct >= 80:
            lines.append(
                f"The provider describes {pct}% of those minutes in detail, so the "
                f"per-90 figures above rest on most of the football played."
            )
        elif pct >= 50:
            lines.append(
                f"The provider describes {pct}% of those minutes in detail. Rates built "
                f"from that feed cover about half the football played."
            )
        else:
            lines.append(
                f"The provider describes only {pct}% of those minutes in detail. Treat the "
                f"detailed rates as limited evidence."
            )
    else:
        lines.append("How much of these minutes the provider described in detail is unknown.")
    return lines


def _list_of(items: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`. Reads as a sentence rather than as output."""
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]
