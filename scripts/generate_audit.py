import sys
import os
from datetime import datetime, timezone

sys.path.insert(0, '.')
from app.db import run_query

print("=" * 80)
print("EXTREMETEST / DEEP METRICS AUDIT REPORT")
print(f"Timestamp: {datetime.now(timezone.utc).isoformat()} UTC")
print("=" * 80)

# 1. Total outcomes breakdown
print("\n[1] OUTCOMES BY PARTITION & STATUS:")
rows = run_query("""
    SELECT partition_label, outcome_status, count(*) as count,
           MIN(slot_start_utc) as earliest_slot,
           MAX(slot_start_utc) as latest_slot
    FROM outcomes
    GROUP BY partition_label, outcome_status
    ORDER BY partition_label, outcome_status
""")
for r in rows:
    print(f"  {r['partition_label']:<8} | {r['outcome_status']:<15} | Count: {r['count']:<5} | Range: {r['earliest_slot']} -> {r['latest_slot']}")

# 2. Captured intensity metrics
print("\n[2] CAPTURED INTENSITY SUMMARY (Query 6 on TRAIN):")
metrics = run_query("""
    SELECT count(*) as n_captured,
           ROUND(AVG(forecast_intensity), 2) as mean_forecast,
           ROUND(AVG(actual_intensity), 2) as mean_actual,
           ROUND(AVG(actual_intensity - forecast_intensity), 2) as mean_bias,
           ROUND(AVG(ABS(actual_intensity - forecast_intensity)), 2) as mae,
           ROUND(SQRT(AVG(POWER(actual_intensity - forecast_intensity, 2))), 2) as rmse,
           MIN(actual_intensity) as min_actual,
           MAX(actual_intensity) as max_actual
    FROM outcomes
    WHERE outcome_status = 'CAPTURED'
""")
for m in metrics:
    print(f"  Captured slots : {m['n_captured']}")
    print(f"  Mean Forecast  : {m['mean_forecast']} gCO2/kWh")
    print(f"  Mean Actual    : {m['mean_actual']} gCO2/kWh")
    print(f"  Mean Bias      : {m['mean_bias']} gCO2/kWh")
    print(f"  MAE            : {m['mae']} gCO2/kWh")
    print(f"  RMSE           : {m['rmse']} gCO2/kWh")
    print(f"  Actual Range   : [{m['min_actual']} - {m['max_actual']}] gCO2/kWh")

# 3. Snapshot Polls breakdown
print("\n[3] SNAPSHOT POLLS BREAKDOWN:")
polls_summary = run_query("""
    SELECT poll_type, count(*) as count,
           MIN(received_at_utc) as first_poll,
           MAX(received_at_utc) as last_poll,
           SUM(CASE WHEN valid_flag = 1 THEN 1 ELSE 0 END) as valid_count,
           SUM(CASE WHEN valid_flag = 0 THEN 1 ELSE 0 END) as invalid_count
    FROM snapshot_polls
    GROUP BY poll_type
    ORDER BY poll_type
""")
for ps in polls_summary:
    print(f"  {ps['poll_type']:<15} | Total: {ps['count']:<4} | Valid: {ps['valid_count']} | Invalid: {ps['invalid_count']} | Last: {ps['last_poll']}")

# 4. Quarantine payloads check
print("\n[4] QUARANTINE PAYLOADS AUDIT:")
quarantine_cnt = run_query("SELECT count(*) as cnt FROM quarantine_payloads")[0]['cnt']
print(f"  Quarantined payloads count: {quarantine_cnt} (Target: 0)")

# 5. Leakage audit (Query 5)
print("\n[5] LEAKAGE AUDIT (Query 5):")
leak_cnt = run_query("""
    SELECT count(*) as cnt FROM model_fit_manifest mfm
    JOIN outcomes o ON o.outcome_id = mfm.outcome_id
    WHERE (mfm.run_label = 'VAL_D1' AND o.first_captured_at_utc > TIMESTAMP '2026-11-30 16:00:00')
       OR (mfm.run_label = 'VAL_D2' AND o.first_captured_at_utc > TIMESTAMP '2026-12-01 16:00:00')
       OR (mfm.run_label = 'VAL_D3' AND o.first_captured_at_utc > TIMESTAMP '2026-12-02 16:00:00')
       OR (mfm.run_label = 'FINAL_FREEZE' AND o.first_captured_at_utc > TIMESTAMP '2026-12-04 12:00:00')
""")[0]['cnt']
print(f"  Leakage rows count: {leak_cnt} (Target: 0) -> {'PASS (CLEAN)' if leak_cnt == 0 else 'FAIL (BREACH)'}")

# 6. Collection log events
print("\n[6] RECENT COLLECTION LOG ENTRIES:")
logs = run_query("""
    SELECT * FROM (
        SELECT log_id, event_type, event_utc, details
        FROM collection_log
        ORDER BY log_id DESC
    )
    WHERE ROWNUM <= 5
""")
for l in logs:
    print(f"  Log #{l['log_id']:<4} [{l['event_utc']}] {l['event_type']}: {l['details']}")

print("\n" + "=" * 80)
print("Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0.")
print("=" * 80)
