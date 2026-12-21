# Transfermarkt incremental refresh: runbook

Status: **prepared, not enabled**. No automated request may be sent to
Transfermarkt until written authorization exists, and nothing here is scheduled.

Code: `pipelines/transfermarkt/refresh.py` (collect, merge, validate),
`review.py` (what a person decides), `versions.py` (versions and rollback),
`storage.py` (private copies in Cloudflare R2).

## Data flow

    active tables + upstream answers -> releases/<run>/  (cycle / merge)
    releases/<run> -> releases/versions/<id> -> active tables  (publish)
    active tables -> analytics_staging -> analytics  (the existing loader and promote)

## Transfers

| Status | Served | Meaning |
|---|---|---|
| confirmed | yes | New move with nothing it collides with. Not listed in the ledger. |
| `pending` / `possible_duplicate` | old one only | Two moves upstream lists that cannot both be true. |
| `pending` / `suspected_correction` | old one only | Upstream dropped a move we hold and offers a similar one. |
| `gone_upstream` | yes (old) | We hold a move upstream no longer lists. Information only. |
| `corrected` | new one | Approved as a correction; the old row is `superseded` in the ledger. |
| `distinct` | both | Approved as two real moves. |
| `rejected` | old one | Never added again. |
| `withdrawn` | no | Was pending; upstream took it back. |

Loans, returns and chains (A to B, B to C) on one day are not held.

## Club and history never contradict each other

The club comes from the player record and the history from the transfer list, so
a refresh could publish one without the other. It does not:

- a new club is applied only if the latest past move in the served history ends
  there; otherwise the old club, competition and contract stay;
- a new latest move to a place the record does not show is held
  (`club_mismatch`) and judged again on the next run;
- no movement is ever invented, and a person's `correction` or `distinct` wins.

Held players are listed in `review_clubs.csv`. The rule only limits what a
refresh changes: the source snapshot already disagrees with itself for about one
active player in six, and that is left as it is. A player released without a
recorded movement keeps the old club until one appears.

## Positions

Every change of position is held until approved. New players take the position
upstream gives them.

Validation: a position missing from `config/position_mapping.yaml` is an error;
more than `max(10, 5% of fetched players)` group changes at once is an error
(upstream relabelled); goalkeeper to or from outfield is a warning.

Automatic acceptance is **not implemented**. Before considering it:

- at least 50 reviewed changes, with at least 95% approved in the class to automate;
- only changes that keep the position group, or that two collections at least
  14 days apart agree on;
- never goalkeeper to or from outfield, never during a validation error.

## Routine

    python -m pipelines.transfermarkt.refresh cycle --run 2027-01-04 --competitions PO1 FI1 --live

1. Read `report.json`: `errors` must be empty; read every warning.
2. Fill the `decision` column of `review_transfers.csv`
   (`correction`, `distinct`, `reject`) and `review_positions.csv`
   (`approve`, `reject`); save them in the run folder as
   `transfer_decisions.csv` and `position_decisions.csv`. Blank keeps the site as it is.
3. `refresh merge --run <run>` and read the report again.
4. `refresh publish --run <run>`. The run name becomes the version id.

A version still waiting for decisions can be published: held items are not served,
and they are offered again by the next run.

### Partial collection and the pilot bar are two different lines

| Line | Threshold | Effect |
|---|---|---|
| Partial collection (`partial`) | under 90% of requested players, under 75% of a competition's clubs, or an empty squad | error: cannot be published |
| Pilot acceptance (`pilot bar:` warning) | under 95% of players, or clubs differing from `config/transfermarkt_pilot_clubs.yaml` for that season, or no list | publishable, but the week does not count towards the pilot |

## Loading a version into a database

Use the version id as the refresh id, so the database says which version serves:

    python -m pipelines.load.prepare_staging --apply
    ANALYTICS_SCHEMA=analytics_staging python -m pipelines.load.load_providers --source transfermarkt --replace --verify --candidate --refresh-id <id>
    ANALYTICS_SCHEMA=analytics_staging python -m pipelines.identity_resolution.resolve --apply
    ANALYTICS_SCHEMA=analytics_staging python -m pipelines.load.prune --apply
    python -m pipelines.load.promote --apply --source transfermarkt --refresh-id <id>+<date>

The resolver also rewrites `docs/identity_resolution_footystats.md`; do not
commit that change by accident.

A refresh id already published is a silent no-op, hence the suffix. The workflow
uses `<version>-<run id>`. Which version the database serves:

    SELECT refresh_id, published_at FROM fact_source_publication
    WHERE source = 'transfermarkt' ORDER BY published_at DESC LIMIT 1;

## Recovery

| Situation | Action |
|---|---|
| Collection blocked, partial or failed | Nothing changed. Read the error. Never work around a block. |
| Bad release, not published | Delete nothing; do not publish. |
| Bad version published locally | `refresh rollback` (previous) or `refresh rollback --to <id>`; `refresh versions` lists them. |
| Bad load, not promoted | Nothing served changed. |
| Bad data promoted, last promotion | `python -m pipelines.load.promote --rollback --apply` |
| Bad data promoted, older than that | Roll the tables back to the good version, then load and promote it with a new `--refresh-id <id>+<date>` and `--force`. |

`--force` also switches off the row-count and lost-record checks, so read what
it prints.

Retention (`versions.prune`, run by every publish): the active version, the
original snapshots, the last 8 publications and the newest of each of the last
12 months. About 16 MB each, so roughly 350 MB at most. `history.jsonl` keeps
every publish and rollback, including pruned versions.

## The Sunday workflow

The step `Retrieve the Transfermarkt dataset` obeys the repository variable
`TRANSFERMARKT_SOURCE`:

| Value | Behaviour |
|---|---|
| unset or `frozen` | the dcaribou snapshot, as before |
| `versions` | pulls the approved version from R2; a failure fails the job, with no fallback |
| `TRANSFERMARKT_APPROVED_VERSION` | the only version `versions` mode loads; unset fails the job |

Approving is editing that variable, for the first production version and for
every later one. Going back is setting the previous id. `storage push` alone
never changes what production loads.

A promotion of a Transfermarkt refresh is refused (the job fails, production is
untouched) when staging:

- has an older newest market value or past transfer than production;
- lacks any player or any market value that production serves;
- leaves any player without values, or without transfers, who had some;
- lacks more than `max(50, 0.05%)` of the served transfers.

The one legitimate removal is a player whose statistics are gone, whose history
`prune` drops; it is recognised through the other provider's ids, so a broken
identity link does not pass for it. A deliberate change of identity matching is
refused too and needs `--force`. A FootyStats promotion is not judged by these
rules.

## Private storage (Cloudflare R2)

Layout: `environment.json`, `versions/<id>/` (never overwritten; `version.json`
last), `history.jsonl`, `active.json`, `runs/<run>/`. Every file is checked
against its SHA-256 on upload and download. The repository is public: never use
Git, workflow artifacts or the Actions cache for this data.

**Pilot and production are separate**: two private buckets and independent
tokens. `TRANSFERMARKT_ENVIRONMENT` (`pilot` by default, or `production`) is
written into each version when it is published and into each bucket on first
upload; a mismatch is refused. A pilot version is never promoted to production:
production versions are published from a separate clone, with its own
`releases` folder and `TRANSFERMARKT_ENVIRONMENT=production` set before
`publish`.

**Retention**: versions keep the policy above. In `runs/`, a collection older
than 90 days is deleted on the next `push-run`, but the 8 newest always stay.
Local folders are not touched.

### What the owner configures

Enabling R2 requires adding an R2 subscription through a checkout in the
dashboard. It has a free allowance (10 GB-month, 1 million writes, 10 million
reads a month) and bills usage above it. The store needs about 0.4 GB.

1. Dashboard, Storage & databases, R2, Overview: add the subscription.
2. Create two buckets, e.g. `crivo-tm-pilot` and `crivo-tm-production`, EU
   jurisdiction. Leave public access (r2.dev and custom domains) disabled, which
   is the default. Only the pilot one is needed before the pilot.
3. R2, Manage API Tokens: one token per use, each limited to one bucket.
   Pilot: `Object Read & Write`. Production: `Object Read & Write` for whoever
   publishes and `Object Read only` for the workflow.
4. Optional: bucket Settings, Bucket lock rules, prefix `versions/`, 30 days.
   It stops an accidental delete or overwrite. Do not lock the whole bucket:
   `active.json`, `history.jsonl` and `runs/` must change.
5. On the publishing machine, set in the shell (never in a committed file):
   `TRANSFERMARKT_ENVIRONMENT`,
   `R2_ENDPOINT_URL=https://<ACCOUNT_ID>.eu.r2.cloudflarestorage.com`,
   `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`.
6. `python -m pipelines.transfermarkt.storage check` uses synthetic bytes only
   and deletes them. Run it before any real data goes up.
7. For the workflow, later, production only: secrets `R2_ENDPOINT_URL`,
   `R2_PRODUCTION_BUCKET`, `R2_PRODUCTION_READ_ACCESS_KEY_ID`,
   `R2_PRODUCTION_READ_SECRET_ACCESS_KEY`; variables
   `TRANSFERMARKT_APPROVED_VERSION` and then `TRANSFERMARKT_SOURCE=versions`.

Routine: `publish`, then `storage push`. On another machine: `storage pull`.
After a local `rollback`, `storage push` moves `active.json` with it.

## Monitoring

`refresh status` exits 2 when the last cycle failed, no cycle succeeded in
`--max-age-days` (default 8) or the tables are not the active version.
`releases/runs.jsonl` records every run. The disabled workflow template is
`docs/templates/transfermarkt-refresh.yml.disabled`; a failed job is the alert.

## Migration to the first published version

1. Keep the current tables untouched; the first `publish` stores them as
   `original-<timestamp>`.
2. No database migration: rows are merged by Transfermarkt id and user tables
   are not written. `storage push` then copies the original and the first version.
3. Run the pilot checklist on a copy of the database before production.
