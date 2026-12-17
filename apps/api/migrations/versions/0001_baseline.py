"""The schema as it was before Alembic: the app store and the Tekion data platform.

Every statement is "create if missing", so running it on a database the app already set up
changes nothing and only records the version. LangGraph's checkpoint tables are not here: its
own library creates them.
"""

from alembic import op
from sqlalchemy import text

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None

# Dealer tables come first; they carry row-level security on PostgreSQL.
DEALER_TABLES = {
    "raw_events": "id VARCHAR(64) PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL, source VARCHAR(40) NOT NULL, event_id VARCHAR(200) NOT NULL, type VARCHAR(60) NOT NULL, occurred_at VARCHAR(40), received_at VARCHAR(40) NOT NULL, payload TEXT NOT NULL, status VARCHAR(20) NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, claimed_by VARCHAR(64), claimed_at VARCHAR(40), processed_at VARCHAR(40), outcome TEXT, UNIQUE (dealer_id, source, event_id)",
    "vehicles": "vin VARCHAR(17) NOT NULL, year INTEGER, make VARCHAR(60), model VARCHAR(80), trim VARCHAR(80), pack_kwh REAL, chemistry VARCHAR(40), in_service VARCHAR(10), odometer_km REAL, acv REAL, stock VARCHAR(40), fuel_type VARCHAR(30), status VARCHAR(30), dealer_id VARCHAR(40) NOT NULL, source VARCHAR(40) NOT NULL, received_at VARCHAR(40) NOT NULL, raw_event_id VARCHAR(64), modified_at VARCHAR(40), synthetic INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (dealer_id, vin)",
    "odometer_events": "id VARCHAR(120) NOT NULL, vin VARCHAR(17) NOT NULL, date VARCHAR(10) NOT NULL, km REAL NOT NULL, dealer_id VARCHAR(40) NOT NULL, source VARCHAR(40) NOT NULL, received_at VARCHAR(40) NOT NULL, raw_event_id VARCHAR(64), modified_at VARCHAR(40), synthetic INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (dealer_id, id)",
    "battery_readings": "id VARCHAR(160) NOT NULL, vin VARCHAR(17) NOT NULL, date VARCHAR(10), value REAL, unit VARCHAR(10), kind VARCHAR(30) NOT NULL, measurement VARCHAR(30), tool VARCHAR(80), confirmed_by VARCHAR(60), repair_order_id VARCHAR(60), state VARCHAR(30) NOT NULL, extractor VARCHAR(80), dealer_id VARCHAR(40) NOT NULL, source VARCHAR(40) NOT NULL, received_at VARCHAR(40) NOT NULL, raw_event_id VARCHAR(64), modified_at VARCHAR(40), synthetic INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (dealer_id, id)",
    "service_visits": "ro_id VARCHAR(60) NOT NULL, vin VARCHAR(17) NOT NULL, date VARCHAR(10), op_codes TEXT, battery_result REAL, odometer_km REAL, dealer_id VARCHAR(40) NOT NULL, source VARCHAR(40) NOT NULL, received_at VARCHAR(40) NOT NULL, raw_event_id VARCHAR(64), modified_at VARCHAR(40), synthetic INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (dealer_id, ro_id)",
    "deals": "deal_id VARCHAR(80) NOT NULL, vin VARCHAR(17), date VARCHAR(10), deal_type VARCHAR(20), trade_vin VARCHAR(17), trade_acv REAL, trade_allowance REAL, recon_cost REAL, disposal_price REAL, sale_price REAL, year INTEGER, make VARCHAR(60), model VARCHAR(80), odometer_km REAL, battery_health REAL, trade_odometer_km REAL, trade_year INTEGER, trade_make VARCHAR(60), trade_model VARCHAR(80), dealer_id VARCHAR(40) NOT NULL, source VARCHAR(40) NOT NULL, received_at VARCHAR(40) NOT NULL, raw_event_id VARCHAR(64), modified_at VARCHAR(40), synthetic INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (dealer_id, deal_id)",
    "appraisals": "appraisal_id VARCHAR(100) NOT NULL, vin VARCHAR(17) NOT NULL, model_versions TEXT, inputs TEXT, offer_low REAL, offer_high REAL, accepted REAL, approver VARCHAR(40), outcome TEXT, dealer_id VARCHAR(40) NOT NULL, source VARCHAR(40) NOT NULL, received_at VARCHAR(40) NOT NULL, raw_event_id VARCHAR(64), modified_at VARCHAR(40), synthetic INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (dealer_id, appraisal_id)",
    "data_consent": "scope VARCHAR(30) NOT NULL, signed_date VARCHAR(10) NOT NULL, revoked_at VARCHAR(40), dealer_id VARCHAR(40) NOT NULL, source VARCHAR(40) NOT NULL, received_at VARCHAR(40) NOT NULL, raw_event_id VARCHAR(64), modified_at VARCHAR(40), synthetic INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (dealer_id, scope)",
    "platform_errors": "id VARCHAR(64) PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL, raw_event_id VARCHAR(64), event_type VARCHAR(60), record_ref VARCHAR(200), reason TEXT NOT NULL, created_at VARCHAR(40) NOT NULL, resolved_at VARCHAR(40)",
    "platform_alerts": "id VARCHAR(64) PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL, kind VARCHAR(40) NOT NULL, message TEXT NOT NULL, created_at VARCHAR(40) NOT NULL, cleared_at VARCHAR(40), emailed INTEGER NOT NULL DEFAULT 0",
    "shadow_comparisons": "dealer_id VARCHAR(40) NOT NULL, vin VARCHAR(17) NOT NULL, computed_at VARCHAR(40) NOT NULL, payload TEXT NOT NULL, PRIMARY KEY (dealer_id, vin)",
}
SHARED_TABLES = {
    "platform_dealers": "dealer_id VARCHAR(40) PRIMARY KEY, name VARCHAR(120), mode VARCHAR(20) NOT NULL, enabled INTEGER NOT NULL, timezone VARCHAR(60) NOT NULL, cursors TEXT NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL, disabled_at VARCHAR(40), last_event_at VARCHAR(40), last_processed_at VARCHAR(40), last_reconcile_at VARCHAR(40), last_delivery_at VARCHAR(40), last_archived_day VARCHAR(10), rejected_signatures INTEGER NOT NULL DEFAULT 0",
    "platform_deletions": "id VARCHAR(64) PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL, requested_by VARCHAR(40) NOT NULL, at VARCHAR(40) NOT NULL, counts TEXT NOT NULL",
    "retrain_marks": "id VARCHAR(64) PRIMARY KEY, model VARCHAR(20) NOT NULL, reason TEXT NOT NULL, dealer_id VARCHAR(40) NOT NULL, marked_at VARCHAR(40) NOT NULL, done_at VARCHAR(40)",
}
STORE_TABLES = {
    "records": "kind VARCHAR(40) NOT NULL, id VARCHAR(100) NOT NULL, dealer VARCHAR(40) NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(kind,id,dealer)",
    "schema_migrations": "version INTEGER PRIMARY KEY",
    "public_tokens": "token VARCHAR(100) PRIMARY KEY, dealer VARCHAR(40) NOT NULL, report_id VARCHAR(100) NOT NULL",
    "rate_limits": '''client VARCHAR(100) NOT NULL, "window" BIGINT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(client,"window")''',
    "agent_runs": "id VARCHAR(100) PRIMARY KEY, dealer VARCHAR(40) NOT NULL, vehicle VARCHAR(100) NOT NULL, status VARCHAR(40) NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL, payload TEXT NOT NULL",
    "agent_steps": "id VARCHAR(140) PRIMARY KEY, run_id VARCHAR(100) NOT NULL, dealer VARCHAR(40) NOT NULL, seq INTEGER NOT NULL, node VARCHAR(40) NOT NULL, status VARCHAR(40) NOT NULL, started_at VARCHAR(40) NOT NULL, finished_at VARCHAR(40), payload TEXT NOT NULL",
}
INDEXES = [
    "CREATE INDEX IF NOT EXISTS raw_events_queue ON raw_events (dealer_id, status, received_at)",
    "CREATE INDEX IF NOT EXISTS platform_errors_dealer ON platform_errors (dealer_id, resolved_at)",
    "CREATE INDEX IF NOT EXISTS battery_readings_vin ON battery_readings (dealer_id, vin)",
    "CREATE INDEX IF NOT EXISTS deals_vin ON deals (dealer_id, vin)",
    "CREATE INDEX IF NOT EXISTS agent_steps_run ON agent_steps (run_id, seq)",
    "CREATE INDEX IF NOT EXISTS agent_runs_dealer ON agent_runs (dealer, status)",
]


def upgrade():
    for name, columns in {**DEALER_TABLES, **SHARED_TABLES, **STORE_TABLES}.items():
        op.execute(text(f"CREATE TABLE IF NOT EXISTS {name} ({columns})"))
    for version in (1, 2, 3):  # the app's own older version list: these are done
        op.execute(text(f"INSERT INTO schema_migrations (version) SELECT {version} WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version={version})"))
    for ddl in INDEXES:
        op.execute(text(ddl))
    if op.get_bind().dialect.name != "postgresql":
        return
    for name in DEALER_TABLES:
        op.execute(text(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY"))
        op.execute(text(f"DROP POLICY IF EXISTS dealer_isolation ON {name}"))
        op.execute(
            text(
                f"CREATE POLICY dealer_isolation ON {name} "
                "USING (dealer_id = current_setting('app.dealer', true)) "
                "WITH CHECK (dealer_id = current_setting('app.dealer', true))"
            )
        )


def downgrade():
    """Only an empty database can go back past the baseline: it would delete everything."""
    c = op.get_bind()
    for name in {**DEALER_TABLES, **SHARED_TABLES, **STORE_TABLES}:
        if name != "schema_migrations" and c.execute(text(f"SELECT 1 FROM {name} LIMIT 1")).first():
            raise RuntimeError(f"{name} holds data; the baseline is not removed from a database in use")
    for name in {**DEALER_TABLES, **SHARED_TABLES, **STORE_TABLES}:
        op.execute(text(f"DROP TABLE {name}"))
