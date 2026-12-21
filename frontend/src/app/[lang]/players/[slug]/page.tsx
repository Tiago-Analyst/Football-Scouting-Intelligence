import { Fragment } from "react";
import { ContractDate } from "@/components/player/ContractDate";
import { InferredGroupBadge, InferredGroupNote } from "@/components/player/InferredGroup";

import type { Metadata } from "next";
import { AppLink as Link } from "@/components/ui/AppLink";
import { notFound } from "next/navigation";

import { apiMessage } from "@/components/player/ApiMessage";
import { positionName } from "@/components/player/PositionName";
import { RoleName, roleLabel } from "@/components/player/RoleName";
import { getDictionary, getLocale } from "@/i18n/dictionaries";
import { formatters } from "@/i18n/format";
import { componentName, metricNames } from "@/i18n/metricNames";

import { AllLeaguesHeading } from "@/components/player/AllLeaguesLabel";
import { ComparisonPopulation } from "@/components/player/ComparisonPopulation";
import { DataConfidence } from "@/components/player/DataConfidence";
import { IntelligenceRadar } from "@/components/player/IntelligenceRadar";
import { MarketValueChart } from "@/components/player/MarketValueChart";
import { PlayerContext } from "@/components/player/PlayerContext";
import { ScoutingInterpretation } from "@/components/player/ScoutingInterpretation";
import { SimilarityBreakdown } from "@/components/player/SimilarityBreakdown";
import { TransferHistory } from "@/components/player/TransferHistory";
import { SaveToShortlist } from "@/components/shortlists/SaveToShortlist";
import { PageHeader } from "@/components/shell/PageHeader";
import { Badge } from "@/components/ui/Badge";
import { ButtonLink } from "@/components/ui/ButtonLink";
import { Card, CardBody, CardFooter, CardHeader } from "@/components/ui/Card";
import { PercentileBar } from "@/components/ui/PercentileBar";
import { SampleSizeBadge } from "@/components/ui/SampleSizeBadge";
import { StatTile } from "@/components/ui/StatTile";
import { Callout, EmptyState } from "@/components/ui/States";
import { Table, TableWrap, TBody, TD, TH, THead, TR } from "@/components/ui/Table";
import { Tooltip } from "@/components/ui/Tooltip";
import { showsGoalkeeping } from "@/lib/comparisonScope";
import { nationalityName } from "@/lib/nationality";
import { canPrerenderEverything, getPlayerProfile, searchPlayers } from "@/lib/players";
import { fitIsBelowMedian } from "@/lib/roleFit";
import type { Score } from "@/types/api";
import { pageMetadata } from "@/lib/metadata";

/**
 * Every profile, built once at deploy rather than per visit.
 *
 * The backend sleeps after fifteen minutes idle and takes roughly fifty
 * seconds to wake, so the first reader of any profile used to pay for that
 * wake-up. Caching the responses fixed the second reader and did nothing for
 * the first, and with a quiet site almost every visit is a first. The only
 * thing that removes the wait is having the page already made.
 *
 * The ids are read by paging the search endpoint, which is what it is for.
 * There is deliberately no endpoint that returns the whole database at once -
 * see the note on `list_players` in the backend.
 *
 * `revalidate` below keeps them current: each page is rebuilt in the
 * background an hour after it is served, so a pipeline load reaches the site
 * without a deploy, and nobody waits for it.
 */
/**
 * How many profiles are built at deploy; the rest are built on first request.
 *
 * Vercel ends a build at 45 minutes. Measured on 25 November: the build made
 * about 128 pages a minute, and every profile is two pages (EN and PT), so all
 * 14,790 players (29,616 pages) needed about 3h20 and the build was cut at
 * 45m38s with a failed deployment. The first cap, 1,500 players (3,000 pages),
 * deployed in at most 26 minutes start to finish (merge 17:09:06, deployment
 * complete 17:34:58). Scaling that to 2,000 players (4,000 pages) gives about
 * 35 minutes, ten under the limit, which is room for a slower backend. The
 * list is ordered by minutes, so the profiles most likely to be opened are the
 * ones made ahead. shortcut: above about 2,600 the build fails again; time the
 * 2,000 deploy before raising it further.
 *
 * Not exported: a page may only export the names Next knows.
 */
const PRERENDERED_PROFILES = 2000;

export async function generateStaticParams(): Promise<{ slug: string }[]> {
  // Nothing, rather than a build that dies partway through against the rate
  // limit. An empty list is a working deployment: every profile is then built
  // when it is first asked for and cached for everyone after - slower for one
  // reader, and never wrong.
  if (!(await canPrerenderEverything())) return [];

  const PAGE = 100;
  const params: { slug: string }[] = [];

  for (let offset = 0; params.length < PRERENDERED_PROFILES; offset += PAGE) {
    const page = await searchPlayers(
      { offset, limit: PAGE, sort: "minutes" },
      {
        buildAccess: true,
      },
    );
    if (!page || page.items.length === 0) break;
    params.push(...page.items.map((player) => ({ slug: player.player_id })));
    if (params.length >= page.total) break;
  }

  return params.slice(0, PRERENDERED_PROFILES);
}

/**
 * An hour, then rebuilt behind whoever asks next. Not shorter: the numbers
 * change when the pipeline runs, which is days apart, and every rebuild is a
 * request to a backend that would rather be asleep.
 */
export const revalidate = 3600;

export async function generateMetadata(props: PageProps<"/[lang]/players/[slug]">): Promise<Metadata> {
  const { slug } = await props.params;
  // The same request the page makes, so the fetch cache serves both from one
  // round trip rather than doubling the work of rendering every profile.
  const profile = await getPlayerProfile(slug);
  // An unknown id has no address to declare: the page below answers 404.
  if (!profile) return {};
  const t = await getDictionary();
  const name = profile.player.name;
  return pageMetadata(`/players/${slug}`, {
    title: `${name} — ${t.profile.eyebrow}`,
    description: t.profile.shareDescription.replace("{name}", () => name),
  });
}

/** A wrapper that keeps the card inside it stretched as it was, and a link's
 * target clear of the sticky header. */
const ANCHOR = "grid min-w-0 grid-cols-1 scroll-mt-20";

/**
 * Links to the sections, on a phone, where this page is eleven screens long.
 * A native `<details>`: keyboard operable, no script, one line while closed.
 */
function SectionIndex({ label, sections }: { label: string; sections: string[][] }) {
  return (
    <details className="rounded-lg border border-border bg-surface lg:hidden">
      <summary className="cursor-pointer px-4 py-3 text-sm font-medium">{label}</summary>
      <nav aria-label={label} className="border-t border-border py-1">
        <ul>
          {sections.map(([id, title]) => (
            <li key={id}>
              <a href={`#${id}`} className="block px-4 py-2.5 text-sm text-muted hover:text-text">
                {title}
              </a>
            </li>
          ))}
        </ul>
      </nav>
    </details>
  );
}

export default async function PlayerProfilePage(props: PageProps<"/[lang]/players/[slug]">) {
  const { slug } = await props.params;
  // One request rather than four. At five and a half thousand profiles the
  // difference decides whether the deploy can render them all.
  const profile = await getPlayerProfile(slug);
  if (!profile) notFound();

  const { player, stats, roles, similar } = profile;
  // "Goals conceded /90" is the team's figure given to whoever was on the
  // pitch; the goalkeeping rows are for goalkeepers, as in the comparison.
  const metrics = (stats?.metrics ?? []).filter(
    (metric) => metric.family !== "Goalkeeping" || showsGoalkeeping([{ player }]),
  );
  // The list is ordered by the ranked figure, so it is shown when it differs.
  const adjusted =
    similar?.results.some(
      (entry) => entry.evidence_weight != null && entry.evidence_weight < 1,
    ) ?? false;
  // A role is always named - the highest of the eight fits - but "best" reads as
  // a recommendation, and a player whose best fit is still below the middle of
  // the players measured for that role (about a third of a typical page of
  // results) has been recommended for nothing. Below the median the tile says
  // "closest" and drops the accent. The fit itself is not touched.
  const bestPercentile = roles?.best?.role_fit_percentile ?? null;
  const closestFit = fitIsBelowMedian(bestPercentile);
  const locale = await getLocale();
  const t = await getDictionary();
  const f = await formatters();

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow={t.profile.eyebrow}
        title={player.name}
        description={
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            {player.age !== null ? (
              <span>{t.profile.years.replace("{age}", String(player.age))}</span>
            ) : null}
            <Sep />
            <span>
              {positionName(t, player.raw_position) ??
                t.glossary.positions[
                  player.position_group as keyof typeof t.glossary.positions
                ] ??
                player.position_group}
            </span>
            <InferredGroupBadge t={t} player={player} />
            {player.nationality ? (
              <>
                <Sep />
                <span>{nationalityName(player.nationality, locale)}</span>
              </>
            ) : null}
            {/* The club and the competition are NOT here any more.

                They used to sit side by side on this line, and they answer
                different questions: the club is where the player is now and
                the competition is where the season below was played. A reader
                met "a Danish club, USA MLS" as one description of one state,
                which is not a thing that can be true, and nothing on the page
                said otherwise. They are below, each under the context it
                belongs to. */}
            {player.preferred_foot ? (
              <>
                <Sep />
                {/* A closed three-value vocabulary from the provider, so it is
                    named rather than printed: "pé right" is the kind of half-
                    translated line this phase exists to remove. An unmapped
                    value still shows, rather than disappearing. */}
                <span>
                  {t.profile.footed.replace(
                    "{foot}",
                    t.glossary.feet[
                      player.preferred_foot as keyof typeof t.glossary.feet
                    ] ?? player.preferred_foot,
                  )}
                </span>
              </>
            ) : null}
            {player.height_cm ? (
              <>
                <Sep />
                <span>{t.profile.height.replace("{cm}", String(player.height_cm))}</span>
              </>
            ) : null}
          </span>
        }
        actions={
          <>
            {player.is_mock ? <Badge tone="warning">{t.profile.demoData}</Badge> : null}
            <SampleSizeBadge band={player.sample_band} minutes={player.minutes} recordedMinutes={player.recorded_minutes} />
            <SaveToShortlist
              playerId={player.player_id}
              playerName={player.name}
              locale={locale}
              copy={t.components.saveToShortlist}
            />
          </>
        }
      />

      <SectionIndex
        label={t.profile.onThisPage}
        sections={[
          ...(profile.interpretation ? [["reading", t.components.interpretation.title]] : []),
          ...(stats?.sample ? [["confidence", t.components.dataConfidence.title]] : []),
          ["intelligence", t.profile.intelligence.title],
          ["roles", t.profile.roles.title],
          ["market-value", t.components.marketChart.title],
          ["performance", t.profile.performance.title],
          ["similar", t.profile.similar.title],
        ]}
      />

      {/* Before the numbers, what the numbers are about. */}
      <PlayerContext player={player} />

      {/* An estimated group changes what every percentile below compares
          against, so it is said before them, not left to a tooltip. */}
      <InferredGroupNote t={t} player={player} />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile
          primary
          label={closestFit ? t.profile.tiles.closestRole : t.profile.tiles.bestRole}
          // The standing, not the raw score. Raw role scores from differently
          // weighted roles do not share a scale, so the headline number is the
          // one that can be compared. The raw fit is shown in full below.
          value={
            roles?.best?.role_fit_percentile !== undefined &&
            roles?.best?.role_fit_percentile !== null
              ? Math.round(roles.best.role_fit_percentile)
              : roles?.best?.score !== undefined && roles.best?.score !== null
                ? Math.round(roles.best.score)
                : "–"
          }
          unit={
            roles?.best?.role_fit_percentile !== undefined &&
            roles?.best?.role_fit_percentile !== null
              ? t.profile.tiles.percentileUnit
              : t.profile.tiles.outOfHundred
          }
          // The role, and the raw fit the percentile above was taken from. The
          // two sit a few points apart (57 and 55 on one goalkeeper) and the
          // second used to be four screens down, so the same role seemed to
          // carry two scores. Only when the headline is the percentile: with no
          // percentile the headline already is the raw score.
          hint={
            roles?.best?.key
              ? roles.best.role_fit_percentile != null && roles.best.score != null
                ? `${roleLabel(t, roles.best.key)} · ${t.profile.tiles.rawFit.replace(
                    "{score}",
                    String(Math.round(roles.best.score)),
                  )}`
                : roleLabel(t, roles.best.key)
              : t.profile.tiles.notAvailable
          }
          tone={closestFit ? "default" : "accent"}
        />
        <StatTile
          label={t.profile.tiles.minutesPlayed}
          value={player.minutes !== null ? f.count(player.minutes) : "–"}
          // The record's own season, not a literal. This read
          // "2026/27" - right in the month it was written, wrong for
          // every single-year league in the set, and a claim nobody
          // was checking.
          hint={
            player.season
              ? t.profile.tiles.season.replace("{season}", player.season)
              : undefined
          }
        />
        <StatTile
          label={t.profile.tiles.marketValue}
          value={player.market_value_eur !== null ? f.euro(player.market_value_eur) : "–"}
          hint={t.profile.tiles.marketValueHint}
        />
        <StatTile
          label={t.profile.tiles.contractUntil}
          value={<ContractDate date={player.contract_expires} copy={t.common.contract} f={f} />}
        />
      </div>

      {/* THE SUMMARY BAND: what stands out, what to be careful about, how much
          evidence there is - side by side, before any table.

          The data-confidence card used to sit alone at a third of the width,
          with the interpretation below it at full width, so the two things a
          scout reads together were a screen apart and the space beside the
          first was empty. Above the tables it reads, so a scout meets the
          summary first and the evidence underneath it, rather than deriving
          the summary and then being told it. */}
      {profile.interpretation || stats?.sample ? (
        <div
          className={
            profile.interpretation && stats?.sample
              ? "grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)] lg:items-start"
              : "max-w-3xl"
          }
        >
          {profile.interpretation ? (
            <div id="reading" className={ANCHOR}>
              <ScoutingInterpretation interpretation={profile.interpretation} />
            </div>
          ) : null}
          {stats?.sample ? (
            <div id="confidence" className={ANCHOR}>
              <DataConfidence sample={stats.sample} />
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Everything above answers "is this player worth a closer look?".
          Everything below is the evidence it was drawn from. The same sections,
          in the same order; what changes is that the page now says where the
          summary stops. */}
      <div className="border-t border-border pt-8">
        <h2 className="text-lg font-semibold tracking-tight">{t.profile.evidence.title}</h2>
        <p className="mt-1 max-w-2xl text-sm text-muted">{t.profile.evidence.description}</p>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card id="intelligence" className="scroll-mt-20">
          <CardHeader
            title={
              <span className="flex items-center gap-1.5">
                {t.profile.intelligence.title}
                <Tooltip label={t.profile.intelligence.tooltipLabel}>
                  {t.profile.intelligence.tooltip}
                </Tooltip>
              </span>
            }
            description={t.profile.intelligence.description}
          />
          <CardBody className="space-y-3.5">
            {(stats?.scores ?? []).map((score) => (
              <div key={score.key} className="grid grid-cols-[9.5rem_1fr] items-center gap-3">
                <span className="flex items-center gap-1 text-xs text-muted">
                  {t.glossary.scores[score.key as keyof typeof t.glossary.scores]?.label ??
                    score.label}
                  <Tooltip
                    label={t.profile.intelligence.scoreTooltipLabel.replace(
                      "{score}",
                      t.glossary.scores[score.key as keyof typeof t.glossary.scores]?.label ??
                        score.label,
                    )}
                  >
                    {t.glossary.scores[score.key as keyof typeof t.glossary.scores]
                      ?.description ? (
                      <>
                        {
                          t.glossary.scores[score.key as keyof typeof t.glossary.scores]
                            .description
                        }{" "}
                      </>
                    ) : null}
                    {t.profile.intelligence.relativeNote}
                  </Tooltip>
                </span>
                {score.score !== null ? (
                  <span className="block">
                    <PercentileBar percentile={score.score} />
                    {/* The count the score divides by, beside it and never
                        folded into it. A finishing percentile over four shots
                        is arithmetic, not a finding, and minutes played cannot
                        say so: a full season of football can contain four
                        shots. The number above is untouched. */}
                    {score.evidence ? (
                      <span
                        className={
                          score.evidence.low
                            ? "mt-1 block text-[10px] text-warning"
                            : "mt-1 block text-[10px] text-subtle"
                        }
                        title={
                          // The key is required by the schema and optional
                          // here, because the two sides deploy separately: the
                          // interface reaches the running API before the API
                          // carrying this field does. No tooltip for that
                          // window, rather than one reading "30 undefined".
                          score.evidence.low && score.evidence.noun_key
                            ? (apiMessage(t, f, {
                                code: "low_evidence_title",
                                values: {
                                  threshold: score.evidence.threshold,
                                  // The key, never the prose. `noun` is the
                                  // configured English plural and the glossary
                                  // is keyed by the underscored form, so
                                  // passing it reached the reader as English.
                                  noun_key: score.evidence.noun_key,
                                },
                              }) ?? undefined)
                            : undefined
                        }
                      >
                        {apiMessage(t, f, score.evidence.message) ?? score.evidence.label}
                      </span>
                    ) : null}
                  </span>
                ) : (
                  <span className="text-xs text-subtle">
                    {t.profile.intelligence.unavailable.replace(
                      "{metrics}",
                      // `missing` is English prose built from the key by the
                      // backend; `missing_keys` is the key. Looking a label up
                      // in a glossary keyed by metric key can never match, so
                      // this read "Progressive passes /90" in Portuguese -
                      // with the translation sitting in the dictionary, unused.
                      metricNames(t, score.missing_keys, score.missing),
                    )}
                  </span>
                )}
              </div>
            ))}
          </CardBody>
          {stats?.context ? (
            <CardFooter>
              <ComparisonPopulation context={stats.context} />
            </CardFooter>
          ) : null}
        </Card>

        <Card id="roles" className="scroll-mt-20">
          <CardHeader
            title={
              <span className="flex items-center gap-1.5">
                {t.profile.roles.title}
                <Tooltip label={t.profile.roles.tooltipLabel}>
                  {t.profile.roles.tooltip}
                </Tooltip>
              </span>
            }
            description={t.profile.roles.description}
          />
          <CardBody className="space-y-3.5">
            {roles?.best ? (
              [roles.best, ...roles.alternatives].map((role, index) => (
                <div key={role.key} className="space-y-1">
                  <div className="grid grid-cols-[9.5rem_1fr] items-center gap-3">
                    <span
                      className={
                        index === 0
                          ? "flex items-center gap-1.5 text-xs font-medium"
                          : "flex items-center gap-1.5 text-xs text-muted"
                      }
                    >
                      {/* A row: the Portuguese name alone. */}
                      <RoleName role={role.key} />
                      {/* A role missing enough of its own definition that the
                          name promises more than was measured. Marked, rather
                          than left to be inferred from a coverage figure
                          further down the row. */}
                      {role.is_limited ? <Badge tone="warning">{t.profile.roles.limited}</Badge> : null}
                    </span>
                    {/* The bar shows the standing where there is one, because
                        that is what can be read across rows. */}
                    <PercentileBar percentile={role.role_fit_percentile ?? role.score ?? 0} />
                  </div>
                  <p className="pl-[9.5rem] text-[11px] text-subtle tabular">
                    {t.profile.roles.rawRoleFit.replace(
                      "{score}",
                      role.score !== null
                        ? String(Math.round(role.score))
                        : t.profile.roles.notAvailableShort,
                    )}
                    {role.role_fit_percentile !== null && role.role_fit_percentile !== undefined ? (
                      <>
                        {" · "}
                        {t.profile.roles.percentileOf
                          .replace("{percentile}", f.ordinal(role.role_fit_percentile))
                          .replace("{population}", String(role.role_population ?? 0))}
                      </>
                    ) : (
                      /* The backend decides why a percentile is withheld and
                         says so. Two different reasons - a partial role
                         definition, or too thin a population - and guessing
                         between them on this side would eventually guess
                         wrong. */
                      <>
                        {" · "}
                        {apiMessage(t, f, role.role_fit_percentile_reason_message) ??
                          t.profile.roles.noStanding}
                      </>
                    )}
                    {/* How much of the role's configured weight is actually
                        backed by a metric the provider supplies. A role scored
                        from 70% of its own definition is a different claim from
                        one scored from all of it, and the two numbers to the
                        left look identical either way. Shown only when it is
                        below full, because "100%" on every row is a column
                        nobody reads. */}
                    {role.coverage !== null &&
                    role.coverage !== undefined &&
                    role.coverage_band !== "full" ? (
                      <>
                        {" · "}
                        <span
                          className={role.is_limited ? "text-warning" : "text-subtle"}
                          title={t.messages.role_coverage_explanation}
                        >
                          {t.profile.roles.metricCoverage.replace(
                            "{pct}",
                            String(Math.round(role.coverage * 100)),
                          )}
                          {role.coverage_band
                            ? ` · ${
                                t.glossary.coverageBands[
                                  role.coverage_band as keyof typeof t.glossary.coverageBands
                                ] ?? role.coverage_label ?? ""
                              }`
                            : null}
                        </span>
                      </>
                    ) : null}
                    {/* What the score ended up measuring, when that is one
                        thing. Weights say what a role intends to weigh;
                        contributions say what it actually weighed for this
                        player, and the two diverge. A role named for creation
                        whose xA produced 44% of the result is behaving like
                        an xA ranking, which a reader comparing two players on
                        the same role name cannot see from the number.
                        Explanatory: nothing is reweighted. */}
                    {role.dominant_component ? (
                      <>
                        {" · "}
                        <span className="text-subtle">
                          {t.profile.roles.drivenBy.replace(
                            "{component}",
                            /* THE KEY, NOT THE LABEL.
                               This looked the glossary up by
                               `dominant_component`, which is composed English
                               prose - "Save %", "Completed passes /90" - and
                               the glossary is keyed by metric, so the lookup
                               could never match. `metricNames` carries the
                               same story in its own comment: the defect was
                               found and fixed for metric LISTS, and this was
                               the one place left out, because it had no key
                               to pair with. The backend sends one now.

                               `componentName` asks both glossaries and falls
                               back to the label, which is what an older
                               server still sends on its own - the frontend
                               deploys minutes before the backend, and that
                               gap degrades to the old English rather than to
                               a blank. */
                            role.dominant_component_key
                              ? componentName(
                                  t,
                                  role.dominant_component_key,
                                  role.dominant_component,
                                )
                              : role.dominant_component,
                          )}
                          {role.dominant_share != null
                            ? ` (${t.profile.roles.drivenByShare.replace(
                                "{pct}",
                                String(Math.round(role.dominant_share)),
                              )})`
                            : null}
                        </span>
                      </>
                    ) : null}
                  </p>
                </div>
              ))
            ) : (
              /* "No role fit could be computed." was the whole message, on
                 profiles with a full season played and most of their metrics
                 present. It reads as a verdict on the footballer and tells a
                 reader nothing they can check. Every figure below is read
                 back from the role engine: the coverage each role reached
                 against the minimum it is configured to need. */
              <div className="space-y-3">
                <p className="text-sm text-muted">
                  {apiMessage(t, f, roles?.unscored_reason_message) ?? roles?.unscored_reason}
                </p>
                {roles?.unscored?.length ? (
                  <ul className="space-y-1.5 text-xs">
                    {roles.unscored.map((role) => (
                      <li key={role.key} className="flex flex-wrap items-baseline gap-x-2">
                        <span className="font-medium">
                          <RoleName role={role.key} />
                        </span>
                        <span className="tabular text-subtle">
                          {t.profile.roles.unscoredCoverage
                            .replace("{coverage}", String(Math.round(role.coverage_pct)))
                            .replace("{required}", String(Math.round(role.required_pct)))}
                        </span>
                        {role.missing.length > 0 ? (
                          <span className="text-subtle">
                            ·{" "}
                            {t.profile.roles.unscoredMissing.replace(
                              "{metrics}",
                              metricNames(t, role.missing_keys, role.missing),
                            )}
                          </span>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            )}

            {/* PARTIAL ROLE EVIDENCE
                A role whose defining football concept this data cannot
                measure. The raw fit is real and is shown; the percentile is
                withheld because it would rank an incomparable number against
                players scored from the full definition. Reported beside the
                best role rather than competing with it, and never hidden -
                a strong partial fit is a genuine finding about a player. */}
            {roles?.partial_evidence?.length ? (
              <div className="mt-4 space-y-2 rounded-md border border-warning/30 bg-warning/5 px-3 py-2.5">
                <p className="text-[11px] font-medium text-warning">
                  {t.profile.roles.partialTitle}
                </p>
                {roles.partial_evidence.map((role) => (
                  <div key={role.key} className="text-[11px] leading-relaxed text-subtle">
                    <span className="font-medium text-text">
                      <RoleName role={role.key} />
                    </span>
                    {` — ${t.profile.roles.partialRawFit} `}
                    <span className="tabular">
                      {role.score !== null
                        ? Math.round(role.score)
                        : t.profile.roles.notAvailableShort}
                    </span>
                    {role.coverage !== null && role.coverage !== undefined ? (
                      <>
                        {`, ${t.profile.roles.partialCoverage} `}
                        {Math.round(role.coverage * 100)}%
                      </>
                    ) : null}
                    {role.core_dimensions?.some((d) => !d.satisfied) ? (
                      <>
                        {". "}
                        {t.profile.roles.partialUnavailableDimension.replace(
                          "{dimensions}",
                          role.core_dimensions
                            .filter((d) => !d.satisfied)
                            .map(
                              (d) =>
                                t.glossary.dimensions[
                                  d.name as keyof typeof t.glossary.dimensions
                                ] ?? d.name,
                            )
                            .join(", "),
                        )}
                      </>
                    ) : null}
                    <span className="mt-0.5 block">
                      {t.profile.roles.partialNoPercentile}
                    </span>
                  </div>
                ))}
              </div>
            ) : null}
          </CardBody>
          <CardFooter className="space-y-2 text-subtle">
            {/* Spelt out rather than hidden in a tooltip. A role scored from
                60% of its definition is a different claim from one scored from
                all of it, and a reader comparing two rows cannot see that from
                the numbers. */}
            {[roles?.best, ...(roles?.alternatives ?? [])]
              .filter((role) => role?.is_limited && (role?.explanation ?? role?.caveat))
              .map((role) => (
                <p key={role!.key} className="text-[11px] leading-relaxed">
                  <span className="font-medium">
                    <RoleName role={role!.key} />:
                  </span>{" "}
                  {t.messages.role_coverage_explanation}
                </p>
              ))}
            <p>{t.profile.roles.meaning}</p>
          </CardFooter>
        </Card>
      </div>

      {roles?.best ? <WhyBestRole role={roles.best} /> : null}

      {/* The shape answers "what kind of player is this"; the bars above answer
          "how much of each". Neither replaces the other, and the radar is the
          one that shows a lopsided profile at a glance. */}
      {stats?.scores && stats.scores.length > 0 ? (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,380px)_1fr]">
          <IntelligenceRadar scores={stats.scores} />
          <div id="market-value" className={ANCHOR}>
            <MarketValueChart points={profile.market_value_history} />
          </div>
        </div>
      ) : (
        <div id="market-value" className={ANCHOR}>
          <MarketValueChart points={profile.market_value_history} />
        </div>
      )}

      <TransferHistory transfers={profile.transfers} />

      <Card id="performance" className="scroll-mt-20">
        <CardHeader
          title={t.profile.performance.title}
          description={
            <span className="flex items-center gap-1.5">
              {t.profile.performance.description}
              <Tooltip label={t.profile.performance.tooltipLabel}>
                {t.profile.performance.tooltip}
              </Tooltip>
            </span>
          }
        />
        <TableWrap className="rounded-none border-0">
          <Table>
            <THead>
              <TR>
                <TH>{t.profile.performance.metric}</TH>
                <TH numeric>{t.profile.performance.perNinety}</TH>
                <TH className="w-52">{t.profile.performance.inThisLeague}</TH>
                {/* A rank among 23 defenders and a rank among 752 are both
                    honest and are not the same claim. Showing only the first
                    lets a thin league read as a strong player.

                    The qualification is on the heading, not only in the
                    footer below: a reader who takes the number at face value
                    never reaches the footer. See `AllLeaguesLabel`. */}
                <TH numeric className="w-40">
                  <AllLeaguesHeading />
                </TH>
              </TR>
            </THead>
            <TBody>
              {metrics.map((metric) => (
                <TR key={metric.metric}>
                  <TD>
                    <span className="flex items-center gap-1.5">
                      {t.glossary.metrics[metric.metric as keyof typeof t.glossary.metrics] ??
                        metric.label}
                      {metric.lower_is_better ? (
                        <span className="text-[10px] text-subtle">
                          {t.profile.performance.lowerIsBetter}
                        </span>
                      ) : null}
                    </span>
                  </TD>
                  <TD numeric>{metric.value !== null ? f.decimal(metric.value, 2) : "–"}</TD>
                  <TD>
                    {metric.performance_percentile !== null ? (
                      <>
                        <PercentileBar
                          percentile={metric.performance_percentile}
                          lowerIsBetter={metric.lower_is_better}
                        />
                        {/* The rank in the distribution, kept for the metrics
                            where it differs from the performance one. "4% of
                            players are dispossessed less often" and "better
                            than 96% of players" are the same sentence; only
                            the second is read correctly at a glance, so it
                            leads - and the first is still here, named, for
                            anyone who wants the distribution itself. */}
                        {metric.lower_is_better && metric.percentile !== null ? (
                          <span className="mt-1 block text-[10px] text-subtle">
                            {t.profile.performance.byRawValue.replace(
                              "{percentile}",
                              f.ordinal(metric.percentile),
                            )}
                          </span>
                        ) : null}
                      </>
                    ) : (
                      <span className="text-xs text-subtle">
                        {metric.unavailable_reason ?? t.profile.performance.notAvailable}
                      </span>
                    )}
                  </TD>
                  {/* Oriented too, so the two columns on a row answer the same
                      question of two different populations. */}
                  <TD numeric className="text-xs text-muted">
                    {metric.global_performance_percentile !== null
                      ? f.ordinal(metric.global_performance_percentile)
                      : "–"}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </TableWrap>
        {stats?.context ? (
          <CardFooter className="block space-y-2">
            <ComparisonPopulation context={stats.context} />
            {stats.global_context ? (
              <p className="text-xs leading-relaxed text-subtle">
                {t.profile.performance.globalNote.replace(
                  "{population}",
                  f.count(stats.global_context.population_size),
                )}
              </p>
            ) : null}
            {/* WHAT THAT BIGGER POPULATION IS MADE OF.
                "Every loaded competition" reads as the wider game. Most of
                those competitions are a couple of matches old, so the second
                column is largely a rank against players who have barely
                started. That is a fact about time, not about strength - a
                league that began in August is not weaker than one that began
                in March - and it belongs beside the column it qualifies. */}
            {stats.global_context?.maturity_note ? (
              <p
                className={
                  stats.global_context.is_early_season
                    ? "text-xs leading-relaxed text-warning"
                    : "text-xs leading-relaxed text-subtle"
                }
              >
                {/* Composed from the figures the context carries, like the
                    note inside ComparisonPopulation: the API's own sentence
                    is English and only its numbers are wanted here. */}
                {t.components.comparison.maturityNote
                  .replace(
                    "{total}",
                    String(stats.global_context.competitions_in_population ?? 0),
                  )
                  .replace(
                    "{established}",
                    String(stats.global_context.competitions_established ?? 0),
                  )
                  .replace(
                    "{share}",
                    String(Math.round((stats.global_context.established_share ?? 1) * 100)),
                  )
                  .replace("{median}", String(stats.global_context.median_minutes ?? 0))}
                {stats.global_context.is_early_season
                  ? t.components.comparison.maturityEarly
                  : null}
              </p>
            ) : null}
          </CardFooter>
        ) : null}
      </Card>

      {stats?.context?.caveat ? (
        <Callout tone="warning" title={t.profile.performance.crossLeagueTitle}>
          {stats.context.caveat}
        </Callout>
      ) : null}

      <section id="similar" className="scroll-mt-20 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold">{t.profile.similar.title}</h2>
          <ButtonLink href={`/similar?player=${player.player_id}`} variant="secondary" size="sm">
            {t.profile.similar.open}
          </ButtonLink>
        </div>

        {similar && similar.results.length > 0 ? (
          <>
            <TableWrap>
              <Table>
                <THead>
                  <TR>
                    <TH>{t.profile.similar.player}</TH>
                    <TH numeric>{t.profile.similar.age}</TH>
                    <TH>{t.profile.similar.club}</TH>
                    <TH>{t.profile.similar.bestRole}</TH>
                    <TH numeric>{t.profile.similar.similarity}</TH>
                    {adjusted ? (
                      <TH numeric>
                        <span className="inline-flex items-center gap-1">
                          {t.similarity.table.ranked}
                          <Tooltip label={t.similarity.notes.rankedTitle}>
                            {t.similarity.notes.rankedBody}
                          </Tooltip>
                        </span>
                      </TH>
                    ) : null}
                    {/* A similarity of 92 from six shared features and one
                        from eleven are not the same claim, and they look
                        identical as a single number. The dedicated page has
                        said so for a while; this table did not, which meant
                        the profile was the less honest of the two. */}
                    <TH numeric>{t.profile.similar.shared}</TH>
                    <TH numeric>{t.profile.similar.featureCoverage}</TH>
                    <TH numeric>{t.profile.similar.value}</TH>
                  </TR>
                </THead>
                <TBody>
                  {similar.results.map((entry) => (
                    <Fragment key={entry.player.player_id}>
                      <TR interactive>
                        <TD>
                          <Link
                            href={`/players/${entry.player.player_id}`}
                            pendingLabel={t.common.states.loading}
                            className="font-medium transition-colors hover:text-accent"
                          >
                            {entry.player.name}
                          </Link>
                          {!entry.comparable_strength ? (
                            <span className="mt-0.5 block">
                              <Badge tone="warning">{t.profile.similar.differentStrength}</Badge>
                            </span>
                          ) : null}
                        </TD>
                        <TD numeric>{entry.player.age ?? "–"}</TD>
                        <TD className="whitespace-nowrap">{entry.player.club ?? "–"}</TD>
                        <TD className="whitespace-nowrap text-muted">
                          {entry.player.best_role_key ? (
                            <RoleName role={entry.player.best_role_key} />
                          ) : (
                            (entry.player.best_role ?? "–")
                          )}
                        </TD>
                        <TD numeric className="font-medium">
                          {Math.round(entry.similarity)}
                          <span className="mt-0.5 block text-[10px] font-normal text-subtle">
                            {t.profile.similar.indexNotPercent}
                          </span>
                          {/* And, at the same size as the index, what it
                              rests on when that is thin. A 99 printed large
                              beside a small grey "55%" reads as "99, with a
                              footnote". */}
                          {entry.coverage_band === "limited" ||
                          entry.coverage_band === "very_limited" ? (
                            <span className="mt-1 block font-normal">
                              <Badge tone="warning">{t.profile.similar.limitedEvidence}</Badge>
                            </span>
                          ) : null}
                        </TD>
                        {adjusted ? (
                          <TD numeric className="font-medium">
                            <span
                              title={apiMessage(t, f, entry.ranking_note_message) ?? undefined}
                            >
                              {Math.round(entry.ranking_similarity ?? entry.similarity)}
                            </span>
                            {entry.evidence_weight != null && entry.evidence_weight < 1 ? (
                              <span className="mt-0.5 block text-[10px] font-normal text-subtle">
                                {t.similarity.table.seasonShare.replace(
                                  "{pct}",
                                  String(Math.round(entry.evidence_weight * 100)),
                                )}
                              </span>
                            ) : null}
                          </TD>
                        ) : null}
                        <TD numeric className="whitespace-nowrap text-muted">
                          {entry.shared_features} / {entry.expected_features}
                        </TD>
                        <TD numeric className="whitespace-nowrap">
                          {/* The band in words, not in a tooltip. A similarity
                              of 99 beside a bare "55%" gets read as 99%
                              certain; beside "Limited coverage" it reads as
                              what it is - a confident answer to a narrower
                              question. */}
                          <span
                            className={
                              entry.coverage_band === "high" || entry.coverage_band === "good"
                                ? "text-muted"
                                : "text-warning"
                            }
                          >
                            {Math.round(entry.feature_coverage_pct)}%
                          </span>
                          <span
                            className={
                              entry.coverage_band === "high" || entry.coverage_band === "good"
                                ? "mt-0.5 block text-[10px] text-subtle"
                                : "mt-0.5 block text-[10px] text-warning"
                            }
                          >
                            {t.glossary.coverageBands[
                              entry.coverage_band as keyof typeof t.glossary.coverageBands
                            ] ?? entry.coverage_label}
                          </span>
                        </TD>
                        <TD numeric>
                          {entry.player.market_value_eur !== null
                            ? f.euro(entry.player.market_value_eur)
                            : "–"}
                        </TD>
                      </TR>
                      {/* The breakdown belongs to the row above it, so the
                        divider between them is suppressed. Collapsed it is
                        one line; a reader who wants to know why the index
                        came out where it did opens it. */}
                      <TR className="border-t-0!">
                        <TD colSpan={adjusted ? 9 : 8} className="pt-0">
                          <SimilarityBreakdown entry={entry} targetName={player.name} />
                        </TD>
                      </TR>
                    </Fragment>
                  ))}
                </TBody>
              </Table>
            </TableWrap>
            <p className="text-[11px] leading-relaxed text-subtle">
              {t.similarity.notes.meaning}
            </p>
          </>
        ) : (
          <EmptyState
            title={t.profile.similar.emptyTitle}
            description={t.profile.similar.emptyDescription}
          />
        )}
      </section>
    </div>
  );
}

async function WhyBestRole({ role }: { role: Score }) {
  const t = await getDictionary();
  const f = await formatters();
  const components = [...role.components].sort(
    (a, b) => (b.contribution ?? 0) - (a.contribution ?? 0),
  );
  return (
    <Card>
      <CardHeader
        title={t.profile.whyRole.title
          .replace("{role}", roleLabel(t, role.key))
          .replace("{score}", role.score !== null ? String(Math.round(role.score)) : "–")}
        description={t.profile.whyRole.description}
      />
      <TableWrap className="rounded-none border-0">
        <Table>
          <THead>
            <TR>
              <TH>{t.profile.whyRole.component}</TH>
              <TH numeric>{t.profile.whyRole.percentile}</TH>
              <TH numeric>{t.profile.whyRole.weight}</TH>
              <TH numeric>{t.profile.whyRole.contributes}</TH>
            </TR>
          </THead>
          <TBody>
            {components.map((component) => (
              <TR key={component.metric}>
                <TD>
                  {componentName(t, component.metric, component.label)}
                </TD>
                <TD numeric>
                  {component.percentile !== null ? f.decimal(component.percentile, 1) : "–"}
                </TD>
                <TD numeric className="text-muted">
                  {Math.round(component.weight)}%
                </TD>
                <TD numeric className="font-medium">
                  {component.contribution !== null ? f.decimal(component.contribution, 1) : "–"}
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
      </TableWrap>
      {/* Configured prose, keyed by role in player_roles.yaml. The English
          is read straight out of that file into the dictionary, so the two
          cannot drift; the API still sends it and is the fallback. */}
      {role.caveat ? (
        <CardFooter>
          <span className="text-warning">
            {t.glossary.roleCaveats[
              role.key as keyof typeof t.glossary.roleCaveats
            ] ?? role.caveat}
          </span>
        </CardFooter>
      ) : null}
    </Card>
  );
}

function Sep() {
  return (
    <span aria-hidden className="text-subtle">
      ·
    </span>
  );
}
