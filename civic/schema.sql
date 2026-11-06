-- Civic Sentinel schema. Source evidence (records) is kept apart from derived labels (analyses) and human
-- judgements (reviews), as the PRD's data-storage principles require. Idempotent.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, enabled BOOLEAN NOT NULL DEFAULT TRUE,
  config JSONB NOT NULL DEFAULT '{}', note TEXT DEFAULT '',
  last_run TIMESTAMPTZ, last_status TEXT, last_count INT DEFAULT 0, last_error TEXT
);
CREATE TABLE IF NOT EXISTS source_runs (
  id BIGSERIAL PRIMARY KEY, source_id TEXT REFERENCES sources(id), started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at TIMESTAMPTZ, status TEXT, fetched INT DEFAULT 0, inserted INT DEFAULT 0, duplicates INT DEFAULT 0, error TEXT
);
CREATE TABLE IF NOT EXISTS records (
  id BIGSERIAL PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES sources(id),
  source_record_id TEXT NOT NULL,
  source_url TEXT,
  published_at TIMESTAMPTZ,
  ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  content_text TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  author_ref TEXT,                 -- deliberately NULL unless an approved use case requires it (data minimisation)
  lang_hint TEXT,
  synthetic BOOLEAN NOT NULL DEFAULT FALSE,
  retention_expiry TIMESTAMPTZ,
  deleted_at TIMESTAMPTZ,
  UNIQUE (source_id, source_record_id)
);
CREATE INDEX IF NOT EXISTS records_hash_idx ON records(content_hash);
CREATE INDEX IF NOT EXISTS records_published_idx ON records(published_at DESC);
CREATE INDEX IF NOT EXISTS records_text_trgm ON records USING gin (content_text gin_trgm_ops);

CREATE TABLE IF NOT EXISTS analyses (
  record_id BIGINT PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE,
  analyzed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  language TEXT, language_p REAL, script TEXT, romanized BOOLEAN,
  relevant BOOLEAN, relevance_p REAL,
  primary_category TEXT, categories JSONB NOT NULL DEFAULT '[]',   -- [{category, p}]
  intent TEXT, intent_p REAL,
  sentiment TEXT, sentiment_p REAL, sentiment_target TEXT,
  severity REAL, severity_p REAL,
  summary_en TEXT, key_phrases JSONB NOT NULL DEFAULT '[]',
  locations JSONB NOT NULL DEFAULT '[]',   -- [{mention, entity_id, name, kind, method, confidence, lat, lon}]
  location_method TEXT NOT NULL DEFAULT 'unknown',   -- explicit | inferred | metadata | unknown
  is_duplicate BOOLEAN NOT NULL DEFAULT FALSE, dedupe_cluster BIGINT,
  model_versions JSONB NOT NULL DEFAULT '{}',
  raw JSONB NOT NULL DEFAULT '{}',          -- the full decider / generator answers, for audit
  embedding vector(1024)
);
CREATE INDEX IF NOT EXISTS analyses_cat_idx ON analyses(primary_category);
CREATE INDEX IF NOT EXISTS analyses_sent_idx ON analyses(sentiment);
CREATE INDEX IF NOT EXISTS analyses_cluster_idx ON analyses(dedupe_cluster);

CREATE TABLE IF NOT EXISTS record_locations (   -- one row per (record, entity) for geo aggregation
  record_id BIGINT REFERENCES records(id) ON DELETE CASCADE, entity_id TEXT NOT NULL, method TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0, PRIMARY KEY (record_id, entity_id)
);
CREATE TABLE IF NOT EXISTS gazetteer (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, name_gu TEXT, name_hi TEXT, aliases JSONB NOT NULL DEFAULT '[]',
  kind TEXT NOT NULL, lat DOUBLE PRECISION, lon DOUBLE PRECISION, approx BOOLEAN NOT NULL DEFAULT TRUE,
  ward TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS reviews (
  id BIGSERIAL PRIMARY KEY, record_id BIGINT REFERENCES records(id) ON DELETE CASCADE, reviewer TEXT NOT NULL,
  review_status TEXT NOT NULL, changes JSONB NOT NULL DEFAULT '{}', note TEXT DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS record_review_state (   -- current effective state (originals stay in analyses)
  record_id BIGINT PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE,
  review_status TEXT NOT NULL DEFAULT 'pending', corrected JSONB NOT NULL DEFAULT '{}', updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE TABLE IF NOT EXISTS alert_rules (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, enabled BOOLEAN NOT NULL DEFAULT TRUE, params JSONB NOT NULL DEFAULT '{}',
  description TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS alerts (
  id BIGSERIAL PRIMARY KEY, kind TEXT NOT NULL, severity TEXT NOT NULL, title TEXT NOT NULL, condition TEXT NOT NULL,
  window_from TIMESTAMPTZ, window_to TIMESTAMPTZ, category TEXT, area TEXT, department TEXT,
  metrics JSONB NOT NULL DEFAULT '{}', confidence REAL, evidence_ids JSONB NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'open', notes JSONB NOT NULL DEFAULT '[]', fingerprint TEXT UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS summaries (
  id BIGSERIAL PRIMARY KEY, department TEXT NOT NULL, days INT NOT NULL, text TEXT NOT NULL,
  citations JSONB NOT NULL DEFAULT '[]', insufficient BOOLEAN NOT NULL DEFAULT FALSE, model TEXT,
  priorities JSONB NOT NULL DEFAULT '[]', generated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS summaries_dept_idx ON summaries(department, days, generated_at DESC);
CREATE TABLE IF NOT EXISTS reports (
  id BIGSERIAL PRIMARY KEY, period TEXT NOT NULL, window_from TIMESTAMPTZ, window_to TIMESTAMPTZ,
  markdown TEXT NOT NULL, data JSONB NOT NULL DEFAULT '{}', generated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS users (
  username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, role TEXT NOT NULL, department TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), disabled BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS audit_log (
  id BIGSERIAL PRIMARY KEY, ts TIMESTAMPTZ NOT NULL DEFAULT now(), actor TEXT, action TEXT NOT NULL,
  target TEXT, detail JSONB NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value JSONB NOT NULL);
CREATE TABLE IF NOT EXISTS evaluations (
  id BIGSERIAL PRIMARY KEY, generated_at TIMESTAMPTZ NOT NULL DEFAULT now(), data JSONB NOT NULL
);

CREATE TABLE IF NOT EXISTS emerging_topics (   -- PRD FR-05: emerging-issue detection (phrase bursts and novel embedding clusters)
  id BIGSERIAL PRIMARY KEY, fingerprint TEXT UNIQUE, kind TEXT NOT NULL,          -- phrase_burst | novel_cluster
  title TEXT NOT NULL, score REAL NOT NULL, n INT NOT NULL, observed INT, expected REAL,
  categories JSONB NOT NULL DEFAULT '[]', areas JSONB NOT NULL DEFAULT '[]', languages JSONB NOT NULL DEFAULT '[]',
  evidence_ids JSONB NOT NULL DEFAULT '[]', samples JSONB NOT NULL DEFAULT '[]', window_hours INT, baseline_days INT,
  first_seen TIMESTAMPTZ, status TEXT NOT NULL DEFAULT 'active', computed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS emerging_status_idx ON emerging_topics(status, score DESC);
