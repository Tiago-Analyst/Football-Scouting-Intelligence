# Methodology

How every number on this site is produced, and what each one does and does not
claim. Specification sections 7 to 16 and 25 govern this document; where it and
`docs/specification.md` disagree, the specification wins.

This is the written methodology. `docs/architecture.md` records *why* each
decision was made and what was measured to support it; this records *what the
numbers mean*. The `/methodology` page on the site is the reader-facing version
of the same content.

---

## What the platform is claiming

Every figure here describes **statistical profile**, not player quality.

A role score of 91 says a player's statistical profile resembles that role's
profile, measured against a stated comparison population. It does not say the
player is good, that a club should sign them, or that they would perform the
same elsewhere. The specification is explicit (engineering rules 20 to 22):

- Analytical scores are never described as objective player quality.
- The Similarity Index is never described as a probability.
- Transfermarkt market value is never described as an expected transfer fee.

Nothing on the site attempts to measure what a player *would* do. It measures
what the recorded data says they *did*, ranked against comparable players.

---

## Data sources

| Source | Supplies | Status |
| --- | --- | --- |
| FootyStats API | Player performance statistics | **Connected and live.** Profiled from real responses; 36 metrics mapped, each with recorded evidence. |
| Transfermarkt public dataset | Identity, club, age, nationality, foot, height, position, market value, transfers, contract expiry | Ingested from `dcaribou/transfermarkt-datasets`. Never scraped. |
| Mock provider | Fabricated demo data covering every metric | `APP_MODE=demo` only, for local work, and labelled as fabricated on every page. |

The two are joined by identity resolution, which matches a FootyStats player to
a Transfermarkt one on name, date of birth, nationality and club together -
never on name alone. Its outcome counts are published in
[`identity_resolution_footystats.md`](identity_resolution_footystats.md).

**Every mapped FootyStats field rests on a recorded response.** A person writes
the mapping in `config/footystats_mapping.yaml` against responses the profiler
captured, and a CI gate refuses a mapping with no evidence behind it. The
current state is generated rather than described here, so it cannot drift:

- [`footystats_provider_status.md`](footystats_provider_status.md) — every
  metric, its field, and what established it. 24 verified arithmetically, 10
  observed, 2 derived, 8 unavailable.
- [`config_availability.md`](config_availability.md) — what the role, score and
  similarity definitions ask for against what the provider grants.

Any feature depending on an unverified field stays switched off rather than
being fed a substitute.

Two Transfermarkt attributes the specification expected turned out not to exist
in the dataset, and are reported as absent rather than approximated:
secondary nationality, and transfer type.

### Which minutes a per-90 divides by

Not one figure for all of them. FootyStats carries two minute counts and uses
different ones for different statistics, and this was established by
reproducing the provider's own published per-90 fields rather than by
assumption:

| Metric family | Denominator |
| --- | --- |
| Goals, assists, goals conceded | Minutes played |
| Shots, xG, xA, passes, tackles, interceptions, and the rest of the detailed feed | Detailed recorded minutes |

The evidence, metric by metric, is in
[`footystats_denominator_validation.md`](footystats_denominator_validation.md).
A metric with no provider per-90 to test against is routed by which feed its
total comes from and marked inferred rather than confirmed.

**Recorded minutes can exceed minutes played.** It happens in real responses,
and the provider's detailed rates reproduce against the larger figure, so the
raw values are preserved rather than clamped. Where that occurs, the profile
shows the coverage as "100%+" with a provider-discrepancy note instead of an
impossible percentage.

---

## Sample size

A per-90 figure from 200 minutes and one from 3,000 minutes look identical on
screen. They are not equally reliable, and the difference is always shown.

**All players with valid statistical data are included. Minutes do not
determine eligibility.** Sample labels indicate how much playing-time evidence
supports a player's per-90 profile; they never exclude anybody from search,
percentiles, role scores, similarity, replacement or recruitment.

| Minutes | Band | What it means |
| --- | --- | --- |
| ≥ 900 | Established sample | About ten full matches. Per-90 figures are reasonably settled. |
| 450–899 | Developing sample | Enough football to read a direction from, though the rates still move. |
| 180–449 | Low sample | One goal or tackle moves a rate noticeably. |
| < 180 | Very low sample | Close to a single passage of play multiplied up. Read it as what happened, not as a rate the player sustains. |

The one requirement is arithmetic rather than editorial: a per-90 needs minutes
to divide by. A player with no minutes behind a metric has no rate for it, and
that metric reads N/A. Nothing is invented to fill the gap, and a zero
denominator never becomes a zero rate.

There is no default minutes filter anywhere in the product. Search and
recruitment both offer one, set to nothing, for a user who wants to impose a
floor of their own.

All calculations use actual minutes played, never appearances as a proxy — and
which minutes, for which metric, is settled in
[the denominator validation](footystats_denominator_validation.md) rather than
assumed.

---

## Derived metrics

Season totals are converted to rates and ratios. Two rules govern all of them:

**Absence propagates.** If an input is missing, the result is missing. A metric
whose source did not supply it is `None`, never `0` — the difference between
"the player did none" and "we do not know" is never collapsed.

**A zero denominator yields nothing.** A player with no attempted passes has no
pass completion percentage. Reporting 0% would say something false about them.

The full list of canonical inputs and derived outputs, with units and which are
inverted, is in `docs/data_dictionary.md`, which is generated from the code.

---

## Percentiles

A raw per-90 figure means little without knowing what is normal for the
position and the competition. Every metric is therefore converted to a
percentile within a stated population.

**Mid-rank percentiles.** Where players tie, all tied players receive the mid
rank rather than the best or worst of the tied block. Ranking them by row order
would invent a distinction the data does not support.

**Position-scoped.** Percentiles are computed within a position group (`GK`,
`CB`, `FB_WB`, `DM`, `CM`, `AM`, `WINGER`, `FORWARD`). Comparing a centre-back's
tackle numbers against a forward's produces a number that looks meaningful and
is not. A player whose position group is unknown is excluded, because there is
no population to rank them against.

**A minimum population.** Below ten comparable players, no percentile is
produced. A "90th percentile" among six players is noise.

**Three contexts**, each stated wherever a percentile is shown:

1. Position + competition + season — the primary context
2. Position + a selected group of competitions
3. Position + every covered competition

The comparison population is never hidden. Section 25 requires it to be
visible, and a rank without one cannot be interpreted.

### The limitation that matters most

> **Cross-league percentiles do not currently account for differences in
> competition strength.**

A 90th-percentile figure in a weaker competition is not equivalent to the same
figure in a stronger one. No league-strength coefficient has been invented to
paper over this, because inventing one would replace a visible limitation with
an invisible fabrication. A competition-strength model may be added later; until
it exists, this caveat travels with every cross-league comparison the site
shows.

### The second limitation, which is about time rather than strength

> **An all-leagues population is mostly made of seasons that have barely
> started.**

Measured against production on **30 October 2026**, per position group: of 42
to 43 competitions, between **nine and seventeen** contain a player who has
reached the established-sample threshold (>=900 minutes), and **55% to 83% of the population** comes
from the rest. The median player in an all-leagues population has between 299
and 540 minutes — three to six matches.

| Position group | Competitions | With established sample (>=900 min) | Share from the rest | Median minutes |
| --- | --- | --- | --- | --- |
| Goalkeepers | 43 | 17 | 55% | 540 |
| Centre-backs | 43 | 15 | 64% | 457 |
| Full-backs and wing-backs | 43 | 12 | 73% | 441 |
| Defensive midfielders | 43 | 11 | 73% | 439 |
| Central midfielders | 42 | 10 | 76% | 444 |
| Attacking midfielders | 42 | 9 | 80% | 363 |
| Wingers | 42 | 10 | 79% | 359 |
| Forwards | 43 | 9 | 83% | 299 |

The spread is not noise. Whether a competition counts as established is
measured inside the position group, and goalkeepers accumulate minutes fastest
because they are the least rotated; forwards slowest. So the same all-leagues
rank is a thinner comparison for a forward than for a goalkeeper, which is the
opposite of what a single figure for the whole dataset would suggest.

These figures move with every generation. They are dated because an undated
measurement in a document is indistinguishable from a claim, and this
paragraph previously read "nine of 44 competitions … 82% of the players" long
after the data had stopped saying so.

This is not a strength question and must not be confused with one. A league
whose season began in August is not weaker than one that began in March; it has
simply played less. Treating the two as the same mistake would be exactly the
invented coefficient the section above refuses.

**The percentile is left alone.** It is an honest rank within the population it
names, and changing its arithmetic to compensate would mean either excluding
competitions — hiding players the product promises to include — or weighting
the population by minutes, which is a model of the game nobody has validated.

What was missing was any way to know what the population is made of. Every
comparison context now carries it: how many competitions contributed, how many
have played enough of their season for a full-season figure to be possible at
all, what share of the population those account for, and the median minutes
behind the figures being ranked. The sentence appears beside the number
wherever a population spans more than one competition and they have not all
played enough.

It is **measured from the population, not configured**, so it cannot go stale:
as seasons progress the figures move on their own, and when every competition
has played enough the note stops appearing by itself.

The threshold for "has played enough" is the existing Established Sample
figure of 900 minutes, borrowed rather than invented.

---

## Intelligence scores

Eight composite 0–100 scores describing a facet of play: ball progression, ball
security, chance creation, defensive activity, duel dominance, 1v1 threat, goal
threat, and finishing.

**Components become percentiles before they are weighted.** This is not
stylistic. Progressive passes per 90 runs roughly 0–12 while pass completion
runs 0–100; weighting the raw values would let one metric dominate purely
because of its unit.

**Inversion is automatic.** Metrics where a lower value is better — dispossessed,
dribbled past, fouls committed, goals conceded — are inverted when they enter a
score. Configuration must therefore never list a separate "inverse" metric; it
would be inverted twice.

**Full coverage is required.** A score is produced only when every component is
available. A score quietly assembled from whichever components happened to be
present would be a different score wearing the same name.

**Every score is decomposable.** The component percentiles and their
contributions are returned with the total, because a ranking that cannot be
interrogated is not usable by a recruitment department.

Weights live in `config/intelligence_scores.yaml`, so changing one is a
configuration review rather than a code change.

### `aerial_presence_score`

The specification lists nine intelligence scores in its data model (section 5)
but defines the weights for only eight (section 9). The ninth,
`aerial_presence_score`, is **not implemented**. Inventing weights for it would
have produced a score with no stated basis. It is documented as undefined rather
than filled in.

### Finishing is the noisiest score

Finishing is reported, and reported with a caveat. Finishing figures are volatile,
overperformance against expected goals tends to regress, and sample size matters
more here than anywhere else on the site. The score is not a measure of finishing
ability.

---

## Player roles

Fifteen roles across the position groups. A role score measures how closely a
player's statistical profile resembles that style of play.

It is **not** a probability, **not** player quality, and **not** a scouting
grade. That sentence is returned by the API alongside the score, so it cannot be
separated from the number in the interface.

Roles are computed exactly like intelligence scores — percentiles first, then
weights — and their components may be whole intelligence scores as well as
individual metrics. A role that cannot be computed is **excluded, not scored
zero**: zero would place a player at the bottom of a ranking for a role nobody
could evaluate.

Definitions live in `config/player_roles.yaml`.

### Best role

Every compatible role is scored, and the strongest is shown with its
alternatives. A player's best role is the profile they most resemble, not the
position they should play.

**A measured caveat.** Roles with flatter weight distributions produce
compressed score ranges — the correlation between weight concentration and score
spread was measured at +0.76. A role that spreads its weight across many
components will rarely produce extreme scores, so scores are not directly
comparable *between* roles. They are comparable between players within one role.

---

## Statistical similarity

Position-specific feature vectors, compared by cosine similarity.

**Percentiles, not z-scores.** Both were implemented and compared; percentile
representation proved more stable, chiefly because it is not distorted by the
long right tails common in football counting statistics.

**Vectors are centred.** Cosine similarity on uncentred percentile vectors would
find almost everyone similar to almost everyone, since all values sit in 0–100
and every vector points into the same corner of the space.

**Raw percentiles, not oriented ones.** Similarity asks "do these players do the
same things", not "are they both good". Orienting the values so higher is always
better would make two players similar for having similar *quality* rather than a
similar *profile*.

**Opposed profiles map to 0, not to the midpoint.** A negative cosine means the
profiles point in opposite directions; reporting that as 25 out of 100 would
suggest mild similarity where there is none.

The result is a **Statistical Similarity Index**, 0–100. It is never described as
a probability.

Cosine similarity ignores magnitude, which means a player with a similar shape
but a lower overall level scores highly. That is reported rather than hidden: the
profile-strength ratio is returned with each result.

---

## Recruitment and replacement

**Recruitment fit** keeps its dimensions separate — performance, age, market,
contract — and always shows them individually. An overall figure, where shown,
is not presented as objective truth.

**Replacement scoring** combines statistical similarity (55%), role fit (30%)
and market fit (15%). Where no budget is given, market fit has nothing to
measure: it is dropped and the remaining weights renormalise, rather than
scoring a player against a budget nobody set.

**Market opportunities** are labelled *potential market opportunities*, never
"undervalued". No validated valuation model exists here, and claiming a player is
undervalued without one would be an assertion the data cannot support. Each
result states why it was surfaced.

---

## Data quality

Automated checks run against the loaded database and are recorded, so that a
check which passed and a check which never ran are distinguishable. Results are
published at `/data-quality`.

Coverage is judged **within a position group**. Judging it across the whole squad
reported goalkeeping metrics as sparse at 12%, which is not a data problem — it
is the proportion of players who are goalkeepers. A check that cries wolf on
correct data gets ignored.

The cost of an absent metric is **measured** rather than declared: blanking one
canonical metric and observing which derived metrics stop computing gives the
real dependency, from the code that implements it. This is how the site can state
which features an absent metric would disable.

Those checks describe the *data*. They do not assess whether a metric measures
what its name suggests, and they cannot establish that a ranking is correct —
only that the figures behind it are present and self-consistent.

---

## When a provider contradicts itself

Real FootyStats data contains a player with one shot and two shots on target.

One of those two numbers is wrong and there is no way to tell which. Keeping
either would be choosing one at random and then presenting the guess as
measurement, and a shot accuracy of 200% would follow that player through every
percentile and score built on it.

Both become unknown, which is the only thing actually known about them. It is
the "absent is not zero" rule reaching its natural end: **a contradicted figure
is not a small figure, it is no figure.**

Every containment pair the database constrains is checked before the write, and
each violation is counted and reported by the load rather than absorbed - a
provider contradicting itself often is a mapping to re-examine, not noise. In
the current data it happens once in 1,516 rows, which is reassuring about the
mapping rather than alarming about the provider.

## Identity resolution

FootyStats and Transfermarkt identifiers cannot be assumed to match, and players
are never joined on name alone.

Matching combines normalised name, date of birth, nationality and club, and
every mapping records the method used, a confidence score, and whether a person
confirmed it. Below the confidence threshold nothing is matched automatically;
those pairs go to manual review instead.

**Measured**, against a shadow source built by perturbing real records: 100%
precision and 86% recall. Precision was prioritised deliberately — a wrong match
merges two careers into one player and corrupts every figure derived from them,
while a missed match leaves a player absent and obviously so.

Full detail is in `docs/identity_resolution.md`.

## Inferred position groups

A player the identity step could not match to Transfermarkt carries only
FootyStats' coarse label, and without a position group cannot be ranked. For two
of those labels the group is **estimated**; every other such player is still left
out of the site.

| Label | Estimated as | Measured on players not seen in training |
| --- | --- | --- |
| Defender | Centre-back or full-back | 94.6% (168 players); 96.2% where the model is 80% sure, covering 95% of them |
| Forward | Centre-forward or winger | 87.0% (92 players); 92.6% where the model is 80% sure, covering 88% of them |
| Midfielder | **not estimated** | 61% - four groups, too uncertain |

The model is a linear discriminant on twelve per-90 rates (crosses, clearances,
aerial duels won, tackles, interceptions, blocks, dribbles, dispossessions, key
passes, passes, shots, fouls drawn), fitted on players whose group Transfermarkt
gave. A player is placed only with 900 or more recorded minutes, every rate of
the model present, and at least 80% confidence.

FootyStats leaves a rate out when it is zero, so a centre-back who never crosses
has no crosses figure. Such a player is read by a second model fitted without the
missing rates, never by guessing the rate as zero:

| Label | Without | Measured on players not seen in training |
| --- | --- | --- |
| Defender | crosses, dispossessions (10 rates) | 94.1% (202 players); about 97% where 80% sure, covering 91% of them |
| Forward | blocks (11 rates) | 88.7% (133 players); 92.3% where 80% sure, covering 88% of them |

The richest model the player has every rate for decides, and an unsure answer
does not fall through to a poorer one. Models with six and seven rates were
measured too and are not used: they covered fewer players and were no more
accurate. About 90 players on 2 December 2026 are placed this way that the
twelve-rate model could not place (estimated on the training weights, not
counted in the site).

An estimated player is **ranked against the population of the group they were
placed in and is not counted in it**: the same applies to the role-fit
distribution. About one estimate in twenty is wrong, and a wrong one inside the
population would move the percentile of every real member. The site marks such a
player ("inferred") on the profile and in lists, and the API says so in
`position_group_inferred` and `position_inference_confidence`.

Limits, stated because the numbers above are not a guarantee: the test sets are
small (about ±3.5 points for defenders and ±7 for forwards); the training players
come from leagues Transfermarkt covers, so accuracy elsewhere was not measured;
and it was trained early in a season. The weights and how they were measured are
in `config/position_inference.yaml`; re-measure before changing them.

---

## Data freshness

The analytical view is assembled from PostgreSQL once per process. A load that
runs while the API is up does not reach it, and `/health` reports that rather
than serving older figures under a current timestamp.

`/data-quality` shows when each source last recorded a load, and flags a source
that has not been refreshed in over a week.

---

## How the published numbers are checked

Every percentile, intelligence score and role score is recomputed from the raw
season totals by code that does not call the analytics engines, and the two
answers are compared. A disagreement fails the scheduled pipeline.

This matters more than an ordinary test because the failure it guards against is
silent. A percentile computed against the wrong comparison population, or a
per-90 divided by the wrong minutes, produces a number that looks exactly like a
correct one. Nothing downstream can tell, and neither can a reader.

The recomputation is deliberately naive - it counts comparisons one at a time
where the engine bisects a sorted list - so that the two cannot share a mistake.
`docs/analytics_validation.md` shows the working for every check.

## Ages and contract windows are measured from today

Not from a fixed reference date. That was pinned to 1 January 2027 so demo data
produced stable ages, and against real data it displayed 28% of players a year
older than they were.

A contract recorded as already expired is not treated as "expiring soon". The
record says the player's deal ran out before today, which means either they
re-signed and the dataset has not caught up or they left the club - and neither
is a statement about a contract about to end.

## Market history comes from the load, not from a second source

Valuation history and transfers are read from the same database as every other
figure. They used to be fetched from the Transfermarkt snapshot at request
time, which meant the page could disagree with the data it was loaded from.

Market fit is affordability against a stated budget, not value for money: a
cheaper player fits a fixed budget better, and that says nothing about whether
they are worth it.

## Comparison populations pool a season, not a provider's season id

A percentile compares a player with others in the same position group and the
same season. "The same season" is the season in the real world, taken from its
starting year - not the identifier the provider gave it.

This matters because FootyStats issues a separate season id for every
competition. Grouping on it put each league in its own population, so a
cross-league comparison silently became a within-league one, and the
strength-difference caveat correctly never appeared because no cross-league
comparison was happening.

Cross-league percentiles still do not account for differences in competition
strength, and the caveat travels with every one of them.

## Fabricated data is never mixed with real data

The demo universe exists so the site can be run locally without provider
credentials, and it must not sit in the same database as real data.

Percentiles would survive it - they are scoped to a competition, and no
fabricated player shares one with a real player. Similarity does not: comparing
across leagues is the point of it, so every loaded player is a candidate. With
both present, four in five of the similar players suggested for a real
footballer were invented, at indices high enough to look convincing.

This is enforced as a data quality failure rather than left to discipline.

## Where this departs from the specification: tackles

The specification defines Defensive Activity as `Successful Tackles /90 35%,
Interceptions /90 35%, Blocks /90 15%, Duels Won /90 15%`, and four roles weight
successful tackles directly.

FootyStats declares a successful-tackles field and never populates it - non-null
in none of the 10,464 sampled records that carry the key. Tackles **attempted**
is supplied and complete.

Withholding everything that depended on it cost three intelligence scores and
six roles. Using attempts instead costs two scores and two roles. The project
owner chose attempts, and the deviation is declared rather than absorbed:

- **What changed.** `successful_tackles_per90` is replaced by `tackles_per90` in
  the Defensive Activity score and in Defensive Stopper, Ball-Winning
  Midfielder and Box-to-Box Midfielder.
- **Where it no longer applies.** The Defensive Full-Back does not substitute.
  Its specification was amended to name `Tackles Attempted /90` directly, at a
  weight chosen for what attempts measure, because the substitute had been
  inheriting the 25% set for winning the ball - and a validation audit found it
  carrying 41% of one player's realised score. See the rule below.
- **What it costs.** Attempts are not successes. A player who tackles often and
  fails often now reads the same as one who succeeds. That is defensible for a
  score whose own definition is "volume of defensive actions"; it is a weaker
  proxy inside the roles, where the component stands for winning the ball back.
- **Where it is visible.** Every affected score and role carries a caveat saying
  so, and the caveat travels with the number through the API to the page. It
  cannot be read without it.

This is the one place the platform measures something other than what the
specification names. It is recorded here, in the two configuration files, and on
every figure it touches - which is the difference between a documented
adaptation and the silent substitution the project forbids.

### Role validity: Full, Partial and Unavailable

Metric Coverage answers *how much of the configured role definition is
measurable*. Core Validity answers *whether the defining football concepts of
the role are measurable at all*. They are different questions and are never
conflated: a percentage cannot distinguish periphery missing from a defining
component being absent.

A Partial role keeps its Raw Role Fit and publishes no Role Fit Percentile,
because a percentile ranks a score among others measured the same way and a
partial score was not. The missing concept is named rather than left to be
inferred. `docs/role_validity.md` has the full account, the classification of
all fifteen roles against the validation sample, and the one limitation this
model does not yet fix.

### The rule a substitution follows

A substitution is an **alternative**, never an equivalence. Two mappings are
kept apart:

- **Equivalent canonical mapping.** The provider's field is the same football
  concept under a different name. It carries the weight the specification set,
  because nothing about the measurement has changed.
- **Alternative or proxy metric.** The provider cannot supply the concept, and
  something related is scored instead. Tackles attempted for tackles won is
  this kind: one counts how often a player goes for the ball, the other how
  often he gets it, and reading the first as the second flatters a defender who
  dives in while punishing one who picks his moment.

A proxy used in role scoring must have **its own weight**, chosen for what it
actually measures and written into the specification; a **stated reason** for
why it stands where it does; and the **caveat and coverage treatment** that go
with weaker evidence. It must not inherit the weight of the thing it replaces,
which is what the Defensive Full-Back did until its specification was amended.

`test_a_proxy_never_keeps_the_weight_of_what_it_replaces` enforces this. Any
role still scoring a proxy at the original weight has to be named in
`ROLES_STILL_ON_A_PROXY_WEIGHT`, so each one is a decision somebody made
rather than a default nobody noticed.

**That list is now empty.** The Defensive Stopper, Ball-Winning Midfielder and
Box-to-Box Midfielder specifications have been corrected to name
`Tackles Attempted /90` at the weights they already used. Simulation over 245
production players showed no case for reweighting them - the Defensive Stopper
sits at 34% mean realised dominance and the Box-to-Box at 25%, against the
41.8% that justified changing the Defensive Full-Back, and every candidate
reweighting made the Box-to-Box worse. So the weights stand and only the
naming was wrong: a reader was told these roles measure tackles won when they
measure how often a player goes for the ball.

The Defensive Activity INTELLIGENCE SCORE still substitutes, and is the case
left open.

Missing stays different from zero throughout. A football concept the provider
cannot supply is never silently replaced.

**Still withheld, because nothing honest replaces them:** Ball Progression and
Ball-Playing Centre Back and Deep-Lying Playmaker (progressive passes), and Duel
Dominance (aerial duels attempted). Aerial duels *won* is supplied, but a win
count without an attempt count gives no win rate, and passes attempted is not
progressive passing.

## Scores and roles the data cannot support

Two of the eight intelligence scores and two of the fifteen roles are not
produced at all, because FootyStats does not supply an input they are defined
on and no honest replacement exists.

| Withheld | Missing input |
| --- | --- |
| Ball Progression (score) | progressive passes |
| Duel Dominance (score) | aerial duels attempted |
| Ball-Playing Centre Back | progressive passes, aerial duels attempted |
| Deep-Lying Playmaker | progressive passes |

Five further features depended on successful tackles and are produced from
tackles attempted instead, under the declared deviation above.

They are withheld rather than computed from what remains. A score built from a
subset is not comparable with one built from the whole, and publishing both
under one name would hide that.

**Nothing is substituted for them.** Tackles attempted is available and is not
successful tackles; aerial duels won is available and does not give the win
rate without the attempt count. Filling either gap with its neighbour would
change what the number means while leaving its label intact, which is the one
failure this project treats as worse than having no number.

`docs/derived_metric_coverage.md` is regenerated from the loaded data and lists
the current state, separating what the provider withholds permanently from what
is only waiting on more data.

## Summary of stated limitations

Collected here so none of them depends on a reader finding the right page.

1. Cross-league percentiles are not adjusted for competition strength.
2. Finishing metrics are noisy and overperformance regresses.
3. Basic goalkeeper statistics are heavily team-context dependent; without
   post-shot expected goals, elite shot-stopping cannot be inferred.
4. Role scores are comparable between players within a role, not between roles.
5. Similarity ignores magnitude: a similar shape at a lower level scores highly.
6. Market value is Transfermarkt's estimate, not an expected transfer fee.
7. Eight configured FootyStats metrics are unavailable from the provider and
   return N/A rather than a substitute; see
   [`config_availability.md`](config_availability.md) for which definitions
   that affects.
8. `aerial_presence_score` is specified but undefined, and is not implemented.

## Open points for a future methodology audit

Found on 21 December 2026 while measuring a data refresh. Nothing has been
changed; both behaviours are correct under the rules above and both make results
jump for reasons unrelated to the player.

Method: the analytical view was built twice from the same rows, changing only one
player's position group (an attacking midfielder with 25 minutes, moved to
winger). Data: local FootyStats load plus the Transfermarkt snapshot.

### A. The 10-player threshold is a cliff

A competition population below 10 is replaced by all competitions. It is counted
per metric, not per position group.

- Bundesliga wingers had 9 players with fouls committed per 90, so they were
  ranked against all leagues (541). The move made it 10 and they were ranked
  against the Bundesliga alone: one percentile went from 74.5 to 45.0, the
  largest change being 29.5 points (9 players, one metric).
- Of 122,492 percentiles, 21% use the all-leagues fallback and 5% sit in an own
  league population of exactly 10, one departure away from switching.
- There is no minutes floor: the 25-minute player counted towards the threshold.

To evaluate: a gradual blend near the threshold; a minutes floor for membership
of a population; showing which population produced each number.

### B. The best role is chosen with no margin

The best role is the one with the highest role-fit percentile. Three players who
did not change position changed best role after that single move:

| Player's case | Gap before | Why it flipped |
|---|---|---|
| winger, another league | 0.05 | the global distribution of the second role moved |
| attacking midfielder, another league | 0.11 | the same |
| attacking midfielder, same league | 0.64 | his group lost one player |

Of 2,596 players with at least two roles, 166 (6%) have the top two within 1
point and 41 within 0.2.

To evaluate: presenting near-equal roles as equivalent; a margin before the best
role changes.
