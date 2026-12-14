# CRIVO — Football Recruitment Intelligence

A football scouting and recruitment intelligence platform: contextual
percentiles, player role fit, statistical similarity, recruitment profiles and
market analysis, built on top of performance and market data.

> **Current status: every phase that is code is complete, running on real
> data.**
> Player search, profiles with percentiles and role fit, statistical
> similarity, a recruitment profile builder, replacement finder, market
> opportunities, authentication and shortlists. Performance data comes from
> FootyStats and market data from the public Transfermarkt dataset, both
> refreshed on their own schedules.
> `APP_MODE=demo` still runs the whole site on a generated dataset for local
> work, and labels it as such.

## Current state, stated plainly

| Area | Status |
| --- | --- |
| Next.js → FastAPI → PostgreSQL request path | Working, verified |
| Database migrations (Alembic) | Working, baseline applied |
| Design system and site shell | Working, all routes navigable |
| Website pages | Working on real data — search, profiles, similarity, recruitment |
| Analytical schema (`dim_player`, `fact_*`) | Working — 9 tables, 96 CHECK constraints |
| Loading into PostgreSQL | Working — transactional, idempotent, self-checking |
| Serving from PostgreSQL | Working — the API reads the database, not providers |
| Scheduled data pipeline | Working — both sources on their own cadence, verified before publishing |
| Production readiness | Working — posture checked, not merely intended |
| Accessibility and SEO | Working — audited on every route, in CI |
| Canonical model and provider abstraction | Working, tested |
| Mock performance provider | Working — 1,728 demo players |
| Transfermarkt ingestion | Working — schema profiled, 2 attributes confirmed absent |
| Market data model and providers | Working, tested |
| Identity resolution | Working — 100% precision, 86% recall, measured |
| Derived metrics (per-90, ratios, score utilities) | Working, tested |
| Contextual percentiles (3 scopes) | Working, tested |
| Intelligence scores (8 of 9) | Working — `aerial_presence` undefined in spec |
| Player roles (15) | Working — all reachable, decomposable |
| Statistical similarity | Working — percentile representation, measured |
| Authentication (accounts + sessions) | Working — Argon2id, server-side sessions |
| Sign-in, registration and account pages | Working — server actions, no JavaScript required |
| Shortlists (save, note, compare, export) | Working — owner-scoped, tested |
| Data quality reporting | Working — measured feature impact, published |
| FootyStats validation apparatus | Working — probe, profiler, mapping gate |
| FootyStats field validation | Done — 36 metrics mapped, each with recorded evidence |
| `FootyStatsProvider` | Working — reads the verified mapping, over the competitions `config/competitions.yaml` lists |
| FootyStats ingestion | Working — resumable snapshots, load reads from disk |

### Current data sources

| Source | What it supplies | Cadence |
| --- | --- | --- |
| FootyStats | Performance: player-seasons across the competitions in `config/competitions.yaml` | Mondays 04:17, 07:17, 10:17 UTC; hourly at :41 to continue |
| Transfermarkt (public dataset) | Market: valuations and transfer history | Sundays 05:23 UTC |

Both are loaded and live. Which provider a scheduled run refreshes is resolved
once, from the cron that fired, against `config/competitions.yaml`.

The three Monday attempts are the only trigger that may begin a new FootyStats
generation; the hourly run may only continue one that is already open. A full
refresh is ~28,460 requests and a job fetches for ~45 minutes, so a generation
spans roughly twenty-one productive runs and publishes nothing until the whole
universe is in place.

**This file deliberately carries no player-season or competition count.** A
generation publishes as one universe, so every such figure changes at once when
it is promoted — and a README is not re-read at that moment. The counts that
used to be here were corrected on 29 October and were wrong again on 31
October, by nearly a factor of three, for exactly that reason.

For what production is serving right now, with the timestamp it was built at:

```
GET https://fri-backend.onrender.com/health
```

`docs/current_state.md` holds a dated snapshot and says what makes it wrong.

### About FootyStats

A real API key has been used. The API was profiled from recorded responses and
the field mapping written against them, on 2026-08-29, from `league-players`
and `player-stats`.

`config/footystats_mapping.yaml` is the authoritative record: for every metric
it carries the field it came from, the response it was seen in, and what
established it. **24 were confirmed arithmetically** rather than by name — for
each, dividing the season total by the right minutes reproduced the provider's
own per-90 field in every sampled record, which is the only thing that settles
whether a field named `_total_overall` is a season total or a rate.

*Which* minutes turned out not to be one answer. The provider uses two, and
[`docs/footystats_denominator_validation.md`](docs/footystats_denominator_validation.md)
settles it metric by metric against real responses: its headline counters
(goals, assists, goals conceded) divide by minutes played, its detailed feed by
the minutes that feed records. The engine originally used the second for
everything, which overstated the first three for any player whose detailed feed
covers less football than they played.

The generated summary lives in one place and is not maintained by hand:

```bash
python -m pipelines.footystats.status   # -> docs/footystats_provider_status.md
```

| | |
| --- | ---: |
| `VERIFIED` — mapped and arithmetically confirmed | 24 |
| `AVAILABLE` — mapped and observed, no per-90 to check against | 10 |
| `DERIVABLE` — computed from fields that are supplied | 2 |
| `UNAVAILABLE` — declared and never populated, or absent | 8 |

CI runs `--check` against it, so the document cannot drift from the mapping the
way this section once did: it announced the mapping was done a few lines above
a paragraph saying the mapping was empty. Both were written truthfully, months
apart, and only the first was ever revisited.

**The denominator that matters.** `minutes_played_overall` and
`detailed_minutes_played_recorded_overall` are different quantities. FootyStats
records detailed statistics for only some matches and its counts describe those
matches alone, so dividing them by all minutes played understates every rate —
by 73% in the worst sampled case. `recorded_minutes` is the per-90 denominator;
`minutes` is time on the pitch. The product shows both, and the share between
them as detailed-stat coverage.

**What it cannot supply**, recorded just as explicitly:

- **Progressive passes** and **aerial duel attempts** have fields that are never
  populated. Nothing else in the API measures ball progression, so the scores
  and roles depending on them stay switched off rather than being computed from
  a substitute.
- **Successful tackles** is declared and null in all 10,464 sampled records
  carrying the key. `tackles_total_overall` is supplied and is not a substitute:
  attempts and successes are different measurements. Tackle figures in this
  product are therefore **activity**, not success.
- **Position group** is unavailable for outfield players: the provider reports
  four positions where the model has eight groups. Identity resolution supplies
  it from Transfermarkt.
- Demo mode uses clearly-labelled fabricated data and never calls FootyStats.

Re-running the validation, when a newer probe is worth taking:

```bash
python -m pipelines.footystats.probe     # record real responses
python -m pipelines.footystats.profile   # field-availability from those responses
python -m pipelines.footystats.status    # regenerate the provider status document
```

A person then reads the profile and records what they are satisfied about in
`config/footystats_mapping.yaml`, which remains the only thing that can grant
the provider a metric. Both scripts refuse and write nothing without a key.

### Design notes worth reading before changing things

| | |
| --- | --- |
| [`docs/footystats_provider_status.md`](docs/footystats_provider_status.md) | What the provider supplies. Generated; CI checks it |
| [`docs/config_availability.md`](docs/config_availability.md) | What the configuration asks for against that. Generated |
| [`docs/rate_limiting.md`](docs/rate_limiting.md) | Why the backend limiter cannot see end users |
| [`docs/multi_competition.md`](docs/multi_competition.md) | One player, several competitions: what is shown and what is not |
| [`docs/product_ip_strategy.md`](docs/product_ip_strategy.md) | Where the proprietary parts should live if this becomes a product |

## The specification

`docs/specification.md` is the authoritative brief: what was asked for, the
phase order, and the rules that constrain provider data. Where any other
document disagrees with it, it wins.

Progress against it: **every phase that is code is done — 0 to 22 and 24.**
Phases 12 to 21 needed a FootyStats API key; one has been used, the responses
are validated, and those phases are complete. Phase 23 — production deployment
— is a decision about hosting, domain and secrets rather than something to
build; `docs/deployment.md` describes it and
`backend/scripts/check_production.py` refuses an unsafe configuration.

Two sections of `docs/architecture.md` were written while phase 12 was waiting
on credentials and are labelled as such rather than borrowing a phase number.
That file is a chronological record throughout: it documents decisions when
they were taken, so figures in it were true when written and may since have
been superseded. Its own preamble says so, and says where to read the current
position instead.

### Current known limitations

- **Cross-league percentiles are not strength-adjusted.** A 90th percentile in
  one competition is not a 90th percentile in another, and the site says so
  wherever it shows one.
- **Eight configured metrics are unavailable** from the provider and return
  N/A rather than a substitute. `docs/config_availability.md` lists which role
  and score definitions that affects and by how much.
- **A player in several competitions is shown by one of them** — the season
  they played most. Cross-competition aggregation is described as future work
  in `docs/multi_competition.md`.
- **The backend rate limit cannot see end users**, because the browser never
  talks to it. `docs/rate_limiting.md` explains what it does and does not
  protect.
- **`aerial_presence` is undefined in the specification** and so is not
  computed; eight of the nine intelligence scores are.

### Next steps

- Review the FootyStats and Transfermarkt terms against what is redistributed
  (specification section 29).
- Test a Neon backup and restore rather than assuming one works.
- Purge the identity-resolution CSV from the published Git history. The file
  is no longer tracked and can no longer be committed, but earlier commits
  still contain it until the history is rewritten and force-pushed.
- Decide whether the two role definitions currently switched off for
  insufficient metric coverage should run with a caveat instead. See
  `docs/config_availability.md`.

## Architecture

```
Browser
  └─ Next.js (server components)     frontend/
       └─ FastAPI                    backend/
            └─ PostgreSQL
```

The browser never calls FastAPI or any data provider directly. Scoring
formulas, similarity modelling and identity-resolution logic stay server-side;
the API returns results, not implementations.

See [docs/architecture.md](docs/architecture.md) for the decisions behind this
and their trade-offs.

## Repository layout

```
backend/      FastAPI application, Alembic migrations, tests
frontend/     Next.js App Router, TypeScript, Tailwind
pipelines/    Batch ingestion and transformation (from Phase 1B)
config/       Score, role and mapping definitions (from Phase 6)
data/         Raw snapshots and processed outputs (git-ignored)
docs/         Architecture, methodology, data dictionary
```

## Prerequisites

- Python 3.11+ (developed against 3.14)
- Node.js 20+ (developed against 24 LTS)
- PostgreSQL 17

## Setup

```bash
cp .env.example .env
cp frontend/.env.local.example frontend/.env.local
```

Edit `.env` and set `POSTGRES_PASSWORD`. Create the role and database:

```bash
psql -U postgres -c "CREATE ROLE fri_app LOGIN PASSWORD 'your-password'"
```

```bash
psql -U postgres -c "CREATE DATABASE fri OWNER fri_app ENCODING 'UTF8'"
```

Backend:

```bash
python -m venv backend/.venv && backend/.venv/Scripts/python -m pip install -e "backend[dev]"
```

```bash
cd backend && .venv/Scripts/python -m alembic upgrade head
```

Frontend:

```bash
cd frontend && npm install
```

## Running

**Load the data first.** The API serves from PostgreSQL, so a fresh database has
nothing to show. From the repository root:

```bash
backend/.venv/Scripts/python -m pipelines.load.load_providers --source demo --replace
```

Skipping this is not a silent failure: `/health` reports
`analytics: unavailable` and answers 503 until a load has run.

Backend, from `backend/`:

```bash
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```

Frontend, from `frontend/`:

```bash
npm run dev
```

Then open <http://localhost:3000>. API docs are at
<http://127.0.0.1:8000/docs> (disabled when `APP_ENV=production`).

The analytical view is built once per process. A load that runs while the API is
up therefore does not reach it — `/health` says so, and the fix is a restart.

Two pages exist for inspection rather than for users:

- `/design-system` — every interface primitive in every state. Deliberately not
  linked from site navigation. Use the theme control in the header to check both
  palettes.
- `/status` — live backend and dependency health.

## Checks

Backend, from `backend/`:

```bash
.venv/Scripts/ruff check . && .venv/Scripts/ruff format --check . && .venv/Scripts/python -m mypy app && .venv/Scripts/python -m pytest -q
```

Frontend, from `frontend/`:

```bash
npm run lint && npm run typecheck && npm run build
```

Tests needing a live database are marked `integration`; skip them with
`pytest -m "not integration"`.

To inspect the generated demo dataset — shape, sample-size bands, ratio bounds
and per-90 medians by position group — run from `backend/`:

```bash
.venv/Scripts/python -m scripts.profile_mock_data
```

It exits non-zero on any consistency violation and runs in CI for that reason.

To inspect percentile behaviour — population sizes, distribution centring, and
one player measured against all three comparison contexts:

```bash
.venv/Scripts/python -m scripts.profile_percentiles
```

To inspect intelligence score output — configuration, distributions, and worked
examples decomposed into their components:

```bash
.venv/Scripts/python -m scripts.profile_intelligence
```

To inspect role fit — which roles are used, how they split by position, and
example players with their best role decomposed:

```bash
.venv/Scripts/python -m scripts.profile_roles
```

To compare the two similarity feature representations on stability and
discrimination:

```bash
.venv/Scripts/python -m scripts.evaluate_similarity
```

### Transfermarkt snapshot

Market data is not committed. Fetch and profile it from the repository root:

```bash
backend/.venv/Scripts/python -m pipelines.transfermarkt.download
```

```bash
backend/.venv/Scripts/python -m pipelines.transfermarkt.profile
```

The download writes a 218 MB archive plus a manifest recording its URL, SHA-256
and retrieval time. The profiler regenerates
[docs/transfermarkt_field_availability.md](docs/transfermarkt_field_availability.md),
which records what the dataset actually contains — including the attributes the
spec expects that are **not** present. Tests that need the snapshot are marked
`snapshot` and skip without it.

### Identity resolution

```bash
backend/.venv/Scripts/python -m pipelines.identity_resolution.run
```

Resolves players across sources and regenerates
[docs/identity_resolution_report.md](docs/identity_resolution_report.md). Needs
the Transfermarkt snapshot. Nothing is written to the database — this reports
how resolution behaves so it can be inspected before being acted on.

### Loading into PostgreSQL

From the repository root, after `alembic upgrade head`:

```bash
backend/.venv/Scripts/python -m pipelines.load.load_providers --source demo --replace
```

```bash
backend/.venv/Scripts/python -m pipelines.load.load_providers --source transfermarkt --replace
```

Each load is transactional and runs quality checks afterwards, writing the
results to `fact_data_quality`. A failed check rolls the load back, so partial
or corrupted data is never left behind. `--replace` purges that source first;
without it, a second run fails on the bridge's uniqueness constraint, which is
the intended protection against duplicating players.

## Checking the site

With both servers running, audit every route for accessibility and SEO defects:

```bash
cd frontend && npm run audit
```

It checks the delivered markup — headings, landmarks, labels, alt text, link
text — and exits 1 on any failure. CI runs it against a real running instance.

## Deploying

`docs/deployment.md` covers it. Before deploying anything, run the check that
gates it:

```bash
cd backend
APP_ENV=production APP_MODE=production python -m scripts.check_production
```

Exit code 1 means do not deploy. It reads configuration only and never prints a
password, so it is safe to run against production credentials.

## Security

`FOOTYSTATS_API_KEY` is server-side only. It must never appear in frontend
code, in a browser request, in the repository, or in logs. `.env` is
git-ignored, secrets are wrapped in `SecretStr`, credential-shaped keys are
scrubbed from every log line, and CI fails if a key value or a tracked `.env`
appears in the repository.

Passwords are hashed with Argon2id (`argon2-cffi`); no cryptography is written
in this project. Sessions are opaque and server-side — only a SHA-256 of the
session token is stored, so the table cannot be replayed if it leaks — and are
carried in an `httpOnly`, `SameSite=Lax` cookie, marked `Secure` outside local
development. Every sign-in failure returns the identical message, and an unknown
email still costs one Argon2 verification, so the form cannot enumerate accounts.

Reading is public by design: browsing, search, profiles, similarity and
recruitment need no account. An account exists only to own personal data.

## Licence

Source available, not open source. This repository is public so the work can be
read; no permission is granted to use, copy, modify or distribute it. See
[LICENSE](LICENSE).

That covers this project's own code. Data from FootyStats and from the
Transfermarkt dataset carries its own terms, which apply independently.

## Data licensing

Performance and market data belong to their providers. This project does not
redistribute raw provider data in bulk and offers no such export. Shortlist CSV
export is scoped to the user's own selections. Licensing terms must be reviewed
again before any commercial use.
