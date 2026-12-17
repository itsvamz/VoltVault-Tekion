-- Tekion Battery Network (docs/finals/BATTERY_NETWORK.md). Adds tables only; changes none.
-- Never run by the app on PostgreSQL. Apply by hand, after both owners agree:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -1 -f apps/api/migrations/004_battery_network.sql
-- Needs roles voltvault_dealer (made by the app at start-up). Safe to run twice.
CREATE TABLE IF NOT EXISTS ingest_run (run_id VARCHAR(64) PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL, file_sha256 VARCHAR(64), object_key VARCHAR(300) NOT NULL, filename VARCHAR(200), synthetic INTEGER NOT NULL DEFAULT 0, rows_in INTEGER NOT NULL DEFAULT 0, rows_clean INTEGER NOT NULL DEFAULT 0, duplicates INTEGER NOT NULL DEFAULT 0, unit_fixes INTEGER NOT NULL DEFAULT 0, quarantined TEXT NOT NULL DEFAULT '{}', cars_scored INTEGER NOT NULL DEFAULT 0, report TEXT NOT NULL DEFAULT '{}', stage VARCHAR(40) NOT NULL DEFAULT 'queued', started_at VARCHAR(40) NOT NULL, finished_at VARCHAR(40), status VARCHAR(20) NOT NULL);
CREATE INDEX IF NOT EXISTS ingest_run_dealer ON ingest_run (dealer_id, started_at);
CREATE UNIQUE INDEX IF NOT EXISTS ingest_run_once ON ingest_run (dealer_id, file_sha256) WHERE status = 'done';
CREATE TABLE IF NOT EXISTS quarantine_row (run_id VARCHAR(64) NOT NULL, dealer_id VARCHAR(40) NOT NULL, row_number INTEGER NOT NULL, reason VARCHAR(40) NOT NULL, detail VARCHAR(300), payload TEXT NOT NULL, PRIMARY KEY (run_id, row_number));
CREATE TABLE IF NOT EXISTS car_score (dealer_id VARCHAR(40) NOT NULL, vin VARCHAR(17) NOT NULL, health REAL, low REAL, high REAL, method VARCHAR(40) NOT NULL, readings INTEGER NOT NULL, as_of VARCHAR(10) NOT NULL, run_id VARCHAR(64) NOT NULL, PRIMARY KEY (dealer_id, vin));
CREATE TABLE IF NOT EXISTS ledger_consent (dealer_id VARCHAR(40) PRIMARY KEY, consent_version VARCHAR(40) NOT NULL, granted_at VARCHAR(40) NOT NULL, granted_by VARCHAR(40) NOT NULL, revoked_at VARCHAR(40));
CREATE TABLE IF NOT EXISTS ledger_entry (entry_id VARCHAR(64) PRIMARY KEY, vin_hash VARCHAR(64) NOT NULL, measured_at VARCHAR(20) NOT NULL, health_pct REAL NOT NULL, source VARCHAR(20) NOT NULL, evidence_grade VARCHAR(2) NOT NULL, contributing_dealer_hash VARCHAR(64) NOT NULL, consent_version VARCHAR(40) NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ledger_entry_vin ON ledger_entry (vin_hash);
CREATE INDEX IF NOT EXISTS ledger_entry_dealer ON ledger_entry (contributing_dealer_hash);
CREATE TABLE IF NOT EXISTS cohort_model_version (version VARCHAR(60) PRIMARY KEY, trained_at VARCHAR(40) NOT NULL, synthetic INTEGER NOT NULL, cars INTEGER NOT NULL, readings INTEGER NOT NULL, cohorts INTEGER NOT NULL, sha256 VARCHAR(64) NOT NULL, report TEXT NOT NULL);
-- postgresql only
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'voltvault_ingest') THEN CREATE ROLE voltvault_ingest NOLOGIN; END IF; END $$;
GRANT voltvault_ingest TO CURRENT_USER;
DO $$ BEGIN EXECUTE format('GRANT USAGE ON SCHEMA %I TO voltvault_ingest, voltvault_dealer', current_schema()); END $$;
GRANT SELECT, INSERT, UPDATE, DELETE ON ingest_run, quarantine_row, car_score, ledger_consent, vehicles, battery_readings TO voltvault_ingest;
GRANT SELECT, INSERT, DELETE ON ledger_entry TO voltvault_ingest;
GRANT SELECT ON ingest_run, quarantine_row, car_score, ledger_consent, ledger_entry, cohort_model_version TO voltvault_dealer;
GRANT SELECT, INSERT, UPDATE ON cohort_model_version TO voltvault_ingest;
REVOKE ALL ON ledger_entry FROM PUBLIC;
ALTER TABLE ingest_run ENABLE ROW LEVEL SECURITY;
ALTER TABLE quarantine_row ENABLE ROW LEVEL SECURITY;
ALTER TABLE car_score ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger_consent ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger_entry ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS dealer_isolation ON ingest_run;
CREATE POLICY dealer_isolation ON ingest_run USING (dealer_id = current_setting('app.dealer', true)) WITH CHECK (dealer_id = current_setting('app.dealer', true));
DROP POLICY IF EXISTS dealer_isolation ON quarantine_row;
CREATE POLICY dealer_isolation ON quarantine_row USING (dealer_id = current_setting('app.dealer', true)) WITH CHECK (dealer_id = current_setting('app.dealer', true));
DROP POLICY IF EXISTS dealer_isolation ON car_score;
CREATE POLICY dealer_isolation ON car_score USING (dealer_id = current_setting('app.dealer', true)) WITH CHECK (dealer_id = current_setting('app.dealer', true));
DROP POLICY IF EXISTS dealer_isolation ON ledger_consent;
CREATE POLICY dealer_isolation ON ledger_consent USING (dealer_id = current_setting('app.dealer', true)) WITH CHECK (dealer_id = current_setting('app.dealer', true));
-- The ledger: a dealer reads it only while its own consent is active, and never writes it.
DROP POLICY IF EXISTS ledger_read ON ledger_entry;
CREATE POLICY ledger_read ON ledger_entry FOR SELECT TO voltvault_dealer USING (EXISTS (SELECT 1 FROM ledger_consent c WHERE c.dealer_id = current_setting('app.dealer', true) AND c.revoked_at IS NULL));
DROP POLICY IF EXISTS ledger_ingest ON ledger_entry;
CREATE POLICY ledger_ingest ON ledger_entry TO voltvault_ingest USING (true) WITH CHECK (true);
