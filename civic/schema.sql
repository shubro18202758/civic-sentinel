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

-- ---------------------------------------------------------------------------------------------------------------------
-- Completion pass (2026-11-07). Additive and idempotent, so an existing pilot database upgrades in place on start.
-- ---------------------------------------------------------------------------------------------------------------------
ALTER TABLE records ADD COLUMN IF NOT EXISTS metadata JSONB NOT NULL DEFAULT '{}';   -- feed name, source-provided location, backfill marker
CREATE INDEX IF NOT EXISTS records_effective_ts_idx ON records ((COALESCE(published_at, ingested_at)));
CREATE INDEX IF NOT EXISTS records_source_idx ON records (source_id);
CREATE INDEX IF NOT EXISTS records_expiry_idx ON records (retention_expiry) WHERE deleted_at IS NULL;

ALTER TABLE source_runs ADD COLUMN IF NOT EXISTS detail JSONB NOT NULL DEFAULT '{}';  -- per-feed outcome of the run
CREATE INDEX IF NOT EXISTS source_runs_source_idx ON source_runs (source_id, started_at DESC);

CREATE TABLE IF NOT EXISTS source_feed_state (   -- conditional GET validators and back-off, per feed URL
  source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE, url TEXT NOT NULL, etag TEXT, last_modified TEXT,
  last_ok TIMESTAMPTZ, last_status TEXT, last_error TEXT, consecutive_failures INT NOT NULL DEFAULT 0, next_allowed_at TIMESTAMPTZ,
  PRIMARY KEY (source_id, url)
);

ALTER TABLE analyses ADD COLUMN IF NOT EXISTS issue_type TEXT;
ALTER TABLE analyses ADD COLUMN IF NOT EXISTS issue_type_p REAL;
ALTER TABLE analyses ADD COLUMN IF NOT EXISTS content_type TEXT;
ALTER TABLE analyses ADD COLUMN IF NOT EXISTS content_type_p REAL;
ALTER TABLE analyses ADD COLUMN IF NOT EXISTS sarcasm BOOLEAN;
ALTER TABLE analyses ADD COLUMN IF NOT EXISTS review_reasons JSONB NOT NULL DEFAULT '[]';
CREATE INDEX IF NOT EXISTS analyses_relevant_idx ON analyses (relevant);

CREATE TABLE IF NOT EXISTS analysis_failures (   -- a record the pipeline could not finish; counted by the reliability metric
  record_id BIGINT PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE, attempts INT NOT NULL DEFAULT 1, kind TEXT NOT NULL,  -- processing | infrastructure
  last_error TEXT, first_at TIMESTAMPTZ NOT NULL DEFAULT now(), last_at TIMESTAMPTZ NOT NULL DEFAULT now(), given_up BOOLEAN NOT NULL DEFAULT FALSE
);

ALTER TABLE record_locations ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'model';   -- model | confirmed | rejected | added
ALTER TABLE record_locations ADD COLUMN IF NOT EXISTS verified_by TEXT;
ALTER TABLE record_locations ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS record_locations_entity_idx ON record_locations (entity_id);

ALTER TABLE record_review_state ADD COLUMN IF NOT EXISTS flags JSONB NOT NULL DEFAULT '[]';   -- duplicate | misleading | low_quality

ALTER TABLE alerts ADD COLUMN IF NOT EXISTS group_key TEXT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS first_triggered_at TIMESTAMPTZ;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS last_triggered_at TIMESTAMPTZ;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS occurrences INT NOT NULL DEFAULT 1;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS flags JSONB NOT NULL DEFAULT '[]';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS data_scope TEXT NOT NULL DEFAULT 'live';
CREATE INDEX IF NOT EXISTS alerts_group_idx ON alerts (group_key, status);
CREATE INDEX IF NOT EXISTS alerts_status_idx ON alerts (status, last_triggered_at DESC);

ALTER TABLE summaries ADD COLUMN IF NOT EXISTS grounding JSONB NOT NULL DEFAULT '{}';
ALTER TABLE summaries ADD COLUMN IF NOT EXISTS evidence_hash TEXT;
ALTER TABLE summaries ADD COLUMN IF NOT EXISTS data_scope TEXT NOT NULL DEFAULT 'live';

ALTER TABLE reports ADD COLUMN IF NOT EXISTS data_scope TEXT NOT NULL DEFAULT 'live';
ALTER TABLE reports ADD COLUMN IF NOT EXISTS generated_by TEXT;

ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_logins INT NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login TIMESTAMPTZ;

ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS prev_hash TEXT;    -- tamper evidence: each entry hashes its content and its predecessor
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS entry_hash TEXT;
CREATE INDEX IF NOT EXISTS audit_ts_idx ON audit_log (ts DESC);
CREATE INDEX IF NOT EXISTS audit_action_idx ON audit_log (action);

CREATE TABLE IF NOT EXISTS gold_labels (   -- human or disclosed-AI labels used only for evaluation; never shown as model output
  record_id BIGINT NOT NULL REFERENCES records(id) ON DELETE CASCADE, set_name TEXT NOT NULL, annotator TEXT NOT NULL,
  labels JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (record_id, set_name, annotator)
);
CREATE INDEX IF NOT EXISTS gold_labels_set_idx ON gold_labels (set_name);
CREATE TABLE IF NOT EXISTS annotation_sets (
  name TEXT PRIMARY KEY, description TEXT DEFAULT '', created_by TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), params JSONB NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS annotation_tasks (
  set_name TEXT NOT NULL REFERENCES annotation_sets(name) ON DELETE CASCADE, record_id BIGINT NOT NULL REFERENCES records(id) ON DELETE CASCADE,
  position INT NOT NULL, PRIMARY KEY (set_name, record_id)
);
CREATE TABLE IF NOT EXISTS deletion_requests (   -- register of data-subject, source-terms and retention-policy deletions
  id BIGSERIAL PRIMARY KEY, kind TEXT NOT NULL, reference TEXT NOT NULL, reason TEXT DEFAULT '', requested_by TEXT, status TEXT NOT NULL DEFAULT 'completed',
  affected INT NOT NULL DEFAULT 0, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS erasure_tombstones (   -- hashes only: stops an erased item from being re-ingested without keeping any of its content
  hash TEXT PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS notifications (
  id BIGSERIAL PRIMARY KEY, alert_id BIGINT REFERENCES alerts(id) ON DELETE CASCADE, channel TEXT NOT NULL, target TEXT, status TEXT NOT NULL, error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ward_boundaries (   -- optional polygons (GeoJSON) uploaded by an administrator; PostGIS is not required
  ward_id TEXT PRIMARY KEY, name TEXT NOT NULL, geometry JSONB NOT NULL, source TEXT, loaded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE summaries ADD COLUMN IF NOT EXISTS window_from TIMESTAMPTZ;
ALTER TABLE summaries ADD COLUMN IF NOT EXISTS window_to TIMESTAMPTZ;
ALTER TABLE analyses ADD COLUMN IF NOT EXISTS dedupe_method TEXT;   -- near_identical | same_incident
ALTER TABLE emerging_topics ADD COLUMN IF NOT EXISTS data_scope TEXT NOT NULL DEFAULT 'live';
CREATE TABLE IF NOT EXISTS heartbeats (ts TIMESTAMPTZ PRIMARY KEY DEFAULT now());   -- one row every five minutes the service is up; gaps are downtime
