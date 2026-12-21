import { positionGroupName, positionName } from "@/components/player/PositionName";
import { messageLines } from "@/i18n/apiMessage";
import { hasOwnPopulations, showsGoalkeeping } from "@/lib/comparisonScope";
import { ComparisonPopulation } from "@/components/player/ComparisonPopulation";
import { AppLink as Link } from "@/components/ui/AppLink";
import { Fragment } from "react";

import { StatusBadge } from "@/components/shortlists/StatusBadge";
import { PercentileBar } from "@/components/ui/PercentileBar";
import { SampleSizeBadge } from "@/components/ui/SampleSizeBadge";
import { Callout } from "@/components/ui/States";
import { Table, TBody, TD, TH, THead, TR, TableWrap } from "@/components/ui/Table";
import { Tooltip } from "@/components/ui/Tooltip";
import { leadingValues } from "@/lib/comparison";
import type { Dictionary } from "@/i18n/dictionaries";
import type { Formatters } from "@/i18n/format";
import type { ComparedPlayer, ComparisonResponse, ShortlistStatus } from "@/types/api";

/**
 * Players side by side.
 *
 * Rows are metrics, columns are players — the orientation that lets an eye run
 * along one metric across candidates, which is the question a comparison is
 * asked to answer.
 *
 * Only metrics at least one player has are shown. A row of dashes for a
 * goalkeeping stat in an outfield comparison is noise, and a metric one player
 * lacks still earns its row: the gap is information.
 *
 * The leading per-90 value on each row is marked; `leadingValues` says why
 * that is the value and never the percentile.
 */
/**
 * One side of the written argument, as a row, or nothing when nobody wrote it.
 *
 * Omitted rather than shown empty: a comparison of five players where none has
 * been assessed should not carry two rows of dashes explaining that.
 */
/**
 * What stands out about each player, before the table.
 *
 * Five players is forty rows of two-decimal numbers before the comparison
 * answers the question it was opened to answer. This is the same deterministic
 * reading the profile page shows - the server's, from thresholds applied to
 * percentiles on this page - so a player cannot be characterised one way here
 * and another way on their own profile.
 *
 * No overall winner, and no ranking of the columns against each other. The
 * populations differ, the warning above says so, and a single "best" would be
 * precisely the league-strength judgement the rest of the system declines to
 * make.
 */
function comparisonHref(
  shortlistId: number,
  compared: string[],
  scope: "competition" | "global",
): string {
  const params = new URLSearchParams();
  if (compared.length > 0) params.set("compare", compared.join(","));
  params.set("scope", scope);
  // The fragment keeps the reader on the comparison when the scope changes.
  return `/shortlists/${shortlistId}?${params.toString()}#comparison`;
}

function ScopeLink({ label, active, href }: { label: string; active: boolean; href: string }) {
  return (
    <Link
      href={href}
      aria-current={active ? "true" : undefined}
      scroll={false}
      className={
        active
          ? "rounded-full border border-accent/40 bg-accent/10 px-2.5 py-1 text-[11px] font-medium text-accent"
          : "rounded-full border border-border px-2.5 py-1 text-[11px] text-muted transition-colors hover:border-border-strong hover:text-text"
      }
    >
      {label}
    </Link>
  );
}

function ComparisonSummary({
  t,
  f,
  players,
}: {
  t: Dictionary;
  f: Formatters;
  players: ComparedPlayer[];
}) {
  const readable = players.filter((column) => column.interpretation !== null);
  if (readable.length === 0) return null;

  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {readable.map((column) => {
        const reading = column.interpretation!;
        return (
          <div
            key={column.player.player_id}
            className="space-y-2 rounded-lg border border-border bg-surface p-3"
          >
            <p className="text-sm font-medium">{column.player.name}</p>
            {column.role?.label ? (
              <p className="text-[11px] text-subtle">
                {t.glossary.roles[column.role.key as keyof typeof t.glossary.roles] ??
                  column.role.label}
              </p>
            ) : null}

            <SummaryList
              heading={t.components.interpretation.strengths}
              items={reading.strengths.map(
                (finding) =>
                  t.glossary.metrics[finding.metric as keyof typeof t.glossary.metrics] ??
                  finding.label,
              )}
              empty={t.shortlists.comparison.strengthsEmpty}
            />
            <SummaryList
              heading={t.shortlists.comparison.watchOuts}
              items={[
                ...reading.watch_outs.map(
                  (finding) =>
                    t.glossary.metrics[finding.metric as keyof typeof t.glossary.metrics] ??
                    finding.label,
                ),
                // Reliability belongs beside the weaknesses: a figure built on
                // 90 minutes is a different kind of risk from a low percentile,
                // and both change whether you would act on this column.
                // The coded lines, translated, as the profile prints them. This
                // was `reading.confidence`, the API's English sentences, so a
                // Portuguese comparison said "Established Sample - 900 minutes
                // played" under a translated heading.
                ...messageLines(t, f, reading.confidence_messages, reading.confidence),
              ]}
              empty={t.shortlists.comparison.watchOutsEmpty}
            />
          </div>
        );
      })}
    </div>
  );
}

function SummaryList({
  heading,
  items,
  empty,
}: {
  heading: string;
  items: string[];
  empty: string;
}) {
  return (
    <div>
      <p className="text-[10px] font-semibold tracking-widest text-subtle uppercase">{heading}</p>
      {items.length === 0 ? (
        <p className="text-[11px] text-subtle">{empty}</p>
      ) : (
        <ul className="mt-0.5 space-y-0.5">
          {items.slice(0, 4).map((item) => (
            <li key={item} className="text-[11px] leading-snug text-muted">
              {item}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ArgumentRow({
  heading,
  players,
  pick,
}: {
  heading: string;
  players: ComparedPlayer[];
  pick: (column: ComparedPlayer) => string | null;
}) {
  if (!players.some((column) => pick(column))) return null;

  return (
    <TR>
      <TH scope="row" className="sticky left-0 z-10 bg-surface">
        {heading}
      </TH>
      {players.map((column) => (
        <TD key={column.player.player_id} className="text-xs text-muted">
          {pick(column) ?? <span className="text-subtle">—</span>}
        </TD>
      ))}
    </TR>
  );
}

export function ComparisonTable({
  t,
  f,
  comparison,
  statuses,
  scope,
  shortlistId,
  compared,
}: {
  t: Dictionary;
  /** Resolved by the page, like the dictionary beside it. */
  f: Formatters;
  comparison: ComparisonResponse;
  /** The localised status vocabulary, resolved by the page. */
  statuses: ShortlistStatus[];
  /** Which population the percentiles were measured against. */
  scope: "competition" | "global";
  shortlistId: number;
  /** The selected players, so the toggle keeps them. */
  compared: string[];
}) {
  const c = t.shortlists.comparison;
  const { players, context, caveat } = comparison;

  // One "Compared with" line describes ONE population: the API builds it from
  // the first player's ranked metric. It is only true of every column when they
  // share a position group and, in the per-competition scope, a competition.
  // Otherwise each column is ranked against its own group, and the line is
  // replaced by saying so and by naming the group under each name.
  const ownPopulations = hasOwnPopulations(players, scope);

  // A goalkeeping row in a comparison of outfield players is a team statistic
  // wearing a player's percentile ("goals conceded /90" for a midfielder), so
  // the family only appears when somebody being compared is a goalkeeper.
  const anyKeeper = showsGoalkeeping(players);

  const metricOrder: string[] = [];
  const labels = new Map<string, string>();
  const families = new Map<string, string | null>();
  for (const column of players) {
    for (const metric of column.metrics) {
      if (!anyKeeper && metric.family === "Goalkeeping") continue;
      if (!labels.has(metric.metric)) {
        labels.set(metric.metric, metric.label);
        families.set(metric.metric, metric.family ?? null);
        metricOrder.push(metric.metric);
      }
    }
  }

  const leaders = leadingValues(players);
  // The accent reads as "best". Across competitions the largest figure is still
  // marked, but only in bold: nothing here adjusts for league strength.
  const mixedLeagues = new Set(players.map((column) => column.player.competition)).size > 1;

  return (
    <section id="comparison" className="scroll-mt-20 space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 className="text-sm font-semibold tracking-tight">
          {(players.length === 1 ? c.heading : c.headingPlural).replace(
            "{count}",
            String(players.length),
          )}
        </h2>
        {ownPopulations ? (
          <p className="max-w-sm text-xs leading-relaxed text-subtle">{c.ownPopulation}</p>
        ) : context ? (
          <ComparisonPopulation context={context} />
        ) : null}
      </div>

      {/* The answer to the warning below, rather than a second opinion beside
          it. Ranked inside each player's own competition the columns cannot be
          read across, which is what the warning says; ranked across every
          loaded competition they can. Same engine, same call, one argument -
          and neither adjusts for league strength, because nothing here does. */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-muted">{c.scopeLabel}</span>
        <ScopeLink
          label={c.scopeCompetition}
          active={scope === "competition"}
          href={comparisonHref(shortlistId, compared, "competition")}
        />
        <ScopeLink
          label={t.glossary.allLeagues.label}
          active={scope === "global"}
          href={comparisonHref(shortlistId, compared, "global")}
        />
        {/* The same qualification the profile's column carries. Two surfaces
            show this rank and they must not describe it differently. */}
        {scope === "global" ? (
          <span className="inline-flex items-center gap-1 text-[11px] text-subtle">
            {t.glossary.allLeagues.qualifier}
            <Tooltip label={t.glossary.allLeagues.tooltipLabel}>
              {t.glossary.allLeagues.explanation}
            </Tooltip>
          </span>
        ) : null}
      </div>

      <ComparisonSummary t={t} f={f} players={players} />

      {caveat ? (
        <Callout tone="warning" title={c.caveatTitle}>
          {/* The coded sentences, translated; the API's English only for a
              backend that does not send them. The title was translated and the
              body was not, so a Portuguese reader met a Portuguese heading over
              an English warning. */}
          {messageLines(t, f, comparison.caveat_messages, [caveat]).join(" ")}
        </Callout>
      ) : null}

      <TableWrap>
        <Table>
          <THead>
            <TR>
              <TH className="sticky left-0 z-10 bg-surface-2">{c.metric}</TH>
              {players.map((column) => (
                <TH key={column.player.player_id} numeric>
                  <Link
                    href={`/players/${column.player.player_id}`}
                    pendingLabel={t.common.states.loading}
                    className="hover:text-accent hover:underline"
                  >
                    {column.player.name}
                  </Link>
                  <span className="mt-0.5 block text-[11px] font-normal text-subtle">
                    {positionName(t, column.player.raw_position) ??
                      positionGroupName(t, column.player.position_group)}
                    {column.player.club ? ` · ${column.player.club}` : ""}
                    {ownPopulations && column.player.competition
                      ? ` · ${column.player.competition}`
                      : ""}
                  </span>
                </TH>
              ))}
            </TR>
          </THead>

          <TBody>
            <TR>
              <TH scope="row" className="sticky left-0 z-10 bg-surface">
                {c.minutes}
              </TH>
              {players.map((column) => (
                <TD key={column.player.player_id} numeric>
                  <span className="inline-flex items-center gap-1.5">
                    {column.sample.minutes !== null ? f.count(column.sample.minutes) : "—"}
                    {column.sample.minutes !== null ? (
                      <SampleSizeBadge
                        band={column.sample.band}
                        minutes={column.sample.minutes}
                        recordedMinutes={column.sample.recorded_minutes}
                        showTooltip={false}
                      />
                    ) : null}
                  </span>
                </TD>
              ))}
            </TR>

            <TR>
              <TH scope="row" className="sticky left-0 z-10 bg-surface">
                {c.age}
              </TH>
              {players.map((column) => (
                <TD key={column.player.player_id} numeric>
                  {column.player.age ?? "—"}
                </TD>
              ))}
            </TR>

            <TR>
              <TH scope="row" className="sticky left-0 z-10 bg-surface">
                {c.marketValue}
              </TH>
              {players.map((column) => (
                <TD key={column.player.player_id} numeric>
                  {column.player.market_value_eur != null
                    ? f.euro(column.player.market_value_eur)
                    : "—"}
                </TD>
              ))}
            </TR>

            <TR>
              <TH scope="row" className="sticky left-0 z-10 bg-surface">
                {c.bestRole}
              </TH>
              {/* A bare "50.5" under "Best role fit" is three different numbers
                  the product keeps apart everywhere else: the Raw Role Fit, the
                  Role Fit Percentile it maps to, and the Metric Coverage behind
                  it. Raw fits from differently weighted roles do not share a
                  scale, so 50.5 against 31.9 was never a comparison - and
                  nothing on the row said which of the three it was. Each is now
                  named, and only the ones the backend actually returned are
                  shown. */}
              {players.map((column) => (
                <TD key={column.player.player_id} numeric>
                  {column.role ? (
                    <div className="space-y-0.5">
                      <span className="block text-xs text-muted">
                        {t.glossary.roles[column.role.key as keyof typeof t.glossary.roles] ??
                          column.role.label}
                      </span>
                      {column.role.score !== null ? (
                        <span className="block text-[11px] text-subtle">
                          {c.rawFit.replace("{score}", f.decimal(column.role.score, 1))}
                        </span>
                      ) : null}
                      {/* `!= null`, because the field is optional as well as nullable:
                          a role that was never given a standing is absent, not null. */}
                      {column.role.role_fit_percentile != null ? (
                        <span className="block text-[11px] text-subtle">
                          {c.roleFitPercentile.replace(
                            "{ordinal}",
                            f.ordinal(column.role.role_fit_percentile),
                          )}
                        </span>
                      ) : null}
                      <span className="block text-[11px] text-subtle">
                        {c.metricCoverage.replace(
                          "{pct}",
                          String(Math.round(column.role.coverage * 100)),
                        )}
                      </span>
                    </div>
                  ) : (
                    "—"
                  )}
                </TD>
              ))}
            </TR>

            {metricOrder.map((key, index) => {
              // A heading when the band of play changes. Five players over
              // forty rows is a wall that gets scrolled past rather than read,
              // and the metrics already arrive grouped - the backend names the
              // family, this only draws the line between them. Nothing is
              // reordered, so a reader who ignores the headings sees the table
              // exactly as it was.
              const family = families.get(key) ?? null;
              const newFamily =
                family !== null && (index === 0 || families.get(metricOrder[index - 1]) !== family);
              return (
                <Fragment key={key}>
                  {newFamily ? (
                    <TR>
                      <TH
                        scope="colgroup"
                        colSpan={players.length + 1}
                        className="sticky left-0 z-10 bg-surface-2 text-[11px] font-semibold tracking-wide text-subtle uppercase"
                      >
                        {/* The API names the family in English; one it adds later
                            shows through unchanged rather than disappearing. */}
                        {(t.glossary.metricFamilies as Record<string, string>)[family] ?? family}
                      </TH>
                    </TR>
                  ) : null}
                  <TR>
                    <TH scope="row" className="sticky left-0 z-10 bg-surface font-normal">
                      {t.glossary.metrics[key as keyof typeof t.glossary.metrics] ??
                        labels.get(key)}
                    </TH>
                    {players.map((column) => {
                      const metric = column.metrics.find((m) => m.metric === key);
                      return (
                        <TD key={column.player.player_id} numeric>
                          {metric?.value != null ? (
                            <div className="space-y-1">
                              <span
                                className={
                                  leaders.get(key) === metric.value
                                    ? mixedLeagues
                                      ? "font-semibold"
                                      : "font-semibold text-accent"
                                    : undefined
                                }
                              >
                                {f.decimal(metric.value, 2)}
                              </span>
                              {metric.performance_percentile !== null ? (
                                <PercentileBar
                                  percentile={metric.performance_percentile}
                                  lowerIsBetter={metric.lower_is_better}
                                />
                              ) : null}
                            </div>
                          ) : (
                            <span className="text-subtle">—</span>
                          )}
                        </TD>
                      );
                    })}
                  </TR>
                </Fragment>
              );
            })}

            <TR>
              <TH scope="row" className="sticky left-0 z-10 bg-surface">
                {c.status}
              </TH>
              {players.map((column) => (
                <TD key={column.player.player_id} numeric>
                  <StatusBadge
                    status={column.status}
                    statuses={statuses}
                    fallback={column.status_label}
                  />
                </TD>
              ))}
            </TR>

            <TR>
              <TH scope="row" className="sticky left-0 z-10 bg-surface">
                {c.note}
              </TH>
              {players.map((column) => (
                <TD key={column.player.player_id} className="text-xs text-muted">
                  {column.note ?? <span className="text-subtle">—</span>}
                </TD>
              ))}
            </TR>

            <ArgumentRow heading={c.for} players={players} pick={(column) => column.pros} />
            <ArgumentRow
              heading={c.against}
              players={players}
              pick={(column) => column.concerns}
            />
          </TBody>
        </Table>
      </TableWrap>

      <p className="text-[11px] leading-relaxed text-subtle">
        {c.footnote}
        {mixedLeagues ? ` ${c.footnoteMixed}` : null}
      </p>
    </section>
  );
}
