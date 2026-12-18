# Sports deals intelligence — end-to-end execution approach

This document describes **what runs, in what order**, what is **deterministic code** versus **LLM or external services**, and how **confidence** and **deal resolution** are computed. It matches the implementation under `src/sports_deals/`.

---

## Design principle

The system is a **ledger**, not a model that “knows” deals. Every row is a **claim**: a quote from a fetched page plus fields that **code** is allowed to copy from that quote after gates pass. Nothing becomes `verified` because a model or a score said so—only because deterministic gates find the quote on the page, the right brand, a counterparty named in the quote, an allowed deal type, and an acceptable source domain.

Held rows stay in the export with `held_reason`. Confidence **never** promotes a held row to verified.

---

## Entry points (how a run starts)

| Entry               | Command / trigger                                                        | Pipeline mode                                                                                                |
| ------------------- | ------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------ |
| Hand-in / full run  | `uv run sports-deals`                                                    | **Backfill**: seeds, merged RSS (7-day), merged Tavily (if keyed), EDGAR; `tqdm` progress on stderr when TTY |
| One brand           | `uv run sports-deals --brand "Legal Name"`                               | Same backfill, limited to that registry brand (seeds, RSS, Tavily; EDGAR only if Nike is selected)           |
| Incremental refresh | `uv run sports-deals --refresh`                                          | **Refresh**: known URLs from ledger, merged RSS (1-day); **no Tavily**; same progress bar unless `--quiet`   |
| API                 | `POST /api/v1/runs/backfill` or `.../incremental`                        | Same as above on a **background thread** (`try_begin_run` lock)                                              |
| Add brand           | Settings form or `POST /api/v1/brands` (admin)                           | Writes registry, discovery, and keywords, then starts a one-brand backfill                                   |
| Edit brand          | Settings form or `PATCH /api/v1/brands/{brand_id}` (admin)               | Rewrites supplied metadata, keeps omitted fields and brand id, republishes, then starts a one-brand backfill |
| Cron                | `sports-deals serve` or `sports-deals scheduler` → `scheduler.run_due()` | `run_pipeline(refresh=True)` when schedule is due                                                            |
| Tests / direct      | `ingest_text()`                                                          | Skips discovery/fetch; rules + gates only                                                                    |
| Reset local data    | `uv run sports-deals purge-data`                                         | Clears ledgers, snapshots, hand-in exports, deal rows in SQLite (keeps users/schedules)                      |

**Concurrency:** Only one pipeline run at a time (`threading.Lock` in `pipeline.try_begin_run`). Cancel via `request_cancel()` (API cancel).

**Brand scope:** Optional `brands` filter; default is all brands in `config/registry.json`. Discovery (seeds, RSS, Tavily, and Nike EDGAR) follows that filter so an add-brand or edit-brand run does not spend the other brands' search budget.

---

## High-level flow (execution order)

```mermaid
flowchart TD
  A[Start run_pipeline] --> B[Load registry + watermarks + known sources]
  B --> C[discover: merge queries then URL candidates]
  C --> D[For each candidate]
  D --> E{robots.txt allows?}
  E -->|no| F[held unreadable / robots]
  E -->|yes| G[polite_wait + fetch_url]
  G --> H{304 / unchanged hash?}
  H -->|yes| I[Skip extract; record source]
  H -->|no| J{Fetch OK?}
  J -->|no| F
  J -->|yes| K[Optional Crawl4AI if empty shell]
  K --> L[proposals_from_text rules]
  L --> M[llm_proposals optional]
  M --> N[apply_gates per proposal]
  N --> O[Collect claims + sources for this URL]
  O --> D
  D --> P[Dedupe claim_id and append JSONL]
  P --> Q[finalize: cluster + confidence + resolution]
  Q --> R[write_handin + write_brand_exports]
  R --> S[write_reports + sync_run SQLite]
  S --> T[Update watermarks per brand]
```

---

## Step-by-step (detailed, in order)

### Phase 0 — Bootstrap

1. **`clear_cancel()`** — Reset API cancel flag.
2. **`load_registry()`** — Read `config/registry.json`: brands (aliases, domains, tiers, negative names), entities (counterparties, aliases, domains). **Deterministic.**
3. **Run identity** — `run_id = run_<digest>`, timestamps UTC. **Deterministic.**
4. **`load_watermarks()`** — Read `data/state/watermarks.json` (per-brand last success / errors). **Deterministic.**
5. **Known sources** — `latest_by_id(read_jsonl("sources.jsonl"))` keyed by canonical URL for conditional fetch and document version. **Deterministic.**

**Cost meter** initialized: token counts, pages fetched, Tavily/RSS counters (filled during run).

---

### Phase 1 — Discovery (`discover.discover`)

Builds an ordered list of **`Candidate`** rows: `brand`, `url`, `lane`, optional `query`.

#### How discovery layers fit together (no duplicate work)

| Layer                                                                                      | Role                                                                                                                                                                                   | Dedup / budget                                                                                                                                                                                               |
| ------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Seeds** (`discovery.json`)                                                               | High-trust starting URLs per brand (official releases, checklist pages, negative examples).                                                                                            | URL dedupe across lanes keeps one fetch per canonical URL.                                                                                                                                                   |
| **Manual RSS / Tavily** (`discovery.json`)                                                 | Curated search queries per brand.                                                                                                                                                      | Listed first in the merged template list.                                                                                                                                                                    |
| **Keyword-generated queries** (`config/keywords.toml` + `keywords.merge_search_templates`) | Adds queries after the manual list. Covers every checklist party and brand `extra_terms` first, then taxonomy groups A–E. Query shape: brand anchor + party/extra + one taxonomy term. | Same brand+query (case-folded) is dropped if manual already used it. Up to `max_generated_queries_per_brand` **additional** generated rows per brand per lane (default **4**). Manual rows are kept in full. |
| **Fetch + extract**                                                                        | One page, one rules pass, optional LLM on the same cue filter.                                                                                                                         | Claims deduped by `claim_id` when appending to the ledger.                                                                                                                                                   |
| **Gates + cluster**                                                                        | Verify quotes; confidence from hosts and Tavily score.                                                                                                                                 | Clustering merges narrative duplicates; does not re-fetch.                                                                                                                                                   |

Taxonomy groups in `keywords.toml`:

- **A** `sponsorship_partnership` — sponsor / partner language.
- **B** `equipment_apparel` — kit, supplier, outfitter.
- **C** `naming_venue` — naming rights, venue.
- **D** `lifecycle` — renew / end / replace (discovery cue only; `facts.claim_action` stays authoritative on claims).
- **E** `relationship_context` — club, league, event phrasing tied to checklist parties.

The same term list is compiled once into `keywords.sponsorship_cue_pattern()` for **`extract.proposals_from_text`** and **`extract.llm_proposals`**, so discovery queries and on-page sentence filters stay aligned without maintaining two unrelated word lists.

**`keywords.py` helpers (all deterministic):** `load_groups()`, `merge_search_templates()`, `sentence_has_sponsorship_cue()`, `matched_keyword_group()`, `hinted_deal_type()`, `sponsorship_cue_pattern()`.

#### 1a. Mode: **backfill** (`refresh=False`)

| Lane     | Source                                                | Deterministic?       | Notes                                                                                                                         |
| -------- | ----------------------------------------------------- | -------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `seed`   | `config/discovery.json` → `seeds`                     | Yes                  | Fixed URLs per brand (e.g. Wikipedia seed).                                                                                   |
| `rss`    | Google News RSS per merged query (manual + generated) | Yes (HTTP + parse)   | Entries within **7 days** (`lookback_days=7`).                                                                                |
| `tavily` | Tavily Search API per merged query                    | **External service** | Skipped if no `TAVILY_API_KEY`; runtime cap `SPORTS_DEALS_TAVILY_QUERIES_PER_BRAND` (default **8**) on **executed** searches. |
| `edgar`  | SEC submissions JSON + latest Nike 10-K URL           | Yes (HTTP)           | Single filing; **does not** assert kit deals exist—`inspect_edgar_text` only logs coverage signals.                           |

#### 1a.1 Tavily and RSS mechanics

- **Merge** — `discover.discover` builds `rss_templates` and `search_templates` via `merge_search_templates(manual, registry, config)` **before** lane logic. A discovery note records total templates and how many carry `keyword_group` (generated).
- **RSS** — One Google News RSS request per merged template; social domains are not excluded at the feed layer (articles may still fail `weak_source` at gates).
- **Tavily** — Official **Tavily Python SDK** (`TavilyClient.search`). Defaults from `discovery.json` → `tavily_defaults`: **`search_depth=advanced`**, `max_results=8`, `exclude_domains` (social + LinkedIn, etc.). Per-query overrides (`exclude_domains`, `include_domains`, depth) still work. Template loop order is merge order; after **`SPORTS_DEALS_TAVILY_QUERIES_PER_BRAND` successful searches** (default 8) per legal brand name, further Tavily templates for that brand increment `tavily_skipped` (budget preserved, not silently run).
- **Scores** — Each Tavily result URL becomes a candidate with optional `tavily_score`. Propagates to verified claims for confidence only (never verification).

#### 1b. Mode: **refresh** (`refresh=True`)

| Lane      | Behavior                                                    |
| --------- | ----------------------------------------------------------- |
| `refresh` | Re-queue every URL already in `sources.jsonl` (with brand). |
| `rss`     | Same **merged** templates, **1-day** lookback only.         |
| Tavily    | **Not called**; skipped counts incremented; note appended.  |
| `edgar`   | Still appended once per run (Nike 10-K lane).               |

#### 1c. Dedup

**Query merge** — `merge_search_templates`: manual `discovery.json` rows first, then generated rows; dedupe by brand + folded query. **Deterministic.**

**`_dedupe`** — One candidate per canonical URL; if the same URL appears from RSS and Tavily, keep the higher Tavily score. **Deterministic.**

**Filter** — Candidates whose `brand` ∉ selected brand set dropped. **Deterministic.**

**Page cap** — env `SPORTS_DEALS_MAX_PAGES`. Default is **no limit**. If set to a positive integer, further non-`seed` / non-`edgar` candidates are skipped after that many fetched pages; seeds and EDGAR still run. **Deterministic.**

---

### Phase 2 — Per-candidate processing (`pipeline._handle_candidate`)

For each `Candidate` in order:

#### 2.1 Robots.txt

- Fetch/cache `robots.txt` per origin; `can_fetch(USER_AGENT, url)`.
- If disallowed → synthetic **held** claim (`held_reason=unreadable`, `fetch_status=robots_disallowed`) + source row. **Deterministic.**

#### 2.2 Politeness

- **`polite_wait(domain)`** — `per_domain_delay_seconds` between hits to same registrable domain. **Deterministic.**

#### 2.3 HTTP fetch (`fetch.fetch_url`)

- **httpx** GET with `User-Agent`, optional `If-None-Match` / `If-Modified-Since` from prior source.
- **trafilatura** extracts main text; title prepended; length checks vs `min_text_chars`.
- Status mapping: `304` → `not_modified`; `401/403/429/451` → `blocked`; challenge HTML → `blocked`/`paywalled`; short extract → `empty_shell`; success → `ok`.
- **`content_hash`** = SHA-256 of folded normalized text. **Deterministic.**

**Skip extract when:**

- Final URL already seen this run (`seen_final`) and status `ok`.
- `not_modified` or **same `content_hash`** as previous source → source updated, **no new claims**.

#### 2.4 Optional render (`fetch.maybe_render`)

- Only if `empty_shell` and under **`crawl4ai_max_pages`** (default 5).
- **Crawl4AI** (optional install) renders page; if text long enough, replaces extract. **Deterministic code path; optional third-party browser lib.**

#### 2.5 Snapshot

- On new/changed content: save `data/snapshots/<content_hash>.txt` for review re-gating. **Deterministic.**

#### 2.6 EDGAR note

- If `lane == "edgar"`: **`inspect_edgar_text`** scans for kit/NFL/sponsor mentions; updates `discovery.edgar` metadata only (no extra claims). **Deterministic.**

---

### Phase 3 — Proposal generation (extraction)

Two producers; output is merged then **each proposal is gated independently**.

#### 3.1 Rule proposals (`extract.proposals_from_text`) — **Deterministic**

1. Split page text into **sentences** (`textutil.sentences`: 40–700 chars after cleanup).
2. Keep sentences matching the shared taxonomy regex **`keywords.sentence_has_sponsorship_cue`** (groups A–E plus legacy `teaming` / `partner` / `endorsement`).
3. For each sentence and each registry **brand**:
   - **`brand_mention`**: strong alias → ok; weak alias only on brand domain; negative/subsidiary rules → `wrong_entity` or skip.
   - **`match_entities` / `choose_entity`**: counterparty from registry aliases in quote.
   - **`infer_deal_type`**, then **`keywords.hinted_deal_type`** if the quote rules leave type blank; **`claim_action`**; athlete check → may set `forced_hold=out_of_scope`.
4. Cap **40** proposals per page. Fields: brand, other_party, deal_type, `quoted_line`, `extractor=rules`, empty dates/fees.

#### 3.2 LLM proposals (`extract.llm_proposals`) — **LLM (optional)**

**Runs only if** `OPENAI_API_KEY` is set and `openai` package installed.

1. Build list of cue-matching sentences with indices (max **30**).
2. **Chat completion** (`temperature=0`, strict JSON schema): model returns `sentence_index`, `brand`, `deal_type`, `counterparty` only.
3. System prompt: must pick `sentence_index` from list; brands restricted to registry; no athlete endorsements; deal types from allowed set.
4. Each valid row becomes a proposal with **`quoted_line` = that exact sentence** (model does not author quotes), `extractor=llm`. Dates/fees left empty.
5. Token usage accumulated for cost report.

**Failure** (no key, import error, API error): rules-only; meter / run notes. Pipeline continues.

**Important:** LLM does **not** verify. It only suggests additional `(sentence, brand, type, counterparty)` tuples.

---

### Phase 4 — Verification gates (`gates.apply_gates`) — **Deterministic**

For every proposal, build a claim dict and apply gates **in order**. First failure → `status=held`, `held_reason` set, **`confidence=low`** with reason text.

| Order | Gate                    | What it checks                                                                                                                                |
| ----- | ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| 1     | Quote present           | Non-empty `quoted_line`                                                                                                                       |
| 2     | Quote on page           | Folded quote substring of folded page text                                                                                                    |
| 3     | In-scope brand          | Legal name one of configured trio                                                                                                             |
| 4     | Brand identity          | `conflicting_domain`, `identity_hold`, `wrong_entity` from extraction                                                                         |
| 5     | Scope                   | Not athlete endorsement / `out_of_scope`                                                                                                      |
| 6     | Entity                  | Match entities; ambiguous if multiple and `choose_entity` fails                                                                               |
| 7     | Deal type map           | Unknown type → hold; else `infer_deal_type` from quote if needed                                                                              |
| 8     | Source strength         | `source_kind`: official / news / **weak** (`policy.toml` weak_domains) → weak → hold                                                          |
| 9     | **`blank_unsupported`** | **Dates and fees only from quote** via `facts.extract_dates` / `extract_fee` / `fee_supported`—model-filled dates/fees overwritten or cleared |
| 10    | Party in quote          | Counterparty name or entity alias must appear in quote                                                                                        |
| 11    | Type established        | `deal_type` ∈ `constants.DEAL_TYPES`                                                                                                          |

Pass all → **`status=verified`**, `held_reason=""`, **`claim_id`** = `clm_` + digest(folded brand, `source_url`, folded quote).

**`claim_id` stability:** Same brand + URL + quote → same id. Dedup at append: skip ids already in `claims.jsonl` or seen earlier in the same run (`run_deduped`).

Unreadable fetches get a separate held row via **`_unreadable`** (no quote gate).

---

### Phase 5 — Ledger append (end of candidate loop)

1. **`existing_ids`** from latest `data/ledger/claims.jsonl` (per-id, latest line wins via `latest_by_id`).
2. After the candidate loop, collapse **`new_claims`** by `claim_id` (`run_deduped`), then append only ids not in `existing_ids`.
3. Append all new **source** rows to `sources.jsonl`.
4. Reload full claim set (latest per `claim_id`), filter to registry brands.

**Deterministic** append-only ledger.

---

### Phase 6 — Clustering, confidence, resolution (`cluster.finalize`) — **Deterministic**

Runs on **all** claims in ledger after this run.

#### 6.1 Cluster ID

- If `other_party` and `deal_type` present: `cluster_id = clu_<digest(brand, party, deal_type)>`.
- Else orphan cluster per claim.

#### 6.2 Confidence (`cluster._confidence`) — per claim

Only **verified** claims get medium/high; held stay **low**.

For each **verified** claim in the cluster:

| Condition                                                                  | `confidence` | `confidence_reason` (pattern)                                            |
| -------------------------------------------------------------------------- | ------------ | ------------------------------------------------------------------------ |
| `source_kind == official`                                                  | **high**     | Official brand or counterparty page on `{host}`                          |
| Else if ≥2 verified claims in cluster on **different registrable domains** | **high**     | N independent domains listed                                             |
| Else if source host ∈ **`policy.toml` → `tier1_news_domains`**             | **high**     | Tier-1 outlet (e.g. wire, league site)                                   |
| Else if `tavily_score` ≥ **0.75** on the claim (from discovery)            | **high**     | Strong Tavily relevance for that search                                  |
| Else single verified non-official source                                   | **medium**   | Single host; tier-1, second domain, or strong Tavily would raise to high |

Held claims:

- **`confidence` = low** always.
- Reason: `Low: held ({held_reason}). Confidence is not raised above verification.`

**Deal-level confidence** (`cluster_confidence_detail`): among verified claims in cluster, take the **best** level (`low` < `medium` < `high`); reason from that claim. If no verified claims → low + aggregate held reasons.

**Confidence is not ML verification.** Three discrete levels from source topology, official/tier-1 hosts, and optional Tavily relevance on the fetched URL. Tavily never bypasses gates.

#### 6.3 Resolution (`cluster._resolve`) — winner / contested / superseded

Within each cluster:

1. **No verified claims** → all `resolution=contested`, reason explains nothing promoted.
2. **One verified** → winner; held rows superseded.
3. **Multiple verified** → sort by **`_score`** tuple (desc):
   - `(official, dated, specificity, explicit_action, corroborated)`
   - **Official** = `source_kind` official or domain on brand/entity registry list.
   - **Dated** = has start or end date from quote.
   - **Specificity** = length/precision of date strings in quote.
   - **Explicit** = `claim_action` extended/ended.
   - **Corroborated** = another verified claim same end date + deal type on different domain.
4. If top two **tie** on score and **materially different** (dates/fee/type) → **contested** among tops; others superseded.
5. Else highest score **winner**; others verified → superseded with human-readable `resolution_reason` (e.g. official host outranks news; more specific date wins).

All versions kept; exports show winner + superseded history.

---

### Phase 7 — Publication — **Deterministic**

1. **`publish.write_handin`** — `data/deals.csv`, `data/deals.jsonl` with `PUBLIC_COLUMNS` (includes `confidence`, `confidence_reason`).
2. **`publish.write_brand_exports`** — `exports/brands/{brand_id}.json` (+ `index.json`), JSON Schema validated. Each deal uses **`cluster_confidence_detail`**. One deal is kept per counterparty and deal category; if two clusters collide, the verified and higher-confidence deal wins.
3. Atomic write: `.tmp` then rename.

---

### Phase 8 — Reports — **Mostly deterministic; optional LLM judge**

**`reports.write_reports`:**

- `data/coverage.json` — checklist recall, held reasons, Tavily/RSS/page counts per brand.
- `data/cost.json` — Tavily + token USD from `config/prices.toml` and meters.
- `reports/eval.md` — human-readable eval narrative.

**`reports.run_judge`** (evaluation only, **not** in verification path):

- If gold labels + `OPENAI_API_KEY`: model compares labelled claims to pipeline output for agreement rate.
- If no key: explicitly **not run**—no invented agreement score.

---

### Phase 9 — Database sync (`store.sync_run`) — **Deterministic**

Rebuilds API-facing SQLite from ledger snapshot:

- Replace `brands`, `entities`, **full** `claims` + `deals` tables from clustered claims.
- Upsert `sources`, `pipeline_runs`, `brand_refresh_state`, `export_versions`, audit row.
- **`_ensure_reviews`**: open `review_cases` for held claims or `resolution=contested` (priority by queue).

---

### Phase 10 — Watermarks — **Deterministic**

For each selected brand **without** error and if run not cancelled:

- `watermark` date + `last_success` timestamp updated.

Failed brand (exception in candidate loop): `last_error` set; **watermark not advanced** → next run retries.

---

## API / serve path (parallel to pipeline)

1. **`uv run sports-deals serve`** — Uvicorn + **`scheduler.start_loop`** (30s poll).
2. **Lifespan** — `engine()` creates/migrates SQLite, seeds admin if needed, and loads registry brands into SQLite. `GET /api/v1/brands` reads those rows and does not rewrite them.
3. UI reads same tables/exports; pipeline triggered via `/runs/*`. Per-brand Tavily backfill: `POST /api/v1/brands/{brand_id}/rediscover` (backfill for that brand only). Admin add-brand: `POST /api/v1/brands` persists `registry.json`, `discovery.json`, and `keywords.toml`, upserts SQLite `brands`, then starts that same one-brand backfill so ledger, hand-in files, per-brand exports, coverage, cost, and watermarks include the new company. Admin edit-brand: `GET /api/v1/brands/{brand_id}/metadata` and `PATCH /api/v1/brands/{brand_id}` rewrite those same files from the supplied fields (omitted fields stay unchanged), keep `brand_id`, rewrite claim/source/watermark keys if the legal name changes, republish exports, and start that one-brand backfill.
4. **Review actions** (`review.act`): approve / edit-and-approve reload snapshot text, **`apply_gates` again**; cannot verify if gates fail. On success append claim JSONL, `finalize`, republish, `sync_run`.

---

## Deterministic vs LLM / external — summary

| Component                                                     | Type                                     |
| ------------------------------------------------------------- | ---------------------------------------- |
| Registry, `keywords.toml`, policy, discovery config           | Deterministic config                     |
| `merge_search_templates`, sponsorship cue regex, entity match | Deterministic                            |
| RSS / SEC / httpx fetch / trafilatura                         | Deterministic + HTTP                     |
| Tavily search (SDK, advanced depth)                           | External API (discovery only)            |
| Sentence split, gates, dates/fees from quote                  | Deterministic                            |
| OpenAI proposals (`llm_proposals`)                            | **LLM** (optional enrichment)            |
| Clustering, confidence, resolution, claim_id                  | Deterministic                            |
| Cost/coverage metrics                                         | Deterministic                            |
| Judge in eval report                                          | **LLM** (optional, offline)              |
| Human review                                                  | Human + **re-run gates** (deterministic) |
| Crawl4AI render                                               | Optional tool (not LLM)                  |

**Nothing in the LLM path sets `status=verified`.** Verification is entirely gate-based.

---

## Confidence — quick reference

```
held claim                         → confidence = low (always)
verified + official source_kind    → high
verified + ≥2 registrable domains  → high (in cluster)
verified + tier-1 news host        → high
verified + tavily_score ≥ 0.75     → high
verified + otherwise single source → medium
deal export                        → max(verified confidences) in cluster + that claim's reason
```

Gates on hold also set `confidence_reason` explaining that confidence does not override verification.

---

## Key files and artifacts

| Path                             | Role                                                                                                      |
| -------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `config/registry.json`           | Brands, entities, domains. Admin add/edit brand rewrites the brand block                                  |
| `config/discovery.json`          | Seeds, manual RSS/Tavily queries, `tavily_defaults`, checklist. Admin add/edit rewrites that brand's rows |
| `config/keywords.toml`           | Taxonomy groups A–E, brand `extra_terms`, generated-query limits. Admin add/edit writes the brand block   |
| `config/policy.toml`             | Delays, `weak_domains`, `tier1_news_domains` (page cap is `SPORTS_DEALS_MAX_PAGES`)                       |
| `config/prices.toml`             | Model name, token/Tavily pricing, advanced credit multiplier (query budget is env)                        |
| `data/ledger/*.jsonl`            | Append-only claims, sources, runs                                                                         |
| `data/snapshots/*.txt`           | Page text for review                                                                                      |
| `data/state/watermarks.json`     | Per-brand refresh state                                                                                   |
| `data/deals.csv` / `deals.jsonl` | Hand-in export                                                                                            |
| `exports/brands/*.json`          | Per-brand structured export                                                                               |
| `data/sports_deals.db`           | API mirror (rebuilt each sync)                                                                            |

---

## Related docs

- `README.md` — setup, commands, env vars, configuration table (points here for execution detail).
- `DESIGN.md` — short hand-in narrative and failure modes from the reference run.
- `sports_deals_intelligence_end_to_end_plan.md` — broader product specification; **hand-in behavior follows this file and `DESIGN.md` where they agree with code.**
