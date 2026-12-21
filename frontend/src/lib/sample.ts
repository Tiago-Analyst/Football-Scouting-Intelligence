/**
 * Sample bands, as labels only.
 *
 * The bands themselves are decided in `backend/app/analytics/sample.py` and
 * arrive with every player. This file used to hold the thresholds too, and
 * derive the band from minutes - which meant two definitions of the same idea,
 * in two languages, free to drift. They did: the API renamed a band and this
 * file went on emitting the old one for weeks.
 *
 * So there are no thresholds here any more. A band comes from the server; this
 * says how to show it.
 *
 * What the bands mean: minutes affect how much weight a figure deserves, and
 * nothing else. No player is excluded from percentiles, role scores,
 * similarity, recruitment, replacement, rankings or search because of them.
 */

/**
 * THERE ARE NO LABELS IN THIS FILE.
 *
 * There were two maps here - `SAMPLE_LABEL` and `COVERAGE_LABEL` - holding
 * English words for the bands below, while `glossary.sampleBands` and
 * `glossary.coverageBands` held the same words in both languages. One of
 * them was reachable from a Portuguese page and the other was not, so a
 * pt-PT profile read "Established Sample". A key-parity test could not see
 * it: the translation existed and was simply never asked for.
 *
 * A band is a key. The words belong to whoever is reading, which means they
 * belong in the dictionaries and nowhere else.
 */

export type SampleBand = "very_low" | "low" | "developing" | "established";

/** Coverage of the detailed statistics, banded by the same server. */
export type CoverageBand = "excellent" | "good" | "partial" | "limited";

/**
 * How loudly to say it.
 *
 * `established` gets no badge at all - a badge on everything is a badge nobody
 * reads. The rest escalate in tone, and none of them mean "excluded", because
 * none of them exclude.
 */
export const SAMPLE_TONE: Record<SampleBand, "neutral" | "warning"> = {
  established: "neutral",
  developing: "neutral",
  low: "warning",
  very_low: "warning",
};

export const COVERAGE_TONE: Record<CoverageBand, "neutral" | "warning"> = {
  excellent: "neutral",
  good: "neutral",
  partial: "warning",
  limited: "warning",
};

/** Fallback wording when a row carries the band but not the server's copy. */
export const SAMPLE_SHORT_EXPLANATION: Record<SampleBand, string> = {
  established: "Established sample: at least 900 minutes behind these figures.",
  developing:
    "Enough football to read a direction from, though per-90 figures still move.",
  low: "Per-90 figures are volatile at this sample size: one goal or tackle moves a rate noticeably.",
  very_low:
    "A per-90 from this little football is close to a single passage of play multiplied up. Read it as what happened, not as a rate the player sustains.",
};

/**
 * Where a figure starts to read as provisional, in minutes.
 *
 * shortcut: 450 is an initial presentation threshold, not a reliability
 * guarantee. A rate at 450 minutes still moves with one good match. Revisit
 * when the reference set has been rated by people.
 */
export const PROVISIONAL_MINUTES = 450;

/**
 * Whether the detailed statistics describe far less football than was played.
 *
 * This is a different fact from a short sample: a player can have 2,000
 * minutes played and a provider feed that describes 300 of them. Only
 * meaningful when the provider said how much it recorded; silence is not
 * nought, so a missing figure never triggers it.
 */
export function detailReduced(
  minutes: number | null | undefined,
  recordedMinutes: number | null | undefined,
): boolean {
  if (minutes === null || minutes === undefined || recordedMinutes === null || recordedMinutes === undefined) {
    return false;
  }
  return minutes >= PROVISIONAL_MINUTES && recordedMinutes < PROVISIONAL_MINUTES;
}
