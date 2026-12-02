import { positionGroupName, positionName } from "@/components/player/PositionName";
import { Badge } from "@/components/ui/Badge";
import { Callout } from "@/components/ui/States";
import type { Dictionary } from "@/i18n/dictionaries";
import type { PlayerSummary } from "@/types/api";

type Inferred = Pick<
  PlayerSummary,
  "position_group" | "raw_position" | "position_group_inferred" | "position_inference_confidence"
>;

/**
 * The marks on a player whose position group is an estimate.
 *
 * THE PROVIDER ONLY SAID "DEFENDER"
 *
 * Such a player was left out of the site until the group could be estimated
 * from their statistics. The estimate is right about nineteen times in twenty,
 * which is good enough to rank someone and not good enough to present as a fact,
 * so it is marked wherever the group is read: the badge in a row, the note on a
 * profile. A reader who sees "Full-Back" must be able to tell it from a
 * "Full-Back" the provider gave.
 *
 * Plain functions of the dictionary, like `playerLine`, so a list row and a
 * profile build the same sentence.
 */
function fill(template: string, values: Record<string, string>): string {
  return Object.entries(values).reduce(
    (text, [key, value]) => text.replaceAll(`{${key}}`, value),
    template,
  );
}

function wording(t: Dictionary, player: Inferred) {
  const group = positionGroupName(t, player.position_group) ?? player.position_group;
  const plural =
    (t.glossary.positionsPlural as Record<string, string>)[player.position_group] ?? group;
  return {
    group,
    groupPlural: plural,
    label: positionName(t, player.raw_position) ?? "",
    confidence: String(Math.round((player.position_inference_confidence ?? 0) * 100)),
  };
}

export function InferredGroupBadge({ t, player }: { t: Dictionary; player: Inferred }) {
  if (!player.position_group_inferred) return null;
  const values = wording(t, player);
  const copy = t.components.inferredGroup;
  return (
    <span title={fill(copy.badgeHint, values)}>
      <Badge tone="warning">{fill(copy.badge, values)}</Badge>
    </span>
  );
}

export function InferredGroupNote({ t, player }: { t: Dictionary; player: Inferred }) {
  if (!player.position_group_inferred) return null;
  const copy = t.components.inferredGroup;
  return (
    <Callout tone="warning" title={copy.noteTitle}>
      {fill(copy.note, wording(t, player))}
    </Callout>
  );
}
