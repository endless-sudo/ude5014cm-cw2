import sys
from datetime import datetime, timezone

sys.path.insert(0, ".")
from app.db import run_query

print("=" * 88)
print(f"COLLECTION STATUS SNAPSHOT — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")
print("=" * 88)

rows = run_query("""
    SELECT TRUNC(slot_start_utc, 'DD') AS d,
           partition_label,
           COUNT(*) AS total,
           SUM(CASE WHEN outcome_status='CAPTURED' THEN 1 ELSE 0 END) AS cap,
           SUM(CASE WHEN outcome_status='STARTUP_LOSS' THEN 1 ELSE 0 END) AS sl,
           SUM(CASE WHEN outcome_status='PENDING' THEN 1 ELSE 0 END) AS pend,
           SUM(CASE WHEN forecast_intensity IS NOT NULL THEN 1 ELSE 0 END) AS has_fc,
           SUM(CASE WHEN actual_day7 IS NOT NULL THEN 1 ELSE 0 END) AS has_d7
    FROM outcomes
    GROUP BY TRUNC(slot_start_utc, 'DD'), partition_label
    ORDER BY d
""")
print(f"{'Date (UTC)':<12} {'Part':<7} {'Tot':>4} {'Cap':>4} {'SL':>4} {'Pend':>4} {'Fc':>4} {'Day7':>4}")
print("-" * 55)
for r in rows:
    print(f"{r['d'].strftime('%Y-%m-%d'):<12} {r['partition_label']:<7} {r['total']:>4} {r['cap']:>4} {r['sl']:>4} {r['pend']:>4} {r['has_fc']:>4} {r['has_d7']:>4}")

print("\n--- PARTITION TOTALS ---")
parts = run_query("""
    SELECT partition_label,
           COUNT(*) AS total,
           SUM(CASE WHEN outcome_status='CAPTURED' THEN 1 ELSE 0 END) AS cap,
           SUM(CASE WHEN outcome_status='STARTUP_LOSS' THEN 1 ELSE 0 END) AS sl,
           SUM(CASE WHEN outcome_status='PENDING' THEN 1 ELSE 0 END) AS pend,
           SUM(CASE WHEN forecast_intensity IS NOT NULL THEN 1 ELSE 0 END) AS has_fc,
           SUM(CASE WHEN actual_day7 IS NOT NULL THEN 1 ELSE 0 END) AS has_d7
    FROM outcomes
    GROUP BY partition_label
    ORDER BY MIN(day_number)
""")
for p in parts:
    print(f"  {p['partition_label']:<7}: total={p['total']:>3} | captured={p['cap']:>3} | startup_loss={p['sl']:>2} | pending={p['pend']:>3} | forecast={p['has_fc']:>3} | day7={p['has_d7']:>3}")

print("\n--- MANIFEST / FREEZE / DECISIONS ---")
mfm = run_query("SELECT run_label, model_id, COUNT(*) AS cnt FROM model_fit_manifest GROUP BY run_label, model_id ORDER BY run_label, model_id")
print("  model_fit_manifest:", mfm)
fmc = run_query("SELECT config_id, model_id, frozen_at_utc, val_mae, val_rmse, is_active FROM frozen_model_config")
print("  frozen_model_config:", fmc)
dec = run_query("SELECT COUNT(*) AS cnt FROM saved_decisions")
print("  saved_decisions:", dec[0]["cnt"])
print("Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0.")
