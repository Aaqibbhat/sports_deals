# End-to-End Sports Sponsorship & Deals Intelligence Pipeline

**Implementation plan and product specification**  
**Document version:** 2.1  
**Scope:** The assignment hand-in in section 1.1 is binding. The rest of this document is the system that hand-in has to be able to grow into: historical backfill, daily discovery, deal lifecycle tracking, human review, and a web application.

---

## 1. Executive summary

Build a complete pipeline that discovers, extracts, validates, tracks, and presents sports sponsorship and commercial partnership information across a large brand universe (up to approximately 50,000 brands).

The system has two connected products:

1. **Data pipeline and intelligence backend** — discovers announcements and source evidence, extracts structured deal claims, resolves entities, detects renewals and other lifecycle events, validates dates and relationships, and publishes versioned brand-wise JSON files.
2. **Operations and exploration frontend** — lets operators configure and monitor ingestion, inspect pipeline health, review uncertain LLM suggestions, resolve entity/deal matches, approve or reject claims, and explore published data by brand and by captured entity type.

The LLM is an assistant, not the authority. It may extract facts, classify lifecycle events, suggest matches, and explain uncertainty. Deterministic validation and human decisions govern consequential changes. Every published fact must be traceable to evidence and its review/verification status.

### Primary outcomes

- The assignment hand-in in section 1.1: three named companies, claim-level CSV and JSON, verified facts only, held facts kept with a reason, one corrected deal with its history, and measured coverage, depth, accuracy, and cost.
- A searchable, auditable catalogue of sponsorship deals and related entities.
- Reliable historical backfill plus daily incremental discovery.
- Renewal, extension, termination, expiry, replacement, and rebranding detection without destroying prior contract history.
- A review queue for ambiguous, conflicting, incomplete, or low-confidence cases.
- A frontend to control pipeline runs and configuration, resolve review cases, and visualize the generated dataset.
- Stable, versioned JSON output organized by brand, with filters for brands, counterparties, sports, competitions, teams, deal categories, and lifecycle status.
- Measurable quality, coverage, freshness, cost, and operational reliability.

---

## 1.1 Assignment hand-in

This section is the binding scope for the repository we hand in. Sections 2 through 20 describe the product that scope must be able to grow into. Where they disagree with this section, this section wins for the hand-in.

The hand-in is a pipeline that runs with one command, a dataset of claim rows, an evaluation report, a cost table, a README, and a one-page design note. Nike will not be fully covered. That gap is reported. It is not filled by guessing.

### 1. Companies in scope

Only these three companies. A fact about any other company is out of the dataset.

| Brand value | What it is | Website | Strong identifier |
|---|---|---|---|
| Nike, Inc. | Sportswear company, Beaverton, Oregon | nike.com | Domain `nike.com` |
| Raley's | The Raley's Companies, grocery chain, West Sacramento, California | raleys.com | Domain `raleys.com` |
| Sierra Nevada Corporation | Aerospace and defense company, Sparks, Nevada | sncorp.com | Domain `sncorp.com` |

The `brand` field on every row is one of those three strings.

**In scope:** sponsorships of teams, leagues, events, and venues; naming rights; kit, apparel, and official supplier deals.

**Out of scope:** individual athlete endorsements. A deal with a named player, runner, or other athlete is not a team, league, event, or venue deal. Those proposals are held with reason `out_of_scope`. They are written out. They are not verified, and they are not deleted.

Deal type on a verified row is one of: team sponsorship, league sponsorship, event sponsorship, venue sponsorship, naming rights, kit or apparel, official supplier.

### 2. Claim-level output

One row per deal claim, in both `data/deals.csv` and `data/deals.jsonl`. A second source for the same sponsorship is a second row. A later correction is a third row. The CSV is rebuilt from the ledger on every run. It is a snapshot of unique claims, not a stack of daily files.

Required columns, in this order:

| Column | Rule |
|---|---|
| `brand` | Nike, Inc.; Raley's; or Sierra Nevada Corporation |
| `other_party` | The team, league, event, or venue. Blank on a held row when the party cannot be read from the quote |
| `deal_type` | One of the seven types above, or blank when held before type is established |
| `start_date` | `YYYY-MM-DD`, `YYYY-MM`, or `YYYY`. Blank when the source does not give it. Never invent a month or day |
| `end_date` | Same formats. Blank when unknown |
| `fee` | Amount and currency, only when the quoted sentence states both. Otherwise blank |
| `source_url` | The page that was fetched |
| `quoted_line` | The exact sentence the fact comes from |
| `confidence` | `high`, `medium`, or `low`, as defined in the README |
| `status` | `verified` or `held` |

Extra columns, required so history and review are visible in the same file: `claim_id`, `cluster_id`, `claim_action` (`announced`, `extended`, `ended`, or `unknown`), `resolution` (`winner`, `superseded`, or `contested`), `resolution_reason`, `held_reason`.

`fee` is copied from the quote. If the sentence has a number and no currency, or a currency and no amount, `fee` stays blank. The pipeline does not convert currencies and does not copy figures from another dataset. An unsupported fee is blanked before a row can be verified. It is not guessed.

### 3. Verified versus held

A row is **verified** only when every gate below passes. Anything else is **held** with a reason. Held rows stay in the file. Nothing is dropped. Only verified rows are the dataset a reviewer should trust. Confidence does not promote a held row.

Gates:

- The quoted sentence is a whitespace-normalized, case-folded substring of the fetched page. The model cannot invent a quote.
- The page and the quote are about the canonical company. A disagreeing domain blocks the match: `sncorp.com` is not `sierranevada.com`.
- The deal type is in scope. Athlete endorsements fail this gate.
- The other party appears in the quote, or a registry alias of that party does (`NFL` and `National Football League`).
- Every filled date and the fee, if present, appear in the quote. A date or fee the quote does not support is blanked. If the party is not in the quote, the row is held, because there is no deal without a party.
- The source is an official page of the brand or the counterparty, or a news article. Forums and social posts are held as `weak_source`.

Confidence, explained in the README: `high` is an official page, or the same cluster backed by two different registrable domains. `medium` is a single news article. Held rows are `low`. A second host raises confidence. It does not delete the first claim. Two copies of the same story on one host count as one source.

Hold reasons the report must be able to count:

| Reason | When |
|---|---|
| `quote_not_on_page` | The sentence is not in the fetched text |
| `wrong_entity` | Namesake, parent assumed from a subsidiary, or the brewery instead of the corporation |
| `out_of_scope` | Individual athlete endorsement, or a type outside the seven |
| `party_not_in_quote` | The other party is not supported by the sentence |
| `ambiguous_party` | The name still matches two registry entities |
| `weak_source` | Forum, social post, or other source below the bar |
| `unreadable` | Blocked, paywalled, or an empty JavaScript shell. No bypass |
| `missing_quote` | The proposal has no sentence to check |

### 4. Corporate identity

Identity is data, not a model guess. The registry stores the legal name, the website domain, aliases, negative entities, and parent or subsidiary links. A shared domain is proof. A disagreeing domain is proof the two are different, however close the names are. Name similarity alone never merges two companies. A party that still matches two aliases is held as `ambiguous_party`.

Parents and subsidiaries are not automatic:

- **Nike, Inc.** A Converse deal or a Jordan Brand deal counts for Nike only when the quote names Nike as the party. Nike the missile program and Project Nike are negative entities.
- **Raley's.** The legal parent is The Raley's Companies. Banner names such as Bel Air and Nob Hill Foods count only when the quote ties the deal to Raley's or The Raley's Companies. A different grocer with a similar name does not.
- **Sierra Nevada Corporation.** Sierra Nevada Brewing Company of Chico, California (`sierranevada.com`) is a different company and has sports deals. Those deals are held as `wrong_entity`. They are never verified as Sierra Nevada Corporation. A subsidiary of the aerospace company counts only when the quote names Sierra Nevada Corporation or a subsidiary the registry links to it, and the page is not the brewery.

### 5. One historical correction, with the history kept

Deals change. When sources disagree, or a later source corrects an end date or announces a renewal, every claim stays in the file with its source. The cluster is `(brand, other_party, deal_type)`. One row is `winner`. The others are `superseded` or `contested`. `resolution_reason` says why, in words a person can check: official host, then two independent domains, then an explicit renewal or ending in the quote, then the more specific date.

The hand-in must include at least one real cluster where a later claim corrects an earlier one. Both claims are present. The older claim is not overwritten. The pipeline does not invent this pair. It comes from pages the run actually fetched. Nike is the place to look, because league and kit deals there are renewed in public. If the first pass does not produce one, Nike queries are widened toward a known renewable league or kit relationship until two dated claims exist. If they still do not exist, the coverage report says so. A synthetic example is not a substitute.

`claim_action` is set by code from the quote: `announced`, `extended`, `ended`, or `unknown`. That is what makes the correction visible as a renewal or a changed end date rather than a second copy of the same sentence.

### 6. Coverage, depth, accuracy, and cost

Each pillar is a measured number in the repo, with the method written next to it.

| Pillar | What is measured | Where |
|---|---|---|
| Coverage | How much of what exists was found, and how we know. Raley's and Sierra Nevada Corporation are scored against a short expected-deal checklist, because their public universes are small. Sierra Nevada Corporation may correctly be zero verified rows and many `wrong_entity` holds. Nike is not given a recall percentage. The report lists deals found, Brave queries run, queries skipped, pages held by reason, and the budget left unspent. Nike's Wikipedia sponsorship section is a checklist and a seed URL, not a finished dataset. Athlete lines on that page are `out_of_scope`. One free EDGAR fetch for Nike (CIK 0000320187) is recorded to show that the 10-K does not name the kit deals. The demand-creation dollar figure is not a denominator, because most of it is athlete endorsements |
| Depth | For verified rows, the share with a party, a deal type, a quote, a source URL, a start date, an end date, and a fee. Blank dates and blank fees count as unknown, not as failure, when the source does not state them |
| Accuracy | Precision of verified rows against a human gold file, `data/eval/gold.jsonl`, target about 30 labelled claims. Field-level marks for brand, party, type, dates, fee, and quote. Held counts by reason. A fact on the wrong company is an accuracy failure |
| Cost | Per brand and per step: RSS reads, Brave searches, pages fetched, pages sent to the model, pages skipped because the hash matched, input tokens, output tokens, and estimated USD from `config/prices.toml` |

`data/coverage.json`, `data/cost.json`, and `reports/eval.md` are the three reports. The README points to them and states the verified rule and the confidence scale.

### 7. The AI judge is checked against people

A second model pass may score the same gold sample for evidence support. The evaluation report states agreement between that judge and the human labels, and the size of the labelled set. The accuracy number is the human comparison. The judge does not approve rows, and a row the judge likes is not verified unless the code gates passed. Judge model, prompt version, and rubric version are stored with the score. If the gold file is missing, the report says the set is unlabelled and still publishes hold counts. It does not invent a precision number.

### 8. Pages that fight back

Fetch is `httpx` plus `trafilatura`. A normal article does not go through a browser.

| Outcome | What the pipeline does |
|---|---|
| Empty JavaScript shell | Held as `unreadable`. Crawl4AI may render at most five high-value URLs per run, and only those. It is not the default fetcher |
| Blocked (HTTP 403, captcha, or a known block page) | Held as `unreadable`. Not retried in a loop |
| Paywalled | Held as `unreadable`. No login, no bypass |
| Unchanged page | Conditional fetch with `If-None-Match` and `If-Modified-Since`. A 304, or a matching content hash, skips the model |

The page is still recorded, with the reason, so coverage includes what we could not read.

### 9. What the repository contains

One command runs the pipeline:

```text
uv run sports-deals
```

`uv run sports-deals --refresh` re-fetches URLs already found and the last day's Google News RSS. It skips extraction when the page hash is unchanged, and it does not repeat the Brave backfill. Both commands read `OPENAI_API_KEY` and `BRAVE_SEARCH_API_KEY` from `.env`.

The hand-in also includes:

- `README.md` — how to run it, the verified rule, the confidence scale, and the hold reasons.
- `reports/eval.md` — labelled-set size, accuracy against that set, coverage method, and judge agreement with the human labels.
- `DESIGN.md` — one page, in the author's voice: architecture, the choke points actually hit, and how the same stages scale to 50,000 brands kept fresh daily. The design note is the author's thinking. The code may be written with AI tools. The note has to be defensible in the walkthrough.
- `data/deals.csv` and `data/deals.jsonl` — the claim dataset.
- `data/cost.json` and `data/coverage.json`.

Stack for this hand-in: Python 3.12, uv, Brave Search for the historical backfill, Google News RSS via `feedparser` for the daily pass, `httpx`, `trafilatura`, optional Crawl4AI capped at five pages, OpenAI structured outputs for proposals only, `pydantic`, and JSONL ledgers. Postgres, a web app, and a second extraction framework are the later sections of this document. They are not required to run the hand-in command.

---

## 2. Scope and assumptions

### 2.1 Data to capture

The system should capture, where available:

- Brand and its canonical identity.
- Sponsored party / counterparty: team, league, tournament, federation, venue, or event. Individual athlete endorsements are out of scope for the assignment hand-in (section 1.1). The later product may store an athlete entity, but an athlete deal is held as `out_of_scope` and is never verified.
- Sport and competition.
- Deal category. For the assignment hand-in the verified types are only: team sponsorship, league sponsorship, event sponsorship, venue sponsorship, naming rights, kit or apparel, and official supplier. Later categories (title sponsor, presenting partner, equipment, pouring rights, and others) are configuration for the product, and they are held until they map onto one of those seven.
- Fee: amount and currency only when the quoted sentence states both. No inference, no currency conversion, and no figure copied from another dataset. Otherwise the field is blank.
- Relationship description and rights/benefits, when stated.
- Announcement date and source publication date.
- Contract effective start and end dates, with date precision.
- Lifecycle event type and relationship to a prior deal.
- Evidence: source URL, publisher, exact supporting passage, source publication date, retrieval time, and source quality.
- Extraction, validation, and review metadata.
- Historical versions and event history.

Do not assume every source provides every field. Missing facts remain null/unknown; the system must not fabricate dates, deal values, rights, or relationships.

### 2.2 Explicit non-goals for the first release

- Automatically signing into paywalled sources, solving blocks, or bypassing access controls. A blocked, paywalled, or empty JavaScript page is held as `unreadable` (section 1.1). Crawl4AI may render at most five empty shells per run. It is not the default fetcher.
- Verifying an individual athlete endorsement. Those rows are held as `out_of_scope`.
- Treating an LLM-generated claim as verified without evidence and validation.
- Inferring that a deal ended only because its expected end date passed.
- Merging two deals solely because the brand and counterparty are the same.
- Replacing historical terms when a renewal is detected.
- Requiring Kafka or Kubernetes for a first production version unless measured throughput or deployment needs justify them.

### 2.3 Scale assumptions

Design for 50,000 brands, but do not run every expensive operation against every brand every day. Use tiered discovery schedules, source-level deduplication, cached pages, change detection, and prioritized revalidation. Track cost and coverage by brand and pipeline stage.

---

## 3. Product architecture

```text
                         OPERATIONS & EXPLORATION WEB APP
  ┌──────────────────────────────────────────────────────────────────────┐
  │ Dashboard | Runs & Schedules | Brand Explorer | Entity Explorer      │
  │ Review Queue | Deal Timeline | Sources & Evidence | Config & Audit    │
  └───────────────────────────────┬──────────────────────────────────────┘
                                  │ REST/JSON API
  ┌───────────────────────────────▼──────────────────────────────────────┐
  │                         APPLICATION API                              │
  │ Auth/RBAC | Search & Filters | Review Actions | Run Controls | Export │
  └───────────────┬───────────────────────────────┬──────────────────────┘
                  │                               │
        ┌─────────▼──────────┐          ┌─────────▼─────────────────────┐
        │ Workflow / Scheduler│          │ Read Models / Query Service  │
        │ Prefect             │          │ PostgreSQL + Search Index    │
        └─────────┬──────────┘          └─────────┬─────────────────────┘
                  │                               │
  ┌───────────────▼──────────────────────────────────────────────────────┐
  │                         DATA PIPELINE                                │
  │                                                                      │
  │ Brand Universe & Prioritization                                      │
  │          │                                                           │
  │          ▼                                                           │
  │ Historical Backfill ─────────────┐                                   │
  │ Daily Incremental Discovery ─────┼─► Source Fetch & Change Detection │
  │ Lifecycle / Revalidation ────────┘              │                    │
  │                                                 ▼                    │
  │                                    Document Normalization            │
  │                                                 │                    │
  │                                                 ▼                    │
  │                                    Extraction (rules + LLM)           │
  │                                                 │                    │
  │                                                 ▼                    │
  │                              Entity Resolution & Deal Matching       │
  │                                                 │                    │
  │                                                 ▼                    │
  │                              Validation & Conflict Detection        │
  │                                      │               │               │
  │                               Auto-accept       Human review         │
  │                                      └──────┬────────┘               │
  │                                             ▼                        │
  │                               Canonical Data + Claim History         │
  │                                             │                        │
  │                                             ▼                        │
  │                               Brand JSON Export / Versioning         │
  └──────────────────────────────────────────────────────────────────────┘
                  │                               │
          Object Storage                  PostgreSQL
          Raw documents,                  Canonical records,
          snapshots, JSON                 claims, events, audit
```

### 3.1 Recommended technology stack

| Layer | Recommended technology | Purpose |
|---|---|---|
| Frontend | Next.js + TypeScript | Operations console and data explorer |
| UI components | Tailwind CSS + a component library such as shadcn/ui | Consistent tables, forms, dialogs, filters |
| Charts | Apache ECharts or Recharts | Trends, distributions, coverage |
| Backend API | Python + FastAPI | Typed REST API and business logic |
| Schemas | Pydantic | Input/output validation |
| Workflow orchestration | Prefect | Backfill, scheduled discovery, retries, run visibility |
| Core database | PostgreSQL | Brands, entities, deals, claims, events, reviews, audit |
| Search | PostgreSQL full-text initially; OpenSearch if needed | Search across brands, entities, evidence |
| Object storage | S3-compatible storage | Raw HTML/PDF/text snapshots and JSON exports |
| Extraction | Python rules + LLM structured outputs | Claim extraction and event classification |
| Document parsing | Trafilatura/readability for HTML; Docling for PDFs and complex documents | Main-text extraction |
| Queue (optional) | Redis-backed queue or cloud queue | Decouple high-volume jobs if Prefect workers are insufficient |
| Observability | OpenTelemetry + Prometheus/Grafana or managed equivalents | Latency, failures, cost, throughput |
| Deployment | Docker; managed containers initially | Reproducible deployments |

Start with a modular monolith for the API and domain logic, plus separately scalable workers. Split services only when independent scaling or ownership makes it necessary.

---

## 4. Core data model

Keep **logical deals**, **contract terms**, **claims**, and **lifecycle events** separate. This is essential for renewals and auditability.

### 4.1 Main entities

#### Brand

```json
{
  "brand_id": "brand_nike",
  "canonical_name": "Nike",
  "legal_name": "Nike, Inc.",
  "aliases": ["Nike", "Nike Inc."],
  "website": "https://www.nike.com",
  "status": "active"
}
```

#### Counterparty / captured entity

Use a shared entity table with a controlled `entity_type`:

- `team`
- `athlete`
- `league`
- `competition`
- `tournament`
- `federation`
- `venue`
- `event`
- `organization`
- `media_property`
- `other`

```json
{
  "entity_id": "entity_example_fc",
  "canonical_name": "Example FC",
  "entity_type": "team",
  "aliases": ["Example Football Club"],
  "sport": "football",
  "country": "GB"
}
```

#### Logical deal

A logical deal represents the continuing commercial relationship. It can contain multiple contract terms over time.

```json
{
  "deal_id": "deal_123",
  "brand_id": "brand_nike",
  "counterparty_entity_id": "entity_example_fc",
  "deal_category": "kit_or_apparel",
  "sport": "football",
  "competition_id": null,
  "relationship_name": "Official Kit Partner",
  "current_status": "active",
  "verification_status": "verified"
}
```

#### Deal term / version

Each original contract period, renewal, or extension is represented as a separate term/version. Do not overwrite the previous term.

```json
{
  "deal_term_id": "term_123_2",
  "deal_id": "deal_123",
  "term_sequence": 2,
  "effective_from": {
    "value": "2026",
    "precision": "year"
  },
  "effective_until": {
    "value": "2030",
    "precision": "year"
  },
  "term_status": "current",
  "source_claim_ids": ["claim_901"]
}
```

#### Claim

A claim is an extracted assertion supported by one or more evidence passages. Store claims append-only; corrections create new claims and supersession links.

```json
{
  "claim_id": "claim_901",
  "subject_type": "deal",
  "subject_id": "deal_123",
  "predicate": "effective_until",
  "value": "2030",
  "value_precision": "year",
  "source_id": "source_77",
  "evidence_id": "evidence_77_2",
  "confidence": 0.97,
  "validation_status": "accepted",
  "review_status": "not_required",
  "observed_at": "2026-12-17T10:00:00Z"
}
```

#### Lifecycle event

```json
{
  "event_id": "event_456",
  "deal_id": "deal_123",
  "event_type": "renewal",
  "announced_at": "2025-06-01",
  "effective_at": null,
  "related_term_id": "term_123_2",
  "evidence_ids": ["evidence_77_2"],
  "status": "confirmed"
}
```

#### Source and evidence

Store source metadata separately from evidence passages.

**Source fields:** `source_id`, URL, canonical URL, publisher, source type, publication date, first-seen time, last-fetched time, content hash, HTTP metadata, source reliability tier, fetch status.

**Evidence fields:** `evidence_id`, `source_id`, document ID, exact text passage, page/section/offset, language, extraction timestamp, and optional screenshot/page reference.

### 4.2 Important date semantics

Never collapse these into one date:

- `announced_at`: when the announcement was made.
- `effective_from`: when the contract term begins.
- `effective_until`: when the term is stated to end.
- `observed_at`: when the pipeline first observed the claim.
- `source_published_at`: publication timestamp reported by the source.

Preserve date precision: exact date, month, year, or unknown. Do not convert a year-only date into an invented day or month.

### 4.3 Relationship and term rules

- A renewal normally remains attached to the same logical deal but creates a new deal term.
- A different deal category with the same counterparty is usually a separate logical deal.
- A replacement partner is a new logical deal; the prior relationship receives an appropriate lifecycle event only when evidence supports it.
- A team rename or brand legal-name change should update entity aliases/canonical identity through an entity-change record, not create a false new entity.
- If a source says “renewed” but gives no new end date, record the renewal event and leave the new end date unknown.
- A passed expected end date is not proof of expiry or termination.

---

## 5. Data acquisition strategy

Use three distinct discovery lanes.

### 5.1 Historical backfill

Run once initially, then rerun selectively to close coverage gaps.

For each brand:

1. Resolve the brand identity, aliases, legal name, website, and known subsidiaries where in scope.
2. Search the brand's official newsroom and partnership pages.
3. Search from both perspectives:
   - Brand + sponsorship/partnership terms.
   - Counterparty + brand name.
4. Search historical announcements for active, expired, renewed, extended, terminated, and replaced deals.
5. Search relevant sports, leagues, clubs, athletes, events, and trade publications.
6. Fetch and archive source documents.
7. Extract claims and candidate deals.
8. Resolve entities and match existing deals.
9. validate claims and route uncertain cases to review.
10. Publish the brand export after the configured acceptance criteria are met.

Use query templates by sport and deal category. Maintain query templates as versioned configuration rather than hardcoding them into workers.

### 5.2 Daily incremental discovery

Do not search only for “yesterday.” Use a rolling 3–7 day publication-date lookback to catch delayed indexing and late-published pages. Validate the actual publication date in the retrieved source.

Daily run:

1. Load active brand universe and tier/priority.
2. Run new-announcement queries for the rolling lookback window.
3. Run lifecycle queries for renewals, extensions, terminations, replacements, and rebrands.
4. Poll configured official newsroom/RSS/sitemap pages where available.
5. Re-fetch high-priority active-deal source URLs to detect changed content.
6. Normalize URLs and deduplicate documents using canonical URL and content hash.
7. Extract claims only from new or changed documents.
8. Match claims to existing deals and terms.
9. validate, auto-accept or create review cases.
10. Update only changed canonical records and affected brand exports.
11. Record run metrics and advance watermarks only for successfully completed brands/shards.

Use a persistent watermark per brand or shard. A failed brand run must not advance its watermark. Make each stage idempotent so retries do not create duplicate sources, claims, deals, or events.

### 5.3 Scheduled revalidation and coverage jobs

| Frequency | Job | Purpose |
|---|---|---|
| Daily | Incremental announcement and lifecycle discovery | Detect new facts and changes |
| Daily | Review queue SLA checks | Surface old or high-impact unresolved cases |
| Weekly | Revalidate upcoming/important active deals | Detect updated terms and source changes |
| Weekly | Retry failed brands/sources | Recover from transient errors |
| Monthly | Coverage and counterparty gap analysis | Find under-covered brands, sports, and entity types |
| Monthly | Source quality analysis | Detect poor-performing sources |
| Quarterly | Targeted historical rediscovery | Find older deals missed by prior backfill |

### 5.4 Query and cost prioritization

For 50,000 brands, use tiers:

- **Tier 1:** high-value/high-activity brands; daily broad discovery and more frequent revalidation.
- **Tier 2:** medium activity; daily targeted queries and weekly broader checks.
- **Tier 3:** low activity; lower query budget, periodic broad scans, and event-triggered refresh.

Prioritize by known deal volume, historical update frequency, brand importance, source availability, and recent activity. Expose per-brand query budget and spend in the UI.

---

## 6. Document processing and extraction

### 6.1 Ingestion and normalization

For each candidate source:

1. Normalize and canonicalize URL.
2. Check URL and content-hash deduplication.
3. Fetch within source terms and configured rate limits.
4. Store raw response/snapshot and fetch metadata.
5. Extract readable text; preserve headings, tables, and page/section boundaries.
6. Detect language and publication date.
7. Record source reliability tier and extraction quality.
8. Create document chunks with stable offsets and evidence references.

Do not discard the original document. Keep a reproducible raw snapshot or permitted archival representation for audit and reprocessing.

Pages that fight back are a status, not a hole in the report:

- **JavaScript.** `httpx` and `trafilatura` are the default. If the body is an empty shell, the URL is held as `unreadable`. Crawl4AI may render at most five high-value shells per run.
- **Blocked.** HTTP 403, a captcha, or a known block page is held as `unreadable`. It is not retried in a loop.
- **Paywalled.** A login wall or a truncated subscriber page is held as `unreadable`. The pipeline does not sign in and does not bypass the wall.

An unchanged page, detected with `If-None-Match`, `If-Modified-Since`, or a matching content hash, is not extracted again. The coverage report counts all three unreadable outcomes.

### 6.2 Extraction approach

Use a staged extraction process:

1. **Rules and metadata extraction:** dates, URLs, publisher, names, structured press-release metadata.
2. **LLM structured extraction:** deal parties, deal type, sport, competition, terms, lifecycle language, evidence passages.
3. **Deterministic validation:** required fields, type checks, date semantics, source/evidence linkage, allowed enumerations.
4. **Entity resolution:** map extracted names to canonical entities or propose new entities.
5. **Deal matching:** match to an existing logical deal or propose a new one.
6. **Confidence and review routing:** decide whether the result can be accepted automatically.

Require the LLM to return evidence text or exact document spans for every material claim. Reject unsupported fields. An LLM confidence score alone is not a validation result.

### 6.3 Suggested extraction output

```json
{
  "announcement_type": "renewal",
  "brand_candidate": "Nike, Inc.",
  "counterparty_candidate": "Example Football Club",
  "counterparty_type": "team",
  "sport": "football",
  "deal_category": "kit_or_apparel",
  "relationship_name": "Official Kit Partner",
  "announced_at": "2025-06-01",
  "effective_from": null,
  "effective_until": {
    "value": "2030",
    "precision": "year"
  },
  "related_existing_deal_id": "deal_123",
  "evidence": [
    {
      "quote": "The club has extended its partnership with Nike through 2030.",
      "source_url": "https://example.com/announcement",
      "section": "Partnership announcement"
    }
  ],
  "llm_confidence": 0.97,
  "review_reasons": []
}
```

The output is a candidate assertion, not a direct database update.

---

## 7. Entity resolution and deal lifecycle engine

### 7.1 Entity resolution

Resolve brand and counterparty names against canonical entity tables.

Signals:

- Exact canonical name or alias.
- Official website/domain.
- Legal name and known parent/subsidiary relationship.
- Sport, country, league, and organization context.
- Source wording and surrounding evidence.

Outcomes:

- Exact match: use canonical entity.
- Strong candidate but not conclusive: send entity-match review.
- No candidate: propose a new entity for review or controlled auto-creation if policy permits.
- Conflicting identity: block publication until resolved.

Keep aliases with provenance and validity dates. Never merge entities based only on similar names. For the hand-in, the registry is the three companies in section 1.1. Nike, Inc. does not absorb Converse or Jordan Brand unless the quote names Nike. The Raley's Companies does not absorb Bel Air or Nob Hill Foods unless the quote ties the deal to Raley's. Sierra Nevada Corporation does not absorb Sierra Nevada Brewing Company. A disagreeing domain is enough to hold the row as `wrong_entity`.

### 7.2 Deal matching

Use deterministic filters first:

- Same canonical brand.
- Same canonical counterparty.
- Compatible deal category.
- Compatible sport/competition context.
- Existing relationship and term history.

Then use a scoring model or LLM suggestion for ambiguous candidates. A possible initial heuristic is:

`match_score = 0.35 × brand_match + 0.30 × counterparty_match + 0.20 × deal_type_match + 0.15 × lifecycle_context_match`

These are starting weights only. Calibrate them against labeled historical examples before production use.

Do not merge solely because brand and counterparty match. One brand can have several simultaneous agreements with the same club (for example, kit supplier and training-wear partner).

### 7.3 Lifecycle event types

Support at least:

- `new_deal`
- `renewal`
- `extension`
- `early_termination`
- `confirmed_expiry`
- `replacement`
- `rebranding_or_name_change`
- `amendment`
- `uncertain`

Lifecycle classification must include evidence and a proposed relationship to an existing deal/term.

### 7.4 Renewal handling example

The hand-in must contain one real cluster like this, taken from pages the pipeline fetched, not from this example. Both claims remain. The older one is marked superseded or contested. See section 1.1.

Suppose the existing term says the relationship runs through 2025. A later official announcement says the partnership is extended through 2030.

Expected handling:

1. Create a new source and evidence record.
2. Extract a `renewal` or `extension` event.
3. Match the brand, counterparty, and deal category to the existing logical deal.
4. Create a new term/version; preserve the old term.
5. Set the new end date to 2030 only if supported by the evidence.
6. Do not invent the new start date if it is not stated.
7. Update the current deal view and export, retaining complete term/event history.
8. Route to human review if the match or date interpretation is ambiguous.

### 7.5 Conflict resolution

If two credible sources disagree:

- Keep both claims and their evidence.
- Compare source reliability, recency, directness, and whether one source explicitly corrects another.
- Do not silently overwrite the older claim.
- Create a conflict review case when the conflict affects a published material field.
- After resolution, record the reviewer, decision, rationale, selected claim, and superseded claim.

---

## 8. Validation and quality gates

Validation is layered. A record can pass schema validation but still require human review for factual ambiguity.

### 8.1 Validation categories

| Category | Checks |
|---|---|
| Schema | Required fields, types, enumerations, valid JSON |
| Evidence | Every material claim has a source and supporting passage |
| Source | URL validity, source identity, publication date, source tier |
| Entity | Brand/counterparty canonical match or approved new entity |
| Deal | Correct relationship, category, and no accidental duplicate |
| Dates | Date precision, chronology, announcement vs effective dates |
| Lifecycle | Renewal/extension/termination classification supported by wording |
| Conflict | Contradictory claims detected and handled |
| Provenance | Extraction version, model/prompt version, observed time |
| Export | Stable IDs, schema version, no invalid/unreviewed claims in verified view |

### 8.2 Auto-accept, review, and reject

Use policy thresholds that are calibrated with evaluation data.

**Auto-accept only when all required conditions hold:**

- Evidence is present and supports the extracted claim.
- Source meets configured quality requirements.
- Brand and counterparty resolution are sufficiently strong.
- Deal match is unambiguous.
- Date interpretation passes deterministic checks.
- No material unresolved conflict exists.
- The claim type is permitted for automated acceptance.

**Human review when any of the following applies:**

- Multiple plausible brand or counterparty matches.
- New entity creation or entity merge is proposed.
- Multiple existing deals are plausible matches.
- Renewal vs new deal is ambiguous.
- Source wording does not clearly establish the date or lifecycle event.
- Credible sources conflict.
- Important field has low extraction confidence or weak evidence.
- Deal category is unknown or outside the taxonomy.
- LLM output and deterministic rules disagree.
- A correction would materially change an already published deal.

**Reject or quarantine when:**

- No usable source/evidence exists.
- The document is irrelevant or does not establish a sponsorship relationship.
- The claim is malformed or impossible to validate.
- The source is disallowed or violates access policy.
- The content is a duplicate with no new information.

Keep rejected candidates and reasons for evaluation, unless retention policy requires deletion.

### 8.3 Human review decision options

Every review case should support:

- Approve as suggested.
- Approve with edits.
- Link to an existing brand/entity/deal.
- Create a new entity or deal.
- Split a candidate into multiple deals.
- Mark as duplicate and link to canonical record.
- Reject as unsupported/irrelevant.
- Defer / request more evidence.
- Escalate conflict.

Require a reason for consequential overrides. Store before/after values and reviewer identity in an append-only audit log.

---

## 9. Human-in-the-loop operations frontend

The frontend is not just a dashboard. It is the control plane for the pipeline and the workbench for resolving uncertainty.

### 9.1 Navigation and primary screens

#### A. Overview dashboard

Show:

- Total brands configured and brands processed.
- Total logical deals and deal terms.
- New deals, renewals, extensions, terminations, and conflicts detected over time.
- Review queue size and aging.
- Pipeline success/failure rate.
- Source freshness and coverage.
- Auto-accept vs human-review vs rejected counts.
- Estimated cost per brand and per accepted deal.
- Last successful backfill and incremental run.

Filters: date range, brand tier, sport, source type, lifecycle type, and status.

#### B. Pipeline runs and scheduler control

Operators can:

- Start a full or targeted historical backfill.
- Start incremental discovery for selected brands or tiers.
- Re-run failed stages.
- Reprocess a source/document with a selected extractor version.
- Pause/resume schedules.
- Change query templates, tier budgets, and run frequency (permission controlled).
- View run status, stage timings, logs, retry counts, and errors.
- Inspect per-brand outcomes and watermark positions.

Controls should use confirmation dialogs for expensive or destructive actions. A run should be cancellable where safe. Do not allow UI actions to bypass backend validation or create direct canonical updates.

#### C. Brand explorer

Brand list/table with:

- Canonical brand name and aliases.
- Brand tier and status.
- Number of deals and active terms.
- Sports and entity types represented.
- Last discovery run and last update.
- Verification/coverage status.
- Review cases pending.
- Estimated ingestion cost.

Brand detail page tabs:

1. Overview.
2. Deals.
3. Counterparties.
4. Sources and evidence.
5. Lifecycle timeline.
6. Review history.
7. Export and schema.

Actions: run discovery for this brand, revalidate its deals, view/download JSON, and inspect source coverage.

#### D. Deal explorer

Search and filter all deals by:

- Brand.
- Counterparty/entity.
- Entity type.
- Sport.
- Competition.
- Deal category.
- Lifecycle/current status.
- Verification/review status.
- Effective date range.
- Source publisher/type.
- Country/region where captured.

Table columns should include brand, counterparty, entity type, sport, category, current status, current term dates, verification status, last observed, and source count.

Deal detail page:

- Relationship summary.
- Current canonical fields.
- All contract terms/versions.
- Lifecycle events in chronological order.
- Evidence passages and source links.
- Claims and validation outcomes.
- Change history and export representation.

#### E. Entity explorer

Provide a separate explorer for all captured entities, not just brands.

Filter by:

- Entity type: team, athlete, league, competition, tournament, federation, venue, event, organization, media property, other.
- Sport.
- Country.
- Canonical name/alias.
- Linked brands.
- Linked deals.
- Entity resolution status.
- Pending merge/alias review.

Entity detail page should show aliases, identity provenance, related entities, all linked deals, brands, and source evidence. Support controlled alias addition and merge proposals with review/audit.

#### F. Human review queue

This is a first-class product feature.

Queue views:

- My assigned cases.
- Unassigned cases.
- High priority.
- Conflicting sources.
- Entity resolution.
- Deal matching.
- Renewal/lifecycle ambiguity.
- Date ambiguity.
- New entity/deal proposals.
- Aging / SLA breached.

Each review item should show:

1. Candidate claim and proposed change.
2. Existing canonical deal/entity, if any.
3. Side-by-side old vs proposed values.
4. LLM explanation and confidence (clearly labeled as model output).
5. Exact evidence passage with source link and publication date.
6. Other supporting or conflicting sources.
7. Validation checks and failed checks.
8. Similar existing deals to help avoid duplicate creation.
9. Impact preview: affected brand export and downstream counts.

Reviewer actions should be explicit and auditable. Bulk approval is permitted only for low-risk, homogeneous cases and should still record individual decisions.

#### G. Source explorer

Search sources and documents by URL, publisher, date, brand, entity, content hash, fetch status, and extraction status. Show raw/normalized text where policy permits, evidence spans, document processing errors, and claims extracted from each source.

#### H. Data visualization and analytics

Provide charts and tables for:

- Deals by brand and sport.
- Deals by entity type.
- Sponsorship categories by brand.
- Brand-to-entity relationship network.
- Deals by country/competition.
- New deals and lifecycle events over time.
- Contract term duration distribution (only where dates are sufficiently precise).
- Upcoming stated end dates.
- Sources and evidence coverage.
- Review outcomes and disagreement rates.
- Data completeness by field and brand tier.

Visualizations must be filterable and drill down to the underlying records. A chart must never be the only way to access the data.

### 9.2 Global filter behavior

Filters should compose and be shareable through URL query parameters. At minimum:

- Brand (multi-select/search).
- Entity type.
- Entity name.
- Sport.
- Competition.
- Deal category.
- Lifecycle status.
- Verification status.
- Date range.
- Source tier/publisher.
- Country.

When a brand is selected, the entity filter should show entities connected to that brand, while still allowing the user to switch to all entities. When an entity is selected, show all associated brands and deals. Display active filter chips and provide a clear-all action.

### 9.3 Suggested frontend layout

```text
┌────────────────────────────────────────────────────────────────────┐
│ Sponsorship Intelligence                 Search       User / Role  │
├──────────────┬─────────────────────────────────────────────────────┤
│ Overview     │ Page title                         Date range        │
│ Pipeline     │ [KPI cards]                                          │
│ Reviews      │ [Global filters: Brand | Entity type | Sport | ...]  │
│ Brands       │                                                     │
│ Deals        │ [Chart / table / timeline]                           │
│ Entities     │                                                     │
│ Sources      │ [Selected record detail / evidence panel]            │
│ Analytics    │                                                     │
│ Settings     │                                                     │
└──────────────┴─────────────────────────────────────────────────────┘
```

### 9.4 Roles and permissions

| Role | Permissions |
|---|---|
| Viewer | Explore and view approved data |
| Analyst/reviewer | Review cases, approve/reject claims, propose entity corrections |
| Operator | Start/retry runs, manage assignments, inspect operational details |
| Admin | Manage users, permissions, taxonomies, schedules, thresholds, and system configuration |

Require authentication, role-based authorization, and audit logging for every write action. Separate “run pipeline” permission from “approve canonical data” permission.

---

## 10. API design

Use versioned REST endpoints. Representative routes:

### Read and exploration

```text
GET  /api/v1/dashboard/summary
GET  /api/v1/brands
GET  /api/v1/brands/{brand_id}
GET  /api/v1/brands/{brand_id}/deals
GET  /api/v1/brands/{brand_id}/export
GET  /api/v1/deals
GET  /api/v1/deals/{deal_id}
GET  /api/v1/entities
GET  /api/v1/entities/{entity_id}
GET  /api/v1/sources
GET  /api/v1/reviews
GET  /api/v1/reviews/{review_id}
GET  /api/v1/analytics/deals-by-sport
GET  /api/v1/analytics/deals-by-entity-type
```

### Pipeline controls

```text
POST /api/v1/runs/backfill
POST /api/v1/runs/incremental
POST /api/v1/runs/{run_id}/cancel
POST /api/v1/runs/{run_id}/retry
POST /api/v1/brands/{brand_id}/rediscover
POST /api/v1/sources/{source_id}/reprocess
GET  /api/v1/runs
GET  /api/v1/runs/{run_id}
GET  /api/v1/schedules
PATCH /api/v1/schedules/{schedule_id}
```

### Review actions

```text
POST /api/v1/reviews/{review_id}/assign
POST /api/v1/reviews/{review_id}/approve
POST /api/v1/reviews/{review_id}/reject
POST /api/v1/reviews/{review_id}/edit-and-approve
POST /api/v1/reviews/{review_id}/defer
POST /api/v1/reviews/{review_id}/escalate
POST /api/v1/entities/{entity_id}/propose-merge
POST /api/v1/entities/{entity_id}/add-alias
```

Use pagination, validated filter parameters, consistent error formats, idempotency keys for write operations, and optimistic concurrency/version checks for review decisions.

---

## 11. Brand-wise JSON export contract

The assignment hand-in does not use this layout. It publishes one claim per row in `data/deals.csv` and `data/deals.jsonl`, with the columns in section 1.1. This section is the later per-brand export, generated from those claims once the product needs a brand file. Verified and held claims stay distinguishable. A held claim is never written as verified.

Publish one file per brand, plus an optional global index.

Suggested layout:

```text
exports/
  schema-version.json
  brands/
    brand_nike.json
    brand_adidas.json
  index.json
```

### 11.1 Example brand export

```json
{
  "schema_version": "1.0.0",
  "generated_at": "2026-12-17T12:00:00Z",
  "brand": {
    "brand_id": "brand_nike",
    "canonical_name": "Nike",
    "aliases": ["Nike, Inc."]
  },
  "summary": {
    "deal_count": 1,
    "active_deal_count": 1,
    "counterparty_count": 1
  },
  "deals": [
    {
      "deal_id": "deal_123",
      "counterparty": {
        "entity_id": "entity_example_fc",
        "canonical_name": "Example FC",
        "entity_type": "team",
        "sport": "football"
      },
      "deal_category": "kit_or_apparel",
      "relationship_name": "Official Kit Partner",
      "current_status": "active",
      "verification_status": "verified",
      "current_term": {
        "term_id": "term_123_2",
        "effective_from": null,
        "effective_until": {
          "value": "2030",
          "precision": "year"
        }
      },
      "terms": [],
      "lifecycle_events": [],
      "claims": [],
      "sources": []
    }
  ]
}
```

The example is illustrative. Production exports should include the complete term, event, claim, and source structures required by downstream consumers.

### 11.2 Export rules

- Stable IDs must survive reprocessing and re-export.
- Include `schema_version` and `generated_at`.
- Keep verified and unverified/pending data distinguishable.
- Do not silently publish pending claims as verified.
- Preserve date precision and null values.
- Include source/evidence references for material facts.
- Sort arrays deterministically for stable diffs.
- Write to a temporary object and atomically promote it after validation.
- Generate only changed brand files where possible.
- Keep export history or object versions for rollback.
- Validate every file against a JSON Schema before publication.

Offer API filtering and downloadable JSON for a single brand, a set of brands, or the full dataset subject to permissions and export limits.

---

## 12. Storage design and key tables

Suggested PostgreSQL tables:

| Table | Purpose |
|---|---|
| `brands` | Canonical brands |
| `brand_aliases` | Brand names and domains with provenance |
| `entities` | Teams, athletes, leagues, venues, and other counterparties |
| `entity_aliases` | Alternate names and identity provenance |
| `entity_relationships` | Parent/child, renamed, affiliated, and other links |
| `sources` | Source URLs, publisher, fetch metadata, hashes |
| `documents` | Normalized document text and parsing metadata |
| `evidence` | Exact evidence passages and document offsets |
| `deals` | Logical sponsorship relationships |
| `deal_terms` | Original and renewed contract periods |
| `claims` | Append-only extracted assertions |
| `lifecycle_events` | Renewal, extension, termination, etc. |
| `claim_conflicts` | Conflicting claims and resolution status |
| `review_cases` | Human review work items |
| `review_decisions` | Immutable review outcomes |
| `pipeline_runs` | Run metadata and status |
| `pipeline_tasks` | Per-brand/stage execution details |
| `brand_refresh_state` | Per-brand watermarks and last successful run |
| `query_templates` | Versioned search templates |
| `pipeline_config` | Versioned operational configuration |
| `audit_log` | User and system changes |
| `export_versions` | Published export metadata and object locations |

Use foreign keys, unique constraints, and indexes for common joins and filters. Add partial indexes for active review cases and current deal terms. Partition high-volume append-only tables only when measured size/query patterns justify it.

---

## 13. Pipeline orchestration and failure handling

### 13.1 Workflow stages

A Prefect flow can be structured as:

```text
run_brand_batch
  ├── load_brand_config
  ├── discover_candidates
  ├── fetch_and_deduplicate_sources
  ├── normalize_documents
  ├── extract_claims
  ├── resolve_entities
  ├── match_deals_and_terms
  ├── validate_claims
  ├── create_review_cases_or_accept
  ├── update_canonical_views
  ├── export_changed_brands
  └── record_metrics_and_watermark
```

### 13.2 Reliability requirements

- Idempotent tasks and deterministic identifiers where possible.
- Retries with exponential backoff for transient fetch/provider failures.
- Dead-letter/quarantine handling for repeated failures.
- Per-brand and per-source status tracking.
- Watermark advancement only after the corresponding scope completes successfully.
- Safe cancellation and resumability.
- Concurrency/rate limits per domain and provider.
- Content-hash change detection to avoid unnecessary extraction.
- Run-level and brand-level logs and metrics.
- Alerts for failure spikes, stale data, growing review queues, and budget overruns.

### 13.3 Change detection

Track:

- Canonical URL.
- Content hash.
- ETag and Last-Modified where provided.
- Publication date.
- First-seen and last-fetched timestamps.

If the content changes, create a new document version and extract new claims. Do not mutate the old source snapshot or delete prior claims.

---

## 14. Evaluation framework

Evaluation must measure extraction quality and end-to-end dataset quality, not just whether the pipeline ran.

### 14.1 Build a gold evaluation set

Create a human-labeled dataset spanning:

- Major and smaller brands.
- Different sports and countries.
- Teams, leagues, events, and venues. Athlete endorsements are negative examples for the hand-in: a correct pipeline holds them as `out_of_scope` and does not verify them.
- New deals and all lifecycle event types.
- Explicit and ambiguous dates.
- Multiple simultaneous deals between the same parties.
- Conflicting sources and corrections.
- Negative examples: articles that mention a brand and team but do not establish a sponsorship.

Split by brand/source/time to reduce leakage. Maintain a versioned annotation guide and adjudicate disagreements.

### 14.2 Metrics

| Area | Metrics |
|---|---|
| Discovery | Relevant-source recall, source precision, brand coverage |
| Extraction | Precision/recall/F1 per field and per claim type |
| Evidence | Evidence-span precision, evidence support rate |
| Entity resolution | Precision/recall, false merge rate, unresolved rate |
| Deal matching | Precision/recall, duplicate rate, incorrect merge rate |
| Lifecycle | Renewal/extension/termination classification F1 |
| Dates | Exact-date accuracy, year-level accuracy, precision preservation |
| Review | Human overturn rate, reviewer agreement, time to resolution |
| Export | Schema pass rate, referential integrity, deterministic diff rate |
| Operations | Success rate, freshness, latency, retries, cost per brand/deal |

Track performance separately for auto-accepted and human-reviewed records.

### 14.3 AI judge usage

An AI judge can score evidence support, completeness, relevance, and consistency. For the hand-in, the accuracy number is precision of verified rows against the human file `data/eval/gold.jsonl`. The judge is run on that same sample, and `reports/eval.md` states how often the judge agrees with the human labels. The judge is not a substitute for that file, and it cannot mark a row verified.

- Provide the judge with the source passage and extracted claim.
- Ask it to identify unsupported fields and contradictory evidence.
- Store judge model/version, rubric version, output, and score.
- Calibrate against human-labeled examples.
- Sample auto-accepted records for human audit.
- Do not let the judge approve its own uncertain output without independent policy checks.

### 14.4 Acceptance tests

At minimum, test:

1. New deal with explicit start and end dates.
2. New deal with year-only date precision.
3. Renewal with a new end date.
4. Renewal with no new end date.
5. Extension that changes only one term boundary.
6. Early termination with explicit evidence.
7. Expected end date passes but no expiry announcement exists.
8. Replacement partner announcement.
9. Two simultaneous deal categories for the same brand and team.
10. Brand/counterparty aliases and renamed entities.
11. Conflicting official and secondary sources.
12. Delayed indexing inside the rolling lookback window.
13. Same source processed twice without duplicate records.
14. Changed source content creates a new document version.
15. Failed brand run does not advance its watermark.
16. Human reviewer edits an extracted date and the audit log preserves both values.
17. Rejected claim does not appear as verified in the export.
18. Export schema validation and stable IDs.
19. Filter by brand, then entity type, then entity, and drill down to deals/evidence.
20. Reviewer permissions prevent unauthorized canonical updates.

---

## 15. Security, governance, and audit

- Authenticate all users and enforce role-based permissions on the API.
- Keep secrets in a secret manager; never expose provider keys to the browser.
- Use least-privilege service accounts and database roles.
- Apply rate limits and domain-level crawling policies.
- Respect source terms, robots directives, copyright, and access restrictions.
- Record data provenance and model/prompt versions.
- Keep immutable audit events for human decisions and canonical changes.
- Define retention and deletion policies for raw content and user data.
- Avoid logging secrets or unnecessary personal data.
- Make export permissions explicit, especially for bulk downloads.

---

## 16. Repository structure

```text
sports-deals-intelligence/
├── apps/
│   └── web/                       # Next.js frontend
├── services/
│   └── api/                       # FastAPI application
├── workers/
│   ├── discovery/
│   ├── ingestion/
│   ├── extraction/
│   ├── entity_resolution/
│   ├── deal_matching/
│   ├── validation/
│   ├── lifecycle/
│   └── export/
├── workflows/                     # Prefect flows and schedules
├── packages/
│   ├── schemas/                   # Pydantic and JSON Schema
│   ├── domain/                    # Deal/entity business rules
│   ├── source_connectors/
│   ├── llm/
│   └── observability/
├── migrations/
├── configs/
│   ├── query_templates/
│   ├── taxonomies/
│   └── policies/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── evaluation/
│   └── end_to_end/
├── infra/
│   ├── docker/
│   └── deployment/
├── docs/
└── README.md
```

---

## 17. Delivery roadmap

### Phase 1 — Foundation and schema

- Finalize taxonomy and data contracts.
- Implement PostgreSQL schema and migrations.
- Implement brand/entity identity and alias handling.
- Implement source/evidence/claim provenance.
- Add JSON Schema and sample exports.
- Add API authentication and roles.

**Exit criteria:** A manually seeded brand, entity, deal, term, claim, and source can be stored, queried, audited, and exported.

### Phase 2 — Discovery and historical backfill

- Build query templates and source connectors.
- Implement fetch, parsing, deduplication, and snapshots.
- Add structured extraction and deterministic validation.
- Run a pilot backfill on a representative brand sample.
- Measure recall, precision, cost, and source coverage.

**Exit criteria:** Pilot brands produce traceable candidate deals with quality metrics and repeatable runs.

### Phase 3 — Entity/deal matching and lifecycle

- Implement canonical entity resolution.
- Implement logical deal matching.
- Add deal terms and lifecycle events.
- Add conflict detection and claim supersession.
- Add review-case creation and policy routing.

**Exit criteria:** Renewal, extension, termination, replacement, and ambiguous cases are represented without overwriting history.

### Phase 4 — Human review and operations frontend

- Build dashboard and run controls.
- Build brand, deal, entity, and source explorers.
- Build review queue and side-by-side evidence review.
- Implement approve/edit/reject/defer/escalate actions.
- Add audit trail and role enforcement.

**Exit criteria:** An operator can run a targeted job and a reviewer can resolve a case entirely through the UI.

### Phase 5 — Visualization and exports

- Build global filters and drill-down analytics.
- Add entity-type and brand-level visualizations.
- Implement versioned brand-wise JSON exports.
- Add export validation, history, and rollback.
- Add API download endpoints.

**Exit criteria:** Users can filter by brand and captured entity types, inspect the underlying deals/evidence, and retrieve valid JSON.

### Phase 6 — Daily incremental production

- Add rolling-window daily discovery.
- Add lifecycle discovery and active-deal revalidation.
- Add per-brand watermarks, retries, and resumability.
- Add tiered query budgets and cost dashboards.
- Add alerting and operational runbooks.

**Exit criteria:** Daily jobs run idempotently, failed scopes recover safely, and changed brands are re-exported.

### Phase 7 — Scale and continuous quality

- Expand from pilot to larger brand tiers.
- Tune concurrency, caching, and storage.
- Calibrate confidence thresholds against human labels.
- Add regular quality audits and historical rediscovery.
- Optimize search/indexing based on real UI usage.

**Exit criteria:** Service-level targets for freshness, quality, cost, and availability are met at the intended scale.

---

## 18. Suggested first-release scope

The first thing that ships is the assignment hand-in in section 1.1: the three companies, claim-level CSV and JSON, fees only when the quote states amount and currency, verified versus held with reasons, identity for parents and subsidiaries, one real correction with its claim history, coverage, depth, accuracy, and cost, the judge checked against human labels, unreadable-page handling, and `uv run sports-deals` plus the README, `reports/eval.md`, and a one-page `DESIGN.md`.

The product release after that hand-in should include:

1. PostgreSQL schema for brands, entities, sources, evidence, deals, terms, claims, lifecycle events, and reviews.
2. Historical backfill for a representative pilot set.
3. Daily rolling-window discovery for the same pilot set.
4. Renewal/extension detection with term history.
5. Evidence-backed extraction and deterministic validation.
6. Human review queue with approve, edit, reject, and defer.
7. Brand explorer, deal explorer, and entity explorer.
8. Global filters for brand, entity type, sport, deal category, status, and date.
9. Brand-wise JSON export with schema validation.
10. Dashboard for run status, review backlog, quality, freshness, and cost.

Expand brand coverage only after measuring the pilot's discovery recall, false-merge rate, lifecycle accuracy, reviewer workload, and cost.

---

## 19. Key product and engineering decisions

| Decision | Recommendation | Reason |
|---|---|---|
| Renewal representation | Same logical deal, new term/version | Preserves contract history |
| Claims storage | Append-only | Enables audit and correction |
| LLM role | Suggest/extract/classify, never silently commit | Limits unsupported canonical changes |
| Review routing | Policy-driven and risk-based | Focuses human effort where needed |
| Daily search | Rolling 3–7 day window plus source polling | Handles indexing delays and source updates |
| Expiry | Require explicit evidence for confirmed expiry | Avoids false termination |
| Entity model | Shared typed entity registry | Supports filtering across all captured entity types |
| Assignment output | One claim per row, CSV and JSON, section 1.1 columns | Matches the hand-in. Brand JSON is a later export |
| Exports | Versioned per-brand JSON | Stable downstream integration after the hand-in |
| UI writes | API-mediated and audited | Prevents unsafe direct data mutation |
| Architecture | Modular monolith + workers initially | Simpler operations while retaining scale paths |

---

## 20. Definition of done

The assignment hand-in is done when section 1.1 is true in the repo: three companies only, athlete endorsements held, claim CSV and JSON with fee left blank unless the quote states amount and currency, verified and held separated by reason, parents and subsidiaries resolved by domain, one real corrected cluster with both claims still present, coverage, depth, accuracy, and cost written down, the judge scored against the human gold file, blocked, paywalled, and empty JavaScript pages held as unreadable, and one command plus README, evaluation report, and one-page design note.

The end-to-end system is ready for production rollout when:

- Historical and incremental discovery can run independently and safely.
- Every published material claim is traceable to source evidence.
- Renewals create new terms without erasing old terms.
- Ambiguous LLM suggestions enter a human review queue.
- Human decisions are permission-controlled and fully audited.
- Brand and entity explorers support composable filtering and drill-down.
- Users can view all captured entity types and their connected deals.
- JSON exports are schema-valid, versioned, stable, and generated per brand.
- Failed jobs can be retried without duplicates or incorrect watermark advancement.
- Quality, coverage, freshness, review workload, and cost are measured.
- Acceptance tests pass for the lifecycle, conflict, review, filtering, and export scenarios above.

**Core principle:** the database is the system of record; JSON files are generated, versioned outputs; the frontend is the controlled interface for operations, review, and exploration; and the LLM produces evidence-backed suggestions that pass validation or human review before becoming trusted data.

The assignment hand-in is narrower than that product, and it comes first. Section 1.1 is the contract for the three companies, the claim file, verified versus held, identity, the correction history, the four measurements, the judge, unreadable pages, and the one-command repo. Later sections must not weaken it.
