-- Drop user-created sequences (excluding system-generated ones)
BEGIN
  FOR s IN (SELECT sequence_name FROM user_sequences
            WHERE sequence_name IN ('POLL_SEQ','QP_SEQ','LOG_SEQ'))
  LOOP
    EXECUTE IMMEDIATE 'DROP SEQUENCE ' || s.sequence_name;
  END LOOP;
END;
/
EXIT;
