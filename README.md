# Sports deals intelligence

One command discovers sponsorship claims for three companies, checks every claim against the page it came from, and writes the dataset.

## Setup

```bash
uv sync
cp .env.example .env
# Optional: LLM proposals and judge
uv sync --extra llm
# Optional: Postgres instead of SQLite
uv sync --extra postgres
```

Copy API keys into `.env` when you have them (`TAVILY_API_KEY`, `OPENAI_API_KEY`). See [Environment](#environment) below.

## Commands

### Pipeline (CLI)

| Command                          | What it does                                                                                                                                                                  |
| -------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `uv run sports-deals`            | Full **backfill**: seeds, RSS, Tavily (if keyed), EDGAR, fetch, gates, SQLite sync, `data/deals.*`, exports, reports.                                                         |
| `uv run sports-deals --refresh`  | **Incremental**: re-fetch known URLs, last day of RSS, skip unchanged page hashes, **no Tavily** backfill.                                                                    |
| `uv run sports-deals purge-data` | Delete pipeline output (ledgers, snapshots, hand-in files, exports, deal rows in SQLite). **Keeps `users` and `schedules`.** Stop `serve` first, purge, then restart the API. |
| `uv run sports-deals reset-admin` | Reset `admin@localhost` to role **admin** and password from `SPORTS_DEALS_ADMIN_PASSWORD` (default `changeme`). |

The console reads SQLite. If you delete deal data while `serve` is running, restart the API so it reloads the database connection.

### API and scheduler

| Command                                                | What it does                                                                                 |
| ------------------------------------------------------ | -------------------------------------------------------------------------------------------- |
| `uv run sports-deals serve`                            | FastAPI on `127.0.0.1:8000` and the refresh cron loop (Settings schedules call `--refresh`). |
| `uv run sports-deals serve --host 0.0.0.0 --port 8000` | Same API on a custom host or port.                                                           |
| `uv run sports-deals scheduler`                        | Cron loop only (no HTTP).                                                                    |
| `uv run sports-deals scheduler --once`                 | Run a refresh if a schedule is due, then exit.                                               |

Default refresh schedule (when an admin has not changed it): daily at **06:00 UTC** (`0 6 * * *`). Weekly and monthly schedules are paused until turned on in **Settings**.

### Web console

```bash
cd apps/web && npm install && npm run dev
```

Open http://127.0.0.1:3000. The app talks to `http://127.0.0.1:8000` unless `NEXT_PUBLIC_API_BASE` is set.

```bash
cd apps/web && npm run build && npm run start   # production-style
```

Local accounts (password `changeme` unless you set `SPORTS_DEALS_ADMIN_PASSWORD`):

| Email              | Role   | Can                                    |
| ------------------ | ------ | -------------------------------------- |
| `viewer@localhost` | viewer | Read deals, sources, analytics         |
| `admin@localhost`  | admin  | Start runs, schedules, users, settings |

**Pipeline** in the UI starts an **incremental refresh** only. A full backfill (including Tavily) uses the CLI (`uv run sports-deals`) or the API below.

### Runs from the API (admin token)

Log in, then start a run:

```bash
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"admin@localhost","password":"changeme"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['token'])")

curl -s -X POST http://127.0.0.1:8000/api/v1/runs/backfill \
  -H "Authorization: Bearer $TOKEN"

curl -s -X POST http://127.0.0.1:8000/api/v1/runs/incremental \
  -H "Authorization: Bearer $TOKEN"
```

List runs: `GET /api/v1/runs`. Cancel: `POST /api/v1/runs/{run_id}/cancel`.

### Tests and lint

```bash
uv run pytest
uv run ruff check src tests
```

## Environment

| Variable                      | Purpose                                                                             |
| ----------------------------- | ----------------------------------------------------------------------------------- |
| `TAVILY_API_KEY`              | Historical web search on full backfill only. Without it, those queries are skipped. |
| `OPENAI_API_KEY`              | Optional claim proposals and judge (gates still verify from the page).              |
| `SPORTS_DEALS_ADMIN_PASSWORD` | Password for seeded local users.                                                    |
| `SPORTS_DEALS_SECRET`         | JWT signing for API auth.                                                           |
| `SPORTS_DEALS_DATA`           | Override directory for `data/` (DB, ledgers, hand-in files).                        |
| `DATABASE_URL`                | Postgres URL; default is `sqlite:///…/data/sports_deals.db`.                        |

## What is in scope

The `brand` on every row is one of Nike, Inc., Raley's, or Sierra Nevada Corporation. A deal is in scope only when it is a team, league, event, or venue sponsorship, naming rights, kit or apparel, or an official supplier agreement. An individual athlete endorsement is written out as held, with reason `out_of_scope`.

## When a row is verified

A row is verified only when all of these are true. Anything else is held, and it stays in the file.

- The quote is a whitespace-normalized, case-folded substring of the fetched page.
- The page and the quote are about that company. `sncorp.com` is not `sierranevada.com`. A Converse or Jordan Brand deal counts for Nike only when the quote names Nike. A Bel Air or Nob Hill Foods deal counts for Raley's only when the quote ties it to Raley's.
- The deal type is one of the seven above.
- The other party, or a registry alias of that party, is in the quote.
- Every filled date is in the quote. A fee is filled only when the same sentence states an amount and a currency. Otherwise the fee is blank.
- The source is an official page of the brand or the counterparty, or a news article. Forums, social posts, and Wikipedia are `weak_source`.

Confidence does not promote a held row. Held rows are `low`. A verified row is `high` when the page is official, or when the same cluster is backed by two different registrable domains. A single news article is `medium`. A second host raises confidence. It does not delete the first claim.

Each claim and deal also carries `confidence_reason`: a short sentence naming the hosts and rule that applied. The console shows the scale and these reasons on Deals and Brand export.

Hold reasons the report counts: `quote_not_on_page`, `wrong_entity`, `out_of_scope`, `party_not_in_quote`, `ambiguous_party`, `weak_source`, `unreadable`, `missing_quote`, and `type_not_established`.

## Where the numbers are

- `data/deals.csv` and `data/deals.jsonl` are the claim dataset. One row per claim. A later correction is another row.
- `data/coverage.json` is coverage, depth, the Nike 10-K note, and the correction cluster.
- `data/cost.json` is cost by brand and by step, estimated from `config/prices.toml`.
- `exports/brands/*.json` and `exports/index.json` are per-brand exports for the console download.
- `reports/eval.md` is the labelled-set size, precision against `data/eval/gold.jsonl`, and judge agreement when a key is set.
- `DESIGN.md` is the one-page design note.

Nike is not given a recall percentage. Raley's and Sierra Nevada Corporation are scored against the short checklist in `config/discovery.json`.
