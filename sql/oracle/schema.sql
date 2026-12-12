-- =============================================================================
-- UDE5014CM CW2 — Oracle 23ai Free Schema
-- Protocol v4 | Approved 2026-11-18 04:48:00 UTC | Commit 604c45a
-- Module Leader: Sanjar Bekov | Student: Firdavsbek
-- Data source: National Grid ESO Carbon Intensity API (CC BY 4.0)
-- =============================================================================
-- EXECUTION ORDER: Run as DBA first to create user, then connect as carbon_user
-- =============================================================================

-- ── 0. Create application schema user (run as DBA / SYSDBA) ─────────────────
-- Uncomment and run as SYSDBA before connecting as carbon_user:
/*
CREATE USER carbon_user IDENTIFIED BY "CHANGE_ME"
  DEFAULT TABLESPACE USERS TEMPORARY TABLESPACE TEMP
  QUOTA UNLIMITED ON USERS;
GRANT CREATE SESSION, CREATE TABLE, CREATE SEQUENCE, CREATE TRIGGER,
      CREATE VIEW, CREATE PROCEDURE TO carbon_user;
*/

-- =============================================================================
-- 1. SEQUENCE: poll_seq  (surrogate PK for snapshot_polls)
-- =============================================================================
CREATE SEQUENCE poll_seq
  START WITH 1 INCREMENT BY 1 NOCACHE NOCYCLE;

-- =============================================================================
-- 2. SEQUENCE: qp_seq  (surrogate PK for quarantine_payloads)
-- =============================================================================
CREATE SEQUENCE qp_seq
  START WITH 1 INCREMENT BY 1 NOCACHE NOCYCLE;

-- =============================================================================
-- 3. SEQUENCE: log_seq  (surrogate PK for collection_log)
-- =============================================================================
CREATE SEQUENCE log_seq
  START WITH 1 INCREMENT BY 1 NOCACHE NOCYCLE;

-- =============================================================================
-- 4. TABLE: snapshot_polls
-- Records every HTTP call made to the Carbon Intensity API.
-- Immutable after insert (trigger trg_polls_immutable enforces this).
-- =============================================================================
CREATE TABLE snapshot_polls (
  poll_id           NUMBER        DEFAULT poll_seq.NEXTVAL PRIMARY KEY,
  poll_type         VARCHAR2(20)  NOT NULL,         -- SNAPSHOT_POLL | OUTCOME_SWEEP | DAY7_CHECK | DECISION_JOB
  target_date_utc   DATE          NOT NULL,         -- UTC date this poll targeted
  received_at_utc   TIMESTAMP     NOT NULL,         -- wall-clock time response arrived
  url               VARCHAR2(500) NOT NULL,
  http_status       NUMBER(3)     NOT NULL,
  payload_sha256    VARCHAR2(64)  NOT NULL,         -- hex SHA-256 of raw response body
  payload_bytes     NUMBER        NOT NULL,
  valid_flag        NUMBER(1)     DEFAULT 1 NOT NULL,
  quarantine_reason VARCHAR2(200),
  CONSTRAINT chk_poll_type CHECK (poll_type IN (
    'SNAPSHOT_POLL','OUTCOME_SWEEP','DAY7_CHECK','DECISION_JOB')),
  CONSTRAINT chk_valid_flag CHECK (valid_flag IN (0,1))
);

-- =============================================================================
-- 5. TABLE: quarantine_payloads
-- Failed schema-validation API responses stored for audit.
-- =============================================================================
CREATE TABLE quarantine_payloads (
  qp_id             NUMBER        DEFAULT qp_seq.NEXTVAL PRIMARY KEY,
  poll_id           NUMBER        REFERENCES snapshot_polls(poll_id),
  quarantined_at    TIMESTAMP     DEFAULT SYSTIMESTAMP NOT NULL,
  failure_reason    VARCHAR2(500) NOT NULL,
  raw_body          CLOB
);

-- =============================================================================
-- 6. TABLE: outcomes
-- One row per 30-minute half-hour slot in the assessed calendar.
-- Calendar spine: 2026-11-18 00:00 UTC → 2026-12-10 23:30 UTC (1,104 slots).
-- Current spine: TRAIN 624 (48 startup losses), VAL 144, BUFFER 48, TEST 288.
-- TRAIN/VAL/TEST contain 1,056 slots, of which 1,008 are non-startup; BUFFER is excluded from model evaluation.
-- IMMUTABILITY enforced by trigger trg_outcomes_immutable.
-- =============================================================================
CREATE TABLE outcomes (
  outcome_id              NUMBER        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  -- Calendar positioning
  slot_start_utc          TIMESTAMP     NOT NULL,          -- e.g. 2026-11-18 00:00:00
  slot_end_utc            TIMESTAMP     NOT NULL,          -- slot_start + 30 min
  day_number              NUMBER(3)     NOT NULL,          -- 1=18 Nov … 23=10 Dec
  hh_index                NUMBER(3)     NOT NULL,          -- 0–47 within day (0=00:00)
  partition_label         VARCHAR2(10)  NOT NULL,          -- TRAIN | VAL | TEST | BUFFER
  -- Outcome status lifecycle
  outcome_status          VARCHAR2(25)  DEFAULT 'PENDING' NOT NULL,
  -- Forecast (from SNAPSHOT_POLL; captured before slot)
  forecast_intensity      NUMBER(6,1),
  forecast_index          VARCHAR2(15),
  forecast_captured_utc   TIMESTAMP,
  first_poll_id           NUMBER        REFERENCES snapshot_polls(poll_id),
  -- Actual (from OUTCOME_SWEEP; captured after slot)
  actual_intensity        NUMBER(6,1),
  actual_index            VARCHAR2(15),
  first_captured_actual   NUMBER(6,1),
  first_captured_at_utc   TIMESTAMP,
  -- Day-7 check (actual_day7 from [cutoff_7d, cutoff_7d+30min])
  cutoff_7d_utc           TIMESTAMP,
  actual_day7             NUMBER(6,1),
  day7_captured_at_utc    TIMESTAMP,
  day7_poll_id            NUMBER        REFERENCES snapshot_polls(poll_id),
  -- Startup / loss accounting
  is_startup_loss         NUMBER(1)     DEFAULT 0 NOT NULL,
  loss_cause              VARCHAR2(50),                    -- STARTUP | MISSED_API | QUARANTINED | …
  -- Audit
  created_at_utc          TIMESTAMP     DEFAULT SYSTIMESTAMP NOT NULL,
  last_updated_utc        TIMESTAMP     DEFAULT SYSTIMESTAMP NOT NULL,
  -- ── CONSTRAINTS ──────────────────────────────────────────────────────────
  CONSTRAINT chk_slot_order
    CHECK (slot_end_utc = slot_start_utc + INTERVAL '30' MINUTE),
  CONSTRAINT chk_hh_index
    CHECK (hh_index BETWEEN 0 AND 47),
  CONSTRAINT chk_partition
    CHECK (partition_label IN ('TRAIN','VAL','TEST','BUFFER')),
  CONSTRAINT chk_status
    CHECK (outcome_status IN (
      'PENDING','CAPTURED','STARTUP_LOSS','OUTCOME_UNAVAILABLE',
      'PENDING_AT_ADMIN_CUTOFF','API_ERROR','QUARANTINED')),
  -- MANDATORY APPROVAL CONDITION #1:
  -- Reject INSERT/UPDATE where status=CAPTURED but provenance fields are NULL
  CONSTRAINT chk_captured_provenance
    CHECK (outcome_status <> 'CAPTURED' OR (
      first_captured_actual  IS NOT NULL AND
      first_captured_at_utc  IS NOT NULL AND
      first_poll_id          IS NOT NULL
    )),
  CONSTRAINT chk_startup_loss_flag
    CHECK (is_startup_loss IN (0,1)),
  CONSTRAINT uq_slot_start UNIQUE (slot_start_utc)
);

-- =============================================================================
-- 7. TABLE: saved_decisions
-- One row per Test slot (288 slots, 5–10 Dec), persisted ≤ D 17:00 GMT.
-- Immutable after insert (trigger enforces no updates/deletes).
-- =============================================================================
CREATE TABLE saved_decisions (
  decision_id         NUMBER        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  slot_start_utc      TIMESTAMP     NOT NULL,
  outcome_id          NUMBER        REFERENCES outcomes(outcome_id),
  model_id            VARCHAR2(10)  NOT NULL,         -- M0 | M1 | M2 | M3 | M4
  predicted_intensity NUMBER(6,1)   NOT NULL,
  window_start_hh     NUMBER(2)     NOT NULL,         -- 0–47 start of 6-slot window
  window_end_hh       NUMBER(2)     NOT NULL,
  max_feature_src_utc TIMESTAMP     NOT NULL,         -- latest feature timestamp used
  saved_at_utc        TIMESTAMP     DEFAULT SYSTIMESTAMP NOT NULL,
  decision_sha256     VARCHAR2(64)  NOT NULL,         -- SHA-256(slot+model+prediction)
  fallback_reason     VARCHAR2(200),                  -- set if M0 fallback used
  CONSTRAINT chk_model_id CHECK (model_id IN ('M0','M1','M2','M3','M4')),
  CONSTRAINT uq_decision_slot UNIQUE (slot_start_utc)
);

-- =============================================================================
-- 8. TABLE: model_fit_manifest
-- Logs every outcome_id used in each model fitting run (leakage audit trail).
-- Query 5 must return 0 rows against this table.
-- =============================================================================
CREATE TABLE model_fit_manifest (
  manifest_id     NUMBER        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_label       VARCHAR2(20)  NOT NULL,     -- VAL_D1|VAL_D2|VAL_D3|FINAL_FREEZE
  outcome_id      NUMBER        NOT NULL REFERENCES outcomes(outcome_id),
  model_id        VARCHAR2(10)  NOT NULL,
  fitted_at_utc   TIMESTAMP     DEFAULT SYSTIMESTAMP NOT NULL,
  max_feature_src_utc TIMESTAMP NOT NULL,
  CONSTRAINT chk_run_label CHECK (run_label IN (
    'VAL_D1','VAL_D2','VAL_D3','FINAL_FREEZE')),
  CONSTRAINT chk_mfm_model CHECK (model_id IN ('M0','M1','M2','M3','M4'))
);

-- =============================================================================
-- 9. TABLE: frozen_model_config
-- Exactly one active row (is_active=1) persisted at FINAL_FREEZE.
-- =============================================================================
CREATE TABLE frozen_model_config (
  config_id       NUMBER        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  model_id        VARCHAR2(10)  NOT NULL,
  frozen_at_utc   TIMESTAMP     NOT NULL,
  val_mae         NUMBER(8,4),
  val_rmse        NUMBER(8,4),
  model_params    CLOB,          -- JSON-serialised hyperparameters
  is_active       NUMBER(1)     DEFAULT 0 NOT NULL,
  CONSTRAINT chk_fmc_model CHECK (model_id IN ('M0','M1','M2','M3','M4')),
  CONSTRAINT chk_is_active CHECK (is_active IN (0,1))
);

-- =============================================================================
-- 10. TABLE: collection_log
-- Operational log: every scheduler run, error, and manual event.
-- =============================================================================
CREATE TABLE collection_log (
  log_id          NUMBER        DEFAULT log_seq.NEXTVAL PRIMARY KEY,
  event_type      VARCHAR2(50)  NOT NULL,
  event_utc       TIMESTAMP     DEFAULT SYSTIMESTAMP NOT NULL,
  details         VARCHAR2(4000),
  poll_id         NUMBER        REFERENCES snapshot_polls(poll_id)
);

-- =============================================================================
-- 11. TRIGGER: trg_polls_immutable
-- Prevents UPDATE or DELETE on snapshot_polls after insert.
-- =============================================================================
CREATE OR REPLACE TRIGGER trg_polls_immutable
  BEFORE UPDATE OR DELETE ON snapshot_polls
  FOR EACH ROW
BEGIN
  IF DELETING THEN
    RAISE_APPLICATION_ERROR(-20001,
      'ORA-20001: snapshot_polls rows are immutable — DELETE prohibited.');
  END IF;
  IF UPDATING THEN
    RAISE_APPLICATION_ERROR(-20002,
      'ORA-20002: snapshot_polls rows are immutable — UPDATE prohibited.');
  END IF;
END;
/

-- =============================================================================
-- 12. TRIGGER: trg_outcomes_immutable
-- Enforces immutability rules on outcomes table:
--   • BEFORE DELETE  → always raise ORA-20001
--   • BEFORE UPDATE  → allow only permitted column transitions; raise ORA-20003
--                      if any CAPTURED provenance field (first_captured_actual,
--                      first_captured_at_utc, first_poll_id) is set to NULL
--   • BEFORE INSERT  → enforced by chk_captured_provenance constraint
--                      (ORA-02290 fires before this trigger body executes)
-- =============================================================================
CREATE OR REPLACE TRIGGER trg_outcomes_immutable
  BEFORE INSERT OR UPDATE OR DELETE ON outcomes
  FOR EACH ROW
BEGIN
  -- ── DELETE: always prohibited ─────────────────────────────────────────────
  IF DELETING THEN
    RAISE_APPLICATION_ERROR(-20001,
      'ORA-20001: outcomes rows are immutable — DELETE prohibited.');
  END IF;

  -- ── UPDATE: check provenance fields not nulled on CAPTURED rows ───────────
  IF UPDATING THEN
    -- Prevent nulling provenance on CAPTURED rows
    IF :NEW.outcome_status = 'CAPTURED' THEN
      IF :NEW.first_captured_actual IS NULL OR
         :NEW.first_captured_at_utc IS NULL OR
         :NEW.first_poll_id         IS NULL THEN
        RAISE_APPLICATION_ERROR(-20003,
          'ORA-20003: Cannot NULL first_captured_actual/at_utc/first_poll_id on CAPTURED outcome.');
      END IF;
    END IF;
    -- Prevent reverting CAPTURED to PENDING
    IF :OLD.outcome_status = 'CAPTURED' AND :NEW.outcome_status = 'PENDING' THEN
      RAISE_APPLICATION_ERROR(-20004,
        'ORA-20004: Cannot revert CAPTURED outcome back to PENDING.');
    END IF;
    -- Update last_updated_utc automatically
    :NEW.last_updated_utc := SYSTIMESTAMP;
  END IF;
END;
/

-- =============================================================================
-- 13. TRIGGER: trg_decisions_immutable
-- Prevents UPDATE or DELETE on saved_decisions.
-- =============================================================================
CREATE OR REPLACE TRIGGER trg_decisions_immutable
  BEFORE UPDATE OR DELETE ON saved_decisions
  FOR EACH ROW
BEGIN
  IF DELETING THEN
    RAISE_APPLICATION_ERROR(-20005,
      'ORA-20005: saved_decisions rows are immutable — DELETE prohibited.');
  END IF;
  IF UPDATING THEN
    RAISE_APPLICATION_ERROR(-20006,
      'ORA-20006: saved_decisions rows are immutable — UPDATE prohibited.');
  END IF;
END;
/

-- =============================================================================
-- 14. INDEXES (for query performance on join/filter columns)
-- =============================================================================
CREATE INDEX idx_outcomes_slot       ON outcomes (slot_start_utc);
CREATE INDEX idx_outcomes_partition  ON outcomes (partition_label);
CREATE INDEX idx_outcomes_status     ON outcomes (outcome_status);
CREATE INDEX idx_outcomes_day        ON outcomes (day_number);
CREATE INDEX idx_outcomes_hh         ON outcomes (hh_index);
CREATE INDEX idx_mfm_run             ON model_fit_manifest (run_label, model_id);
CREATE INDEX idx_mfm_outcome         ON model_fit_manifest (outcome_id);
CREATE INDEX idx_decisions_slot      ON saved_decisions (slot_start_utc);
CREATE INDEX idx_polls_type_date     ON snapshot_polls (poll_type, target_date_utc);
CREATE INDEX idx_clog_event          ON collection_log (event_type, event_utc);

-- =============================================================================
-- END OF SCHEMA
-- Attribution: Contains National Grid ESO Carbon Intensity data, licensed
-- under CC BY 4.0.  https://carbonintensity.org.uk/
-- =============================================================================

