-- =============================================================================
-- UDE5014CM CW2 — All 14 Approved Queries
-- Protocol v4 | Approved 2026-11-18 04:48:00 UTC | Commit 604c45a
-- Data: National Grid ESO Carbon Intensity API (CC BY 4.0)
-- =============================================================================

-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 1 — Signed Diurnal Contrast Δ(d)
-- Primary Statistical Investigation (Q1)
-- For each calendar day d (up to N≤23 days), compute the mean carbon intensity
-- for 09:00–11:30 (5 half-hour slots, need ≥5 CAPTURED) minus 00:00–05:30
-- (12 slots, need ≥10 CAPTURED). Coverage filter enforced per protocol.
-- ─────────────────────────────────────────────────────────────────────────────
-- Query 1: Daily diurnal contrast series (fed into Python for bootstrap + HAC)
SELECT
  day_number,
  TRUNC(slot_start_utc, 'DD')                       AS calendar_date,
  -- Morning window: 09:00–11:30 = hh_index 18,20,22,24... wait, 09:00=18, 09:30=19, 10:00=20, 10:30=21, 11:00=22, 11:30=23 → 6 slots
  COUNT(CASE WHEN hh_index BETWEEN 18 AND 23
             AND actual_intensity IS NOT NULL
             AND outcome_status = 'CAPTURED' THEN 1 END)  AS morning_n,
  AVG(CASE  WHEN hh_index BETWEEN 18 AND 23
             AND outcome_status = 'CAPTURED' THEN actual_intensity END)   AS morning_mean,
  -- Overnight window: 00:00–05:30 = hh_index 0–11 → 12 slots
  COUNT(CASE WHEN hh_index BETWEEN 0  AND 11
             AND actual_intensity IS NOT NULL
             AND outcome_status = 'CAPTURED' THEN 1 END)  AS overnight_n,
  AVG(CASE  WHEN hh_index BETWEEN 0  AND 11
             AND outcome_status = 'CAPTURED' THEN actual_intensity END)   AS overnight_mean,
  -- Signed contrast: Δ(d) = morning_mean − overnight_mean (if coverage met)
  CASE
    WHEN COUNT(CASE WHEN hh_index BETWEEN 18 AND 23
                    AND outcome_status = 'CAPTURED' THEN 1 END) >= 5
     AND COUNT(CASE WHEN hh_index BETWEEN 0  AND 11
                    AND outcome_status = 'CAPTURED' THEN 1 END) >= 10
    THEN AVG(CASE WHEN hh_index BETWEEN 18 AND 23
                   AND outcome_status = 'CAPTURED' THEN actual_intensity END)
       - AVG(CASE WHEN hh_index BETWEEN 0  AND 11
                   AND outcome_status = 'CAPTURED' THEN actual_intensity END)
    ELSE NULL
  END                                                     AS delta_d,
  -- Coverage met flag
  CASE
    WHEN COUNT(CASE WHEN hh_index BETWEEN 18 AND 23
                    AND outcome_status = 'CAPTURED' THEN 1 END) >= 5
     AND COUNT(CASE WHEN hh_index BETWEEN 0  AND 11
                    AND outcome_status = 'CAPTURED' THEN 1 END) >= 10
    THEN 1 ELSE 0
  END                                                     AS coverage_met
FROM outcomes
WHERE partition_label IN ('TRAIN','VAL','TEST')
GROUP BY day_number, TRUNC(slot_start_utc, 'DD')
ORDER BY day_number;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 2 — OUTCOME_SWEEP MERGE
-- Used by collector.py every poll cycle to update PENDING slots whose
-- slot_end_utc has passed. Matches by slot_start_utc.
-- :poll_id, :received_at, :actual_intensity, :actual_index,
-- :slot_start, :slot_end are bound variables.
-- ─────────────────────────────────────────────────────────────────────────────
-- Query 2: Outcome sweep MERGE (parameterised; called from Python)
MERGE INTO outcomes tgt
USING (
  SELECT
    :slot_start_utc        AS slot_start_utc,
    :actual_intensity      AS actual_intensity,
    :actual_index          AS actual_index,
    :received_at_utc       AS received_at_utc,
    :poll_id               AS poll_id
  FROM DUAL
) src
ON (tgt.slot_start_utc = src.slot_start_utc)
WHEN MATCHED THEN
  UPDATE SET
    tgt.actual_intensity       = CASE WHEN tgt.outcome_status = 'PENDING' THEN src.actual_intensity    ELSE tgt.actual_intensity    END,
    tgt.actual_index           = CASE WHEN tgt.outcome_status = 'PENDING' THEN src.actual_index        ELSE tgt.actual_index        END,
    tgt.first_captured_actual  = CASE WHEN tgt.outcome_status = 'PENDING' THEN src.actual_intensity    ELSE tgt.first_captured_actual END,
    tgt.first_captured_at_utc  = CASE WHEN tgt.outcome_status = 'PENDING' THEN src.received_at_utc    ELSE tgt.first_captured_at_utc END,
    tgt.first_poll_id          = CASE WHEN tgt.outcome_status = 'PENDING' THEN src.poll_id             ELSE tgt.first_poll_id         END,
    tgt.outcome_status         = CASE WHEN tgt.outcome_status = 'PENDING' THEN 'CAPTURED'              ELSE tgt.outcome_status        END;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 3 — Admin Cutoff Classification
-- At 2026-12-11 18:00 UTC: classify remaining PENDING rows.
--   • slot_end_utc <= 2026-12-04 18:00 → OUTCOME_UNAVAILABLE
--   • slot_end_utc >  2026-12-04 18:00 → PENDING_AT_ADMIN_CUTOFF
-- ─────────────────────────────────────────────────────────────────────────────
-- Query 3a: Classify OUTCOME_UNAVAILABLE
UPDATE outcomes
   SET outcome_status = 'OUTCOME_UNAVAILABLE'
 WHERE outcome_status = 'PENDING'
   AND slot_end_utc  <= TIMESTAMP '2026-12-04 18:00:00';

-- Query 3b: Classify PENDING_AT_ADMIN_CUTOFF
UPDATE outcomes
   SET outcome_status = 'PENDING_AT_ADMIN_CUTOFF'
 WHERE outcome_status = 'PENDING'
   AND slot_end_utc  >  TIMESTAMP '2026-12-04 18:00:00';

-- Query 3 Summary (reporting):
SELECT
  outcome_status,
  COUNT(*)        AS slot_count,
  MIN(slot_start_utc) AS earliest_slot,
  MAX(slot_start_utc) AS latest_slot
FROM outcomes
WHERE outcome_status IN ('PENDING_AT_ADMIN_CUTOFF','OUTCOME_UNAVAILABLE')
GROUP BY outcome_status;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 4 — Startup Loss Accounting
-- Lists every slot flagged as startup loss with its cause.
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  outcome_id,
  slot_start_utc,
  slot_end_utc,
  partition_label,
  outcome_status,
  is_startup_loss,
  loss_cause,
  day_number,
  hh_index
FROM outcomes
WHERE is_startup_loss = 1
ORDER BY slot_start_utc;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 5 — Leakage Audit (must return 0 rows)
-- Checks model_fit_manifest for any outcome whose first_captured_at_utc
-- is AFTER the run_label's permitted cutoff (leakage breach).
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  mfm.manifest_id,
  mfm.run_label,
  mfm.model_id,
  mfm.outcome_id,
  mfm.fitted_at_utc,
  mfm.max_feature_src_utc,
  o.first_captured_at_utc,
  o.slot_start_utc,
  CASE mfm.run_label
    WHEN 'VAL_D1'       THEN TIMESTAMP '2026-11-30 16:00:00'
    WHEN 'VAL_D2'       THEN TIMESTAMP '2026-12-01 16:00:00'
    WHEN 'VAL_D3'       THEN TIMESTAMP '2026-12-02 16:00:00'
    WHEN 'FINAL_FREEZE' THEN TIMESTAMP '2026-12-04 12:00:00'
  END                                       AS permitted_cutoff,
  o.first_captured_at_utc                   AS actual_capture_time
FROM model_fit_manifest mfm
JOIN outcomes o ON o.outcome_id = mfm.outcome_id
WHERE
  (mfm.run_label = 'VAL_D1'       AND o.first_captured_at_utc > TIMESTAMP '2026-11-30 16:00:00')
  OR (mfm.run_label = 'VAL_D2'    AND o.first_captured_at_utc > TIMESTAMP '2026-12-01 16:00:00')
  OR (mfm.run_label = 'VAL_D3'    AND o.first_captured_at_utc > TIMESTAMP '2026-12-02 16:00:00')
  OR (mfm.run_label = 'FINAL_FREEZE' AND o.first_captured_at_utc > TIMESTAMP '2026-12-04 12:00:00')
ORDER BY mfm.run_label, mfm.outcome_id;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 6 — Forecast vs Actual Summary (all CAPTURED slots)
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  partition_label,
  COUNT(*)                                            AS n_slots,
  ROUND(AVG(forecast_intensity),2)                   AS mean_forecast,
  ROUND(AVG(actual_intensity),2)                     AS mean_actual,
  ROUND(AVG(actual_intensity - forecast_intensity),4) AS mean_bias,
  ROUND(SQRT(AVG(POWER(actual_intensity - forecast_intensity,2))),4) AS rmse,
  ROUND(AVG(ABS(actual_intensity - forecast_intensity)),4)           AS mae
FROM outcomes
WHERE outcome_status = 'CAPTURED'
  AND forecast_intensity IS NOT NULL
  AND actual_intensity   IS NOT NULL
GROUP BY partition_label
ORDER BY partition_label;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 7 — Coverage & Loss Accounting by TRAIN/VAL/TEST partition
-- Reports each assessed partition, captured, startup-loss, and breakdown by cause.
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  partition_label,
  COUNT(*)                                            AS total_slots,
  SUM(CASE WHEN outcome_status = 'CAPTURED'       THEN 1 ELSE 0 END) AS captured,
  SUM(CASE WHEN is_startup_loss = 1               THEN 1 ELSE 0 END) AS startup_losses,
  SUM(CASE WHEN outcome_status = 'OUTCOME_UNAVAILABLE' THEN 1 ELSE 0 END) AS unavailable,
  SUM(CASE WHEN outcome_status = 'PENDING_AT_ADMIN_CUTOFF' THEN 1 ELSE 0 END) AS pending_at_cutoff,
  SUM(CASE WHEN outcome_status = 'QUARANTINED'    THEN 1 ELSE 0 END) AS quarantined,
  SUM(CASE WHEN outcome_status = 'API_ERROR'      THEN 1 ELSE 0 END) AS api_errors,
  SUM(CASE WHEN outcome_status = 'PENDING'        THEN 1 ELSE 0 END) AS still_pending,
  ROUND(100 * SUM(CASE WHEN outcome_status = 'CAPTURED' THEN 1 ELSE 0 END)
        / NULLIF(COUNT(*),0), 2)                     AS capture_pct
FROM outcomes
WHERE partition_label IN ('TRAIN','VAL','TEST')
GROUP BY partition_label
ORDER BY partition_label;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 8 — Forecast Snapshot Provenance (most recent per slot)
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  o.outcome_id,
  o.slot_start_utc,
  o.partition_label,
  o.forecast_intensity,
  o.forecast_captured_utc,
  sp.received_at_utc       AS poll_received_at,
  sp.url                   AS source_url,
  sp.payload_sha256
FROM outcomes o
JOIN snapshot_polls sp ON sp.poll_id = o.first_poll_id
WHERE o.forecast_intensity IS NOT NULL
ORDER BY o.slot_start_utc;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 9 — Saved Decisions Summary (Test phase, 5–10 Dec)
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  sd.decision_id,
  sd.slot_start_utc,
  sd.model_id,
  sd.predicted_intensity,
  sd.window_start_hh,
  sd.window_end_hh,
  sd.saved_at_utc,
  sd.max_feature_src_utc,
  sd.fallback_reason,
  o.actual_intensity,
  o.outcome_status,
  ROUND(ABS(sd.predicted_intensity - o.actual_intensity), 2) AS abs_error
FROM saved_decisions sd
LEFT JOIN outcomes o ON o.outcome_id = sd.outcome_id
ORDER BY sd.slot_start_utc;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 10 — Q2 Exploratory: Model MAE/RMSE vs M0 on common-support Test slots
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  sd.model_id,
  COUNT(*)                                             AS n_decisions,
  ROUND(AVG(ABS(sd.predicted_intensity - o.actual_intensity)),4)         AS mae,
  ROUND(SQRT(AVG(POWER(sd.predicted_intensity - o.actual_intensity,2))),4) AS rmse,
  -- vs M0 (official forecast) on same slots
  ROUND(AVG(ABS(o.forecast_intensity - o.actual_intensity)),4)            AS m0_mae_same_slots,
  ROUND(SQRT(AVG(POWER(o.forecast_intensity - o.actual_intensity,2))),4)  AS m0_rmse_same_slots
FROM saved_decisions sd
JOIN outcomes o ON o.outcome_id = sd.outcome_id
WHERE o.outcome_status = 'CAPTURED'
  AND o.actual_intensity IS NOT NULL
  AND o.partition_label = 'TEST'
GROUP BY sd.model_id
ORDER BY mae;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 11 — Validation Day Performance by Model
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  mfm.run_label,
  mfm.model_id,
  COUNT(DISTINCT mfm.outcome_id)                      AS train_rows_used,
  MAX(mfm.max_feature_src_utc)                        AS max_feature_src_utc,
  MAX(mfm.fitted_at_utc)                              AS fitted_at_utc
FROM model_fit_manifest mfm
GROUP BY mfm.run_label, mfm.model_id
ORDER BY mfm.run_label, mfm.model_id;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 12 — Frozen Model Config (must have exactly 1 is_active=1 row post-freeze)
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  config_id,
  model_id,
  frozen_at_utc,
  val_mae,
  val_rmse,
  is_active,
  SUBSTR(model_params, 1, 200) AS model_params_preview
FROM frozen_model_config
ORDER BY config_id;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 13 — Q3 Exploratory: Daily Emissions Saving S(d)
-- For a constant 1 kW device running 3 hours = 3.0 kWh:
--   S(d) = (CI_overnight_mean − CI_morning_mean) × 3.0 / 1000  [kg CO2]
-- Strictly exploratory; no superiority claims.
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  o.day_number,
  TRUNC(o.slot_start_utc,'DD')                       AS calendar_date,
  -- Overnight window mean (00:00–05:30 = hh_index 0–11)
  ROUND(AVG(CASE WHEN o.hh_index BETWEEN 0 AND 11 AND o.outcome_status = 'CAPTURED'
                 THEN o.actual_intensity END), 2)    AS ci_overnight_mean,
  -- Morning window mean (09:00–11:30 = hh_index 18–23)
  ROUND(AVG(CASE WHEN o.hh_index BETWEEN 18 AND 23 AND o.outcome_status = 'CAPTURED'
                 THEN o.actual_intensity END), 2)    AS ci_morning_mean,
  -- Emissions saving (gCO2/kWh × kWh / 1000 = kgCO2)
  ROUND((
    AVG(CASE WHEN o.hh_index BETWEEN 0 AND 11 AND o.outcome_status = 'CAPTURED'
             THEN o.actual_intensity END)
    -
    AVG(CASE WHEN o.hh_index BETWEEN 18 AND 23 AND o.outcome_status = 'CAPTURED'
             THEN o.actual_intensity END)
  ) * 3.0 / 1000, 6)                                AS saving_kg_co2,
  -- Coverage counts
  COUNT(CASE WHEN o.hh_index BETWEEN 0  AND 11 AND o.outcome_status = 'CAPTURED' THEN 1 END) AS overnight_n,
  COUNT(CASE WHEN o.hh_index BETWEEN 18 AND 23 AND o.outcome_status = 'CAPTURED' THEN 1 END) AS morning_n
FROM outcomes o
WHERE o.partition_label = 'TEST'
GROUP BY o.day_number, TRUNC(o.slot_start_utc,'DD')
ORDER BY o.day_number;


-- ─────────────────────────────────────────────────────────────────────────────
-- QUERY 14 — Day-7 Check Coverage Report
-- Reports slots in pre-cutoff cohort (18 Nov – 4 Dec 18:00) where
-- actual_day7 was NOT captured within the allowed window.
-- ─────────────────────────────────────────────────────────────────────────────
SELECT
  outcome_id,
  slot_start_utc,
  slot_end_utc,
  partition_label,
  outcome_status,
  cutoff_7d_utc,
  actual_day7,
  day7_captured_at_utc,
  CASE
    WHEN actual_day7 IS NOT NULL THEN 'CAPTURED_OK'
    WHEN cutoff_7d_utc > TIMESTAMP '2026-12-11 18:00:00' THEN 'BEYOND_ADMIN_CUTOFF'
    WHEN cutoff_7d_utc IS NULL   THEN 'CUTOFF_NOT_SET'
    ELSE 'MISSED'
  END AS day7_status
FROM outcomes
WHERE slot_start_utc < TIMESTAMP '2026-12-04 18:00:00'  -- pre-cutoff cohort (up to 804 slots)
  AND partition_label IN ('TRAIN','VAL','TEST')
ORDER BY slot_start_utc;

-- ═══════════════════════════════════════════════════════════════════════════
-- END OF QUERIES
-- Attribution: Contains National Grid ESO Carbon Intensity data,
-- licensed under CC BY 4.0.  https://carbonintensity.org.uk/
-- ═══════════════════════════════════════════════════════════════════════════
