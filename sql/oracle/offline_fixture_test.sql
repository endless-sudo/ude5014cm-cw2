-- =============================================================================
-- UDE5014CM CW2 — Offline Fixture Test
-- Protocol v4 | Approved 2026-11-18 04:48:00 UTC | Commit 604c45a
-- Purpose: Verify all triggers and constraints fire correctly.
-- Run AFTER schema.sql.  Save stdout to outputs/oracle_fixture_evidence_604c45a.txt
-- =============================================================================
-- Expected results:
--   Block 1 — Baseline INSERT          : 1 row inserted, echoed back
--   Block 2 — DELETE trigger           : ORA-20001 raised
--   Block 3 — NULL-update trigger      : ORA-20003 raised
--   Block 4 — INSERT constraint (NEW)  : ORA-02290 raised (chk_captured_provenance)
--   Block 5 — Outcome version revert   : ORA-20004 raised
--   Block 6 — Poll immutability UPDATE : ORA-20002 raised
--   Block 7 — Poll immutability DELETE : ORA-20001 raised
--   Block 8 — saved_decisions immut.   : ORA-20005 / ORA-20006 raised
-- =============================================================================

SET SERVEROUTPUT ON SIZE UNLIMITED
SET ECHO ON
WHENEVER SQLERROR CONTINUE

-- ═══════════════════════════════════════════════════════════════════════════
-- SETUP: insert a minimal snapshot_poll row for FK references
-- ═══════════════════════════════════════════════════════════════════════════
PROMPT === SETUP: Insert reference poll row ===

INSERT INTO snapshot_polls (
  poll_type, target_date_utc, received_at_utc, url,
  http_status, payload_sha256, payload_bytes
) VALUES (
  'SNAPSHOT_POLL',
  TO_DATE('2026-11-18','YYYY-MM-DD'),
  TIMESTAMP '2026-11-18 04:48:00.000000000',
  'https://api.carbonintensity.org.uk/intensity/2026-11-18T04:00Z/fw24h',
  200,
  'abc123deadbeef00000000000000000000000000000000000000000000000001',
  512
);

VARIABLE v_poll_id NUMBER
BEGIN
  SELECT MAX(poll_id) INTO :v_poll_id FROM snapshot_polls;
  DBMS_OUTPUT.PUT_LINE('Reference poll_id = ' || :v_poll_id);
END;
/

COMMIT;

-- ═══════════════════════════════════════════════════════════════════════════
-- BLOCK 1 — Baseline INSERT of a valid CAPTURED outcome (should succeed)
-- ═══════════════════════════════════════════════════════════════════════════
PROMPT
PROMPT === BLOCK 1: Valid CAPTURED INSERT (expect SUCCESS) ===

DECLARE
  v_poll_id NUMBER;
BEGIN
  SELECT MAX(poll_id) INTO v_poll_id FROM snapshot_polls;

  INSERT INTO outcomes (
    slot_start_utc,  slot_end_utc,
    day_number,      hh_index,     partition_label,
    outcome_status,
    first_captured_actual,  first_captured_at_utc,  first_poll_id,
    forecast_intensity,     actual_intensity
  ) VALUES (
    TIMESTAMP '2026-11-18 02:00:00',
    TIMESTAMP '2026-11-18 02:30:00',
    1, 4, 'BUFFER',
    'CAPTURED',
    120.5,
    TIMESTAMP '2026-11-18 01:05:00',
    v_poll_id,
    118.0, 120.5
  );
  COMMIT;
  DBMS_OUTPUT.PUT_LINE('BLOCK 1 PASSED: Valid CAPTURED row inserted (outcome_id = latest).');
EXCEPTION
  WHEN OTHERS THEN
    DBMS_OUTPUT.PUT_LINE('BLOCK 1 FAILED — unexpected error: ' || SQLERRM);
    ROLLBACK;
END;
/

-- ═══════════════════════════════════════════════════════════════════════════
-- BLOCK 2 — DELETE trigger test (expect ORA-20001)
-- ═══════════════════════════════════════════════════════════════════════════
PROMPT
PROMPT === BLOCK 2: DELETE trigger on outcomes (expect ORA-20001) ===

DECLARE
  v_id NUMBER;
BEGIN
  SELECT MAX(outcome_id) INTO v_id FROM outcomes;
  DELETE FROM outcomes WHERE outcome_id = v_id;
  DBMS_OUTPUT.PUT_LINE('BLOCK 2 FAILED: DELETE should have been blocked!');
  ROLLBACK;
EXCEPTION
  WHEN OTHERS THEN
    IF SQLCODE = -20001 THEN
      DBMS_OUTPUT.PUT_LINE('BLOCK 2 PASSED: ORA-20001 raised correctly — ' || SQLERRM);
    ELSE
      DBMS_OUTPUT.PUT_LINE('BLOCK 2 UNEXPECTED error: ' || SQLERRM);
    END IF;
    ROLLBACK;
END;
/

-- ═══════════════════════════════════════════════════════════════════════════
-- BLOCK 3 — NULL-update trigger test (expect ORA-20003)
-- ═══════════════════════════════════════════════════════════════════════════
PROMPT
PROMPT === BLOCK 3: Null provenance UPDATE on CAPTURED row (expect ORA-20003) ===

DECLARE
  v_id NUMBER;
BEGIN
  SELECT MAX(outcome_id) INTO v_id FROM outcomes;
  -- Attempt to null first_captured_actual on a CAPTURED row
  UPDATE outcomes
     SET first_captured_actual = NULL
   WHERE outcome_id = v_id
     AND outcome_status = 'CAPTURED';
  DBMS_OUTPUT.PUT_LINE('BLOCK 3 FAILED: NULL-update should have been blocked!');
  ROLLBACK;
EXCEPTION
  WHEN OTHERS THEN
    IF SQLCODE = -20003 THEN
      DBMS_OUTPUT.PUT_LINE('BLOCK 3 PASSED: ORA-20003 raised correctly — ' || SQLERRM);
    ELSE
      DBMS_OUTPUT.PUT_LINE('BLOCK 3 UNEXPECTED error: ' || SQLERRM);
    END IF;
    ROLLBACK;
END;
/

-- ═══════════════════════════════════════════════════════════════════════════
-- BLOCK 4 — MANDATORY APPROVAL CONDITION #1
--           Negative INSERT test: CAPTURED row with NULL provenance
--           Must raise ORA-02290 (check constraint chk_captured_provenance)
-- ═══════════════════════════════════════════════════════════════════════════
PROMPT
PROMPT === BLOCK 4: INSERT CAPTURED with NULL provenance (expect ORA-02290) ===

DECLARE
  v_poll_id NUMBER;
BEGIN
  SELECT MAX(poll_id) INTO v_poll_id FROM snapshot_polls;

  -- Deliberately omit first_captured_actual, first_captured_at_utc, first_poll_id
  -- This must be REJECTED by chk_captured_provenance constraint (ORA-02290)
  INSERT INTO outcomes (
    slot_start_utc,  slot_end_utc,
    day_number,      hh_index,     partition_label,
    outcome_status,
    -- first_captured_actual intentionally NULL
    -- first_captured_at_utc intentionally NULL
    -- first_poll_id intentionally NULL (omitted)
    forecast_intensity, actual_intensity
  ) VALUES (
    TIMESTAMP '2026-11-18 01:00:00',
    TIMESTAMP '2026-11-18 01:30:00',
    1, 2, 'BUFFER',
    'CAPTURED',           -- status = CAPTURED ...
    -- ... but all three provenance fields are NULL → must FAIL
    110.0, 112.0
  );
  DBMS_OUTPUT.PUT_LINE('BLOCK 4 FAILED: INSERT should have been rejected by chk_captured_provenance!');
  ROLLBACK;
EXCEPTION
  WHEN OTHERS THEN
    -- ORA-02290: check constraint violated
    IF SQLCODE = -2290 THEN
      DBMS_OUTPUT.PUT_LINE('BLOCK 4 PASSED: ORA-02290 raised correctly (chk_captured_provenance) — ' || SQLERRM);
    ELSE
      DBMS_OUTPUT.PUT_LINE('BLOCK 4 UNEXPECTED error code ' || SQLCODE || ': ' || SQLERRM);
    END IF;
    ROLLBACK;
END;
/

-- ═══════════════════════════════════════════════════════════════════════════
-- BLOCK 5 — Status revert test: CAPTURED → PENDING (expect ORA-20004)
-- ═══════════════════════════════════════════════════════════════════════════
PROMPT
PROMPT === BLOCK 5: Revert CAPTURED→PENDING (expect ORA-20004) ===

DECLARE
  v_id NUMBER;
BEGIN
  SELECT MAX(outcome_id) INTO v_id FROM outcomes;
  UPDATE outcomes SET outcome_status = 'PENDING' WHERE outcome_id = v_id;
  DBMS_OUTPUT.PUT_LINE('BLOCK 5 FAILED: Status revert should have been blocked!');
  ROLLBACK;
EXCEPTION
  WHEN OTHERS THEN
    IF SQLCODE = -20004 THEN
      DBMS_OUTPUT.PUT_LINE('BLOCK 5 PASSED: ORA-20004 raised correctly — ' || SQLERRM);
    ELSE
      DBMS_OUTPUT.PUT_LINE('BLOCK 5 UNEXPECTED error: ' || SQLERRM);
    END IF;
    ROLLBACK;
END;
/

-- ═══════════════════════════════════════════════════════════════════════════
-- BLOCK 6 — Poll immutability UPDATE (expect ORA-20002)
-- ═══════════════════════════════════════════════════════════════════════════
PROMPT
PROMPT === BLOCK 6: UPDATE snapshot_polls (expect ORA-20002) ===

DECLARE
  v_poll_id NUMBER;
BEGIN
  SELECT MAX(poll_id) INTO v_poll_id FROM snapshot_polls;
  UPDATE snapshot_polls SET http_status = 404 WHERE poll_id = v_poll_id;
  DBMS_OUTPUT.PUT_LINE('BLOCK 6 FAILED: UPDATE should have been blocked!');
  ROLLBACK;
EXCEPTION
  WHEN OTHERS THEN
    IF SQLCODE = -20002 THEN
      DBMS_OUTPUT.PUT_LINE('BLOCK 6 PASSED: ORA-20002 raised correctly — ' || SQLERRM);
    ELSE
      DBMS_OUTPUT.PUT_LINE('BLOCK 6 UNEXPECTED error: ' || SQLERRM);
    END IF;
    ROLLBACK;
END;
/

-- ═══════════════════════════════════════════════════════════════════════════
-- BLOCK 7 — Poll immutability DELETE (expect ORA-20001)
-- ═══════════════════════════════════════════════════════════════════════════
PROMPT
PROMPT === BLOCK 7: DELETE snapshot_polls (expect ORA-20001) ===

DECLARE
  v_poll_id NUMBER;
BEGIN
  SELECT MAX(poll_id) INTO v_poll_id FROM snapshot_polls;
  DELETE FROM snapshot_polls WHERE poll_id = v_poll_id;
  DBMS_OUTPUT.PUT_LINE('BLOCK 7 FAILED: DELETE should have been blocked!');
  ROLLBACK;
EXCEPTION
  WHEN OTHERS THEN
    IF SQLCODE = -20001 THEN
      DBMS_OUTPUT.PUT_LINE('BLOCK 7 PASSED: ORA-20001 raised correctly — ' || SQLERRM);
    ELSE
      DBMS_OUTPUT.PUT_LINE('BLOCK 7 UNEXPECTED error: ' || SQLERRM);
    END IF;
    ROLLBACK;
END;
/

-- ═══════════════════════════════════════════════════════════════════════════
-- BLOCK 8 — saved_decisions immutability (UPDATE → ORA-20006, DELETE → ORA-20005)
-- ═══════════════════════════════════════════════════════════════════════════
PROMPT
PROMPT === BLOCK 8a: saved_decisions UPDATE (expect ORA-20006) ===

DECLARE
  v_poll_id NUMBER;
  v_outcome_id NUMBER;
BEGIN
  SELECT MAX(poll_id)    INTO v_poll_id    FROM snapshot_polls;
  SELECT MAX(outcome_id) INTO v_outcome_id FROM outcomes;

  -- Insert a valid test decision
  INSERT INTO saved_decisions (
    slot_start_utc, outcome_id, model_id,
    predicted_intensity, window_start_hh, window_end_hh,
    max_feature_src_utc, saved_at_utc, decision_sha256
  ) VALUES (
    TIMESTAMP '2026-12-05 09:00:00',
    v_outcome_id,
    'M0', 115.0, 18, 23,
    TIMESTAMP '2026-12-04 16:00:00',
    TIMESTAMP '2026-12-04 16:30:00',
    'aaaa0000111122223333444455556666777788889999aaaabbbbccccddddeee0'
  );
  COMMIT;
  DBMS_OUTPUT.PUT_LINE('Decision row inserted for immutability test.');
EXCEPTION
  WHEN OTHERS THEN
    DBMS_OUTPUT.PUT_LINE('Decision insert error: ' || SQLERRM);
    ROLLBACK;
END;
/

DECLARE
  v_id NUMBER;
BEGIN
  SELECT MAX(decision_id) INTO v_id FROM saved_decisions;
  UPDATE saved_decisions SET predicted_intensity = 999 WHERE decision_id = v_id;
  DBMS_OUTPUT.PUT_LINE('BLOCK 8a FAILED: UPDATE should have been blocked!');
  ROLLBACK;
EXCEPTION
  WHEN OTHERS THEN
    IF SQLCODE = -20006 THEN
      DBMS_OUTPUT.PUT_LINE('BLOCK 8a PASSED: ORA-20006 raised correctly — ' || SQLERRM);
    ELSE
      DBMS_OUTPUT.PUT_LINE('BLOCK 8a UNEXPECTED error: ' || SQLERRM);
    END IF;
    ROLLBACK;
END;
/

PROMPT
PROMPT === BLOCK 8b: saved_decisions DELETE (expect ORA-20005) ===

DECLARE
  v_id NUMBER;
BEGIN
  SELECT MAX(decision_id) INTO v_id FROM saved_decisions;
  DELETE FROM saved_decisions WHERE decision_id = v_id;
  DBMS_OUTPUT.PUT_LINE('BLOCK 8b FAILED: DELETE should have been blocked!');
  ROLLBACK;
EXCEPTION
  WHEN OTHERS THEN
    IF SQLCODE = -20005 THEN
      DBMS_OUTPUT.PUT_LINE('BLOCK 8b PASSED: ORA-20005 raised correctly — ' || SQLERRM);
    ELSE
      DBMS_OUTPUT.PUT_LINE('BLOCK 8b UNEXPECTED error: ' || SQLERRM);
    END IF;
    ROLLBACK;
END;
/

-- ═══════════════════════════════════════════════════════════════════════════
-- SUMMARY
-- ═══════════════════════════════════════════════════════════════════════════
PROMPT
PROMPT ================================================================
PROMPT FIXTURE TEST COMPLETE — Protocol v4 | Commit 604c45a
PROMPT Expected: BLOCK 1 SUCCESS + BLOCKs 2-8 raise specific ORA codes
PROMPT Contains National Grid ESO Carbon Intensity data (CC BY 4.0)
PROMPT ================================================================

SELECT
  'outcomes'       AS tbl_name,
  COUNT(*)         AS row_count
FROM outcomes
UNION ALL
SELECT 'snapshot_polls', COUNT(*) FROM snapshot_polls
UNION ALL
SELECT 'saved_decisions', COUNT(*) FROM saved_decisions
UNION ALL
SELECT 'model_fit_manifest', COUNT(*) FROM model_fit_manifest;

EXIT;
