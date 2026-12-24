-- SURE credit health engine - Postgres schema
-- Applied by scripts/init_db.py (creates and seeds in one step).
-- Safe to re-run: it drops and recreates the demo schema.

DROP TABLE IF EXISTS audit_log, plan_step, plan, factor_result, score_snapshot,
                     fix, repayment_event, loan, card, customer, model_config CASCADE;

-- The scoring model's parameters, versioned so a snapshot can be explained later.
CREATE TABLE model_config (
    version        text PRIMARY KEY,
    weights        jsonb NOT NULL,
    benchmarks     jsonb NOT NULL,
    price_knots    jsonb NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE customer (
    id                  text PRIMARY KEY,
    name                text NOT NULL,
    city                text,
    segment             text,
    rm                  text,
    since               text,
    product             text,
    income              numeric(14,2) NOT NULL,
    surplus             numeric(14,2) NOT NULL DEFAULT 0,
    enquiries_6m        integer NOT NULL DEFAULT 0,
    oldest_account_months integer NOT NULL DEFAULT 0,
    new_accounts_12m    integer NOT NULL DEFAULT 0,
    has_reporting_error boolean NOT NULL DEFAULT false,
    last_contact_days   integer NOT NULL DEFAULT 0,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE card (
    id           text PRIMARY KEY,
    customer_id  text NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    issuer       text,
    limit_amount numeric(14,2) NOT NULL,
    outstanding  numeric(14,2) NOT NULL,
    apr          numeric(6,3) NOT NULL DEFAULT 42.0,
    as_of        date NOT NULL DEFAULT current_date
);

CREATE TABLE loan (
    id             text PRIMARY KEY,
    customer_id    text NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    kind           text NOT NULL,
    outstanding    numeric(14,2) NOT NULL,
    rate           numeric(6,3) NOT NULL,
    months         integer NOT NULL,
    benchmark_rate numeric(6,3) NOT NULL DEFAULT 0,
    emi            numeric(14,2) NOT NULL,
    opened_at      date
);

-- Reported repayment history. Rows are kept when a late mark is disputed:
-- status moves to 'disputed_removed' and the profile stops counting it.
CREATE TABLE repayment_event (
    id          bigserial PRIMARY KEY,
    customer_id text NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    loan_id     text REFERENCES loan(id) ON DELETE SET NULL,
    months_ago  integer NOT NULL,
    dpd_bucket  text NOT NULL,
    reported_on date,
    status      text NOT NULL DEFAULT 'reported',
    note        text,
    CONSTRAINT repayment_event_status_chk CHECK (status IN ('reported','disputed_removed'))
);

-- Append only. Triggers below reject UPDATE and DELETE.
CREATE TABLE score_snapshot (
    id                bigserial PRIMARY KEY,
    customer_id       text NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    model_version     text NOT NULL REFERENCES model_config(version),
    score             integer NOT NULL,
    band_label        text NOT NULL,
    band_low          integer NOT NULL,
    band_high         integer NOT NULL,
    utilisation_pct   numeric(6,1) NOT NULL,
    foir_pct          numeric(6,1) NOT NULL,
    total_outstanding numeric(16,2) NOT NULL,
    drag_total        integer NOT NULL,
    reason            text NOT NULL DEFAULT 'seed',
    computed_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE factor_result (
    id          bigserial PRIMARY KEY,
    snapshot_id bigint NOT NULL REFERENCES score_snapshot(id) ON DELETE CASCADE,
    factor      text NOT NULL,
    label       text NOT NULL,
    points_lost integer NOT NULL,
    max_points  integer NOT NULL,
    state_note  text NOT NULL,
    plain       text NOT NULL,
    rank        integer NOT NULL
);

CREATE TABLE plan (
    id              bigserial PRIMARY KEY,
    customer_id     text NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    snapshot_id     bigint NOT NULL REFERENCES score_snapshot(id),
    horizon_days    integer NOT NULL DEFAULT 90,
    today_score     integer NOT NULL,
    in90_score      integer NOT NULL,
    next_loan_size  numeric(16,2) NOT NULL,
    next_loan_gain  numeric(16,2) NOT NULL,
    premium_bps     integer NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- One row per fix on a file. The id is stable across re-plans so the
-- customer's progress survives a re-score.
CREATE TABLE plan_step (
    id               text PRIMARY KEY,
    plan_id          bigint NOT NULL REFERENCES plan(id) ON DELETE CASCADE,
    customer_id      text NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    seq              integer NOT NULL,
    fix_code         text NOT NULL,
    title            text NOT NULL,
    from_score       integer NOT NULL,
    to_score         integer NOT NULL,
    gain             integer NOT NULL,
    lands_from_days  integer NOT NULL,
    lands_to_days    integer NOT NULL,
    state            text NOT NULL DEFAULT 'open',
    completed_at     timestamptz,
    CONSTRAINT plan_step_state_chk CHECK (state IN ('open','done'))
);

CREATE TABLE fix (
    id              text PRIMARY KEY,
    customer_id     text NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    fix_code        text NOT NULL,
    lane            text NOT NULL,
    title           text NOT NULL,
    detail          text NOT NULL,
    points          integer NOT NULL,
    points_low      integer NOT NULL,
    points_high     integer NOT NULL,
    cash_needed     numeric(14,2) NOT NULL DEFAULT 0,
    effort          integer NOT NULL,
    effort_label    text NOT NULL,
    annual_rupees   numeric(14,2) NOT NULL DEFAULT 0,
    next_loan_rupees numeric(14,2) NOT NULL DEFAULT 0,
    lands_from_days integer NOT NULL,
    lands_to_days   integer NOT NULL,
    why             text NOT NULL,
    state           text NOT NULL DEFAULT 'queued',
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fix_state_chk CHECK (state IN ('queued','in_progress','landed','stalled')),
    UNIQUE (customer_id, fix_code)
);

CREATE TABLE audit_log (
    id         bigserial PRIMARY KEY,
    actor_role text NOT NULL,
    actor_id   text NOT NULL,
    action     text NOT NULL,
    entity     text NOT NULL,
    entity_id  text NOT NULL,
    payload    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX customer_rm_idx ON customer(rm);
CREATE INDEX snapshot_customer_idx ON score_snapshot(customer_id, computed_at DESC);
CREATE INDEX factor_snapshot_idx ON factor_result(snapshot_id);
CREATE INDEX plan_customer_idx ON plan(customer_id, created_at DESC);
CREATE INDEX plan_step_customer_idx ON plan_step(customer_id, seq);
CREATE INDEX fix_customer_idx ON fix(customer_id);
CREATE INDEX repayment_customer_idx ON repayment_event(customer_id, months_ago);
CREATE INDEX audit_created_idx ON audit_log(created_at DESC);

-- Snapshots and the audit trail are append only, enforced in the database.
CREATE OR REPLACE FUNCTION reject_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append only', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER score_snapshot_append_only BEFORE UPDATE OR DELETE ON score_snapshot
    FOR EACH ROW EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER factor_result_append_only BEFORE UPDATE OR DELETE ON factor_result
    FOR EACH ROW EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION reject_mutation();
