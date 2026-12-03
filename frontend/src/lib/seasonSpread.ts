import type { Competition } from "@/types/api";

/**
 * How far apart the loaded competitions are in their seasons, measured now.
 *
 * Returns null rather than zeroes when the list is empty or unanswerable: a
 * paragraph reading "0 of 0 competitions" is worse than no paragraph, and the
 * section around it makes its argument without this illustration. The same
 * rule the rest of the site follows - absence falls silent rather than
 * reporting nought as a finding.
 *
 * `season_established` and `best_minutes` are the backend's own, from the
 * same endpoint the search page reads for its maturity note, so this cannot
 * disagree with that note about the same competitions.
 */
export function seasonSpread(competitions: Competition[]) {
  const answered = competitions.filter(
    (c) => typeof c.season_established === "boolean" && typeof c.best_minutes === "number",
  );
  if (answered.length === 0) return null;

  const established = answered.filter((c) => c.season_established).length;
  const early = answered.length - established;
  const players = answered.reduce((sum, c) => sum + (c.player_count ?? 0), 0);
  if (players === 0 || early === 0) return null;

  const earlyPlayers = answered
    .filter((c) => !c.season_established)
    .reduce((sum, c) => sum + (c.player_count ?? 0), 0);

  const byMinutes = [...answered].sort((a, b) => a.best_minutes! - b.best_minutes!);
  const lowest = byMinutes[0]!;
  const highest = byMinutes[byMinutes.length - 1]!;

  return {
    total: answered.length,
    established,
    early,
    // The 0-1 share, not a formatted string: a percentage built here with
    // `toFixed` prints "33.4%" on a page whose every other number reads
    // "33,4%". The formatter is bound to the reader's locale; this is not.
    share: earlyPlayers / players,
    lowest: { name: lowest.name, minutes: lowest.best_minutes! },
    highest: { name: highest.name, minutes: highest.best_minutes! },
  };
}
