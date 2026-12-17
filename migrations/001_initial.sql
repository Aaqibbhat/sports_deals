-- Postgres shape of the store. The running app creates the same tables
-- from sports_deals.store.metadata, on SQLite by default.
-- Apply this file when DATABASE_URL points at Postgres and you want the
-- schema in place before the process starts.

CREATE TABLE IF NOT EXISTS users (
  user_id TEXT PRIMARY KEY,
  email TEXT UNIQUE,
  name TEXT,
  role TEXT,
  password_hash TEXT
);
CREATE TABLE IF NOT EXISTS brands (
  brand_id TEXT PRIMARY KEY,
  legal_name TEXT,
  canonical_name TEXT,
  website TEXT,
  status TEXT,
  tier TEXT
);
CREATE TABLE IF NOT EXISTS entities (
  entity_id TEXT PRIMARY KEY,
  canonical_name TEXT,
  entity_type TEXT,
  sport TEXT,
  country TEXT,
  status TEXT
);
CREATE TABLE IF NOT EXISTS sources (
  source_id TEXT PRIMARY KEY,
  url TEXT,
  canonical_url TEXT,
  publisher TEXT,
  source_type TEXT,
  content_hash TEXT,
  etag TEXT,
  last_modified TEXT,
  http_status INTEGER,
  fetch_status TEXT,
  last_fetched TEXT,
  brand_legal_name TEXT,
  document_version INTEGER
);
CREATE TABLE IF NOT EXISTS deals (
  deal_id TEXT PRIMARY KEY,
  brand_id TEXT,
  brand_legal_name TEXT,
  counterparty_entity_id TEXT,
  counterparty_name TEXT,
  entity_type TEXT,
  sport TEXT,
  deal_category TEXT,
  current_status TEXT,
  verification_status TEXT
);
CREATE TABLE IF NOT EXISTS claims (
  claim_id TEXT PRIMARY KEY,
  cluster_id TEXT,
  brand TEXT,
  other_party TEXT,
  deal_type TEXT,
  start_date TEXT,
  end_date TEXT,
  fee TEXT,
  source_url TEXT,
  quoted_line TEXT,
  confidence TEXT,
  status TEXT,
  claim_action TEXT,
  resolution TEXT,
  resolution_reason TEXT,
  held_reason TEXT,
  entity_id TEXT,
  entity_type TEXT,
  sport TEXT,
  observed_at TEXT,
  extractor TEXT,
  payload_json TEXT
);
CREATE TABLE IF NOT EXISTS review_cases (
  review_id TEXT PRIMARY KEY,
  claim_id TEXT,
  deal_id TEXT,
  queue TEXT,
  status TEXT,
  priority TEXT,
  assignee TEXT,
  version INTEGER,
  reason TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS review_decisions (
  decision_id TEXT PRIMARY KEY,
  review_id TEXT,
  action TEXT,
  actor TEXT,
  reason TEXT,
  before_json TEXT,
  after_json TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS pipeline_runs (
  run_id TEXT PRIMARY KEY,
  kind TEXT,
  status TEXT,
  started_at TEXT,
  finished_at TEXT,
  stats_json TEXT
);
CREATE TABLE IF NOT EXISTS schedules (
  schedule_id TEXT PRIMARY KEY,
  name TEXT,
  cadence TEXT,
  paused INTEGER,
  next_run TEXT,
  cron TEXT,
  timezone TEXT,
  last_run TEXT,
  command TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
  audit_id TEXT PRIMARY KEY,
  actor TEXT,
  action TEXT,
  subject TEXT,
  before_json TEXT,
  after_json TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS brand_refresh_state (
  brand_id TEXT PRIMARY KEY,
  watermark TEXT,
  last_success TEXT,
  last_error TEXT
);
CREATE INDEX IF NOT EXISTS claims_brand_idx ON claims (brand);
CREATE INDEX IF NOT EXISTS claims_cluster_idx ON claims (cluster_id);
CREATE INDEX IF NOT EXISTS review_open_idx ON review_cases (status);
