-- TurbineIQ twin store. Runs once, when the database volume is first created.
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Asset registry: one row per physical (or simulated) machine.
CREATE TABLE IF NOT EXISTS asset (
    asset_id      TEXT PRIMARY KEY,
    model         TEXT NOT NULL,
    description   TEXT,
    is_simulated  BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Raw sensor telemetry in long format: one row per tag per sample.
CREATE TABLE IF NOT EXISTS telemetry (
    time      TIMESTAMPTZ NOT NULL,
    asset_id  TEXT NOT NULL REFERENCES asset(asset_id),
    tag       TEXT NOT NULL,
    value     DOUBLE PRECISION,
    quality   SMALLINT NOT NULL DEFAULT 192  -- OPC-style "good"
);
SELECT create_hypertable('telemetry', 'time', if_not_exists => TRUE);
CREATE INDEX IF NOT EXISTS telemetry_asset_tag_time ON telemetry (asset_id, tag, time DESC);

-- Twin output: estimated (never measured) health parameters with uncertainty.
CREATE TABLE IF NOT EXISTS health_estimate (
    time       TIMESTAMPTZ NOT NULL,
    asset_id   TEXT NOT NULL REFERENCES asset(asset_id),
    parameter  TEXT NOT NULL,
    value      DOUBLE PRECISION NOT NULL,
    std_dev    DOUBLE PRECISION,
    model_rev  TEXT NOT NULL
);
SELECT create_hypertable('health_estimate', 'time', if_not_exists => TRUE);

-- Recommendations the twin raises, and what a person decided.
CREATE TABLE IF NOT EXISTS recommendation (
    id            BIGSERIAL PRIMARY KEY,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    asset_id      TEXT NOT NULL REFERENCES asset(asset_id),
    kind          TEXT NOT NULL,          -- e.g. offline_wash, filter_change, load_setpoint
    payload       JSONB NOT NULL,
    justification TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open'
                  CHECK (status IN ('open', 'approved', 'rejected', 'expired')),
    decided_by    TEXT,
    decided_at    TIMESTAMPTZ
);

-- Audit log of commands sent to the plant SIMULATOR only. There is no path to a
-- real control system.
CREATE TABLE IF NOT EXISTS command_log (
    id                BIGSERIAL PRIMARY KEY,
    sent_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    asset_id          TEXT NOT NULL REFERENCES asset(asset_id),
    recommendation_id BIGINT REFERENCES recommendation(id),
    command           JSONB NOT NULL,
    target            TEXT NOT NULL DEFAULT 'simulator' CHECK (target = 'simulator')
);

INSERT INTO asset (asset_id, model, description, is_simulated)
VALUES ('TIQ-SIM-6B03-001', 'GE 6B.03-class (public-data calibration)',
        'Simulated single-shaft unit used as the physical stand-in', TRUE)
ON CONFLICT (asset_id) DO NOTHING;
