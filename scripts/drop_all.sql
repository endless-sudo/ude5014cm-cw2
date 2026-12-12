-- Drop all objects if they exist (idempotent reset)
-- Run as carbon_user in FREEPDB1 before schema.sql

BEGIN
  FOR t IN (SELECT table_name FROM user_tables ORDER BY
    CASE table_name
      WHEN 'MODEL_FIT_MANIFEST' THEN 1
      WHEN 'SAVED_DECISIONS'    THEN 2
      WHEN 'OUTCOMES'           THEN 3
      WHEN 'QUARANTINE_PAYLOADS'THEN 4
      WHEN 'SNAPSHOT_POLLS'     THEN 5
      WHEN 'COLLECTION_LOG'     THEN 6
      WHEN 'FROZEN_MODEL_CONFIG'THEN 7
      ELSE 99 END)
  LOOP
    EXECUTE IMMEDIATE 'DROP TABLE ' || t.table_name || ' CASCADE CONSTRAINTS';
  END LOOP;
END;
/

BEGIN
  FOR s IN (SELECT sequence_name FROM user_sequences)
  LOOP
    EXECUTE IMMEDIATE 'DROP SEQUENCE ' || s.sequence_name;
  END LOOP;
END;
/

EXIT;
