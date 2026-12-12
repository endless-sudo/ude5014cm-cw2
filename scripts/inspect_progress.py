import sys
from datetime import datetime, timezone

sys.path.insert(0, ".")
from app.db import run_query
from app.analysis import compute_delta_series, q1_inference, coverage_summary

print("=== FORECAST & CAPTURE TIMESTAMPS BY DAY ===")
rows = run_query("""
    SELECT TRUNC(slot_start_utc, 'DD') AS d,
           partition_label,
           SUM(CASE WHEN forecast_intensity IS NOT NULL THEN 1 ELSE 0 END) AS n_fc,
           MIN(forecast_captured_utc) AS min_fc_utc,
           MAX(forecast_captured_utc) AS max_fc_utc,
           SUM(CASE WHEN outcome_status='CAPTURED' THEN 1 ELSE 0 END) AS n_cap,
           MIN(first_captured_at_utc) AS min_act_utc,
           MAX(first_captured_at_utc) AS max_act_utc,
           SUM(CASE WHEN actual_day7 IS NOT NULL THEN 1 ELSE 0 END) AS n_d7
    FROM outcomes
    GROUP BY TRUNC(slot_start_utc, 'DD'), partition_label
    ORDER BY d
""")
for r in rows:
    if r["n_fc"] or r["n_cap"] or r["n_d7"]:
        print(f"{r['d'].strftime('%Y-%m-%d')} ({r['partition_label']:<6}): fc={r['n_fc']:>2} [{r['min_fc_utc']} .. {r['max_fc_utc']}] | cap={r['n_cap']:>2} [{r['min_act_utc']} .. {r['max_act_utc']}] | d7={r['n_d7']:>2}")

print("\n=== Q1 PRELIMINARY DIURNAL CONTRAST ===")
df_delta = compute_delta_series()
eligible = df_delta[df_delta["coverage_met"] & df_delta["delta_d"].notna()]
print(f"Eligible days: {len(eligible)}")
for _, row in eligible.iterrows():
    print(f"  Day {int(row['day_number']):>2} ({str(row['calendar_date'])[:10]}): morning={row['morning_mean']:.2f} (n={int(row['morning_n'])}), overnight={row['overnight_mean']:.2f} (n={int(row['overnight_n'])}), delta={row['delta_d']:+.2f}")

q1 = q1_inference(df_delta)
print("Q1 inference:", q1)

print("\n=== QUERY 6 FORECAST VS ACTUAL SUMMARY ===")
for r in run_query("""
    SELECT partition_label,
           COUNT(*) AS n_slots,
           SUM(CASE WHEN forecast_intensity IS NOT NULL THEN 1 ELSE 0 END) AS n_with_fc,
           ROUND(AVG(forecast_intensity), 2) AS mean_fc,
           ROUND(AVG(actual_intensity), 2) AS mean_act,
           ROUND(AVG(actual_intensity - forecast_intensity), 2) AS mean_bias,
           ROUND(AVG(ABS(actual_intensity - forecast_intensity)), 2) AS mae,
           ROUND(SQRT(AVG(POWER(actual_intensity - forecast_intensity, 2))), 2) AS rmse
    FROM outcomes
    WHERE outcome_status = 'CAPTURED'
    GROUP BY partition_label
    ORDER BY partition_label
"""):
    print(r)

print("\n=== QUERY 5 LEAKAGE AUDIT ===")
q5 = run_query("""
    SELECT COUNT(*) AS cnt FROM model_fit_manifest mfm
    JOIN outcomes o ON o.outcome_id = mfm.outcome_id
    WHERE (mfm.run_label='VAL_D1' AND o.first_captured_at_utc > TIMESTAMP '2026-11-30 16:00:00')
       OR (mfm.run_label='VAL_D2' AND o.first_captured_at_utc > TIMESTAMP '2026-12-01 16:00:00')
       OR (mfm.run_label='VAL_D3' AND o.first_captured_at_utc > TIMESTAMP '2026-12-02 16:00:00')
       OR (mfm.run_label='FINAL_FREEZE' AND o.first_captured_at_utc > TIMESTAMP '2026-12-04 12:00:00')
""")
print("Leakage rows:", q5[0]["cnt"])

print("\n=== POLLS & QUARANTINE ===")
print("Polls by type/status:", run_query("SELECT poll_type, http_status, valid_flag, COUNT(*) AS cnt FROM snapshot_polls GROUP BY poll_type, http_status, valid_flag ORDER BY poll_type"))
print("Quarantine count:", run_query("SELECT COUNT(*) AS cnt FROM quarantine_payloads")[0]["cnt"])
