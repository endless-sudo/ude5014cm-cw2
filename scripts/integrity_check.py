import sys
import re
from datetime import datetime, timedelta, timezone

sys.path.insert(0, '.')
from app.db import run_query

print("=" * 80)
print("DEEP DATA INTEGRITY AUDIT — TWO DAYS OF COLLECTION (19 & 20 NOV 2026)")
print(f"Audit Execution Timestamp: {datetime.now(timezone.utc).isoformat()} UTC")
print("=" * 80)

audit_passed = True
failures = []

def record_check(name, status, detail=""):
    global audit_passed
    symbol = "✅ PASS" if status else "❌ FAIL"
    if not status:
        audit_passed = False
        failures.append(f"{name}: {detail}")
    print(f"[{symbol}] {name:<45} | {detail}")

# ── CHECK 1: Calendar Spine Completeness & Continuity ────────────────────────
print("\n--- 1. CALENDAR SPINE & CONTINUITY ---")
slots = run_query("""
    SELECT outcome_id, slot_start_utc, slot_end_utc, day_number, hh_index,
           partition_label, outcome_status, first_captured_actual,
           first_captured_at_utc, first_poll_id, forecast_intensity,
           forecast_captured_utc, actual_intensity, actual_index
    FROM outcomes
    ORDER BY slot_start_utc
""")

total_slots = len(slots)
record_check("Total Calendar Spine Slots", total_slots == 1104, f"{total_slots}/1104 slots present")

# Check time continuity (step of exactly 30 minutes)
gaps = 0
duplicates = 0
slot_duration_errors = 0
for i in range(len(slots) - 1):
    curr_start = slots[i]['slot_start_utc']
    next_start = slots[i+1]['slot_start_utc']
    curr_end   = slots[i]['slot_end_utc']
    
    if (curr_end - curr_start) != timedelta(minutes=30):
        slot_duration_errors += 1
    if (next_start - curr_start) != timedelta(minutes=30):
        gaps += 1

record_check("Slot Duration Exactness (30m)", slot_duration_errors == 0, f"{slot_duration_errors} errors")
record_check("Time Continuity (No Gaps)", gaps == 0, f"{gaps} gaps detected")

# ── CHECK 2: Two Full Days Completeness (19 Nov & 20 Nov) ─────────────────────
print("\n--- 2. TWO FULL COLLECTION DAYS COMPLETENESS ---")
d19 = [s for s in slots if s['slot_start_utc'].date() == datetime(2026, 11, 19).date()]
d20 = [s for s in slots if s['slot_start_utc'].date() == datetime(2026, 11, 20).date()]
d21 = [s for s in slots if s['slot_start_utc'].date() == datetime(2026, 11, 21).date()]

d19_captured = sum(1 for s in d19 if s['outcome_status'] == 'CAPTURED')
d20_captured = sum(1 for s in d20 if s['outcome_status'] == 'CAPTURED')
d21_captured = sum(1 for s in d21 if s['outcome_status'] == 'CAPTURED')

record_check("Day 2 (19 Nov) 100% Captured", d19_captured == 48, f"{d19_captured}/48 half-hours captured")
record_check("Day 3 (20 Nov) 100% Captured", d20_captured == 48, f"{d20_captured}/48 half-hours captured")
record_check("Day 4 (21 Nov) In-Flight Captured", d21_captured >= 28, f"{d21_captured}/48 captured so far")

two_days_captured = [s for s in slots if s['slot_start_utc'].date() in (datetime(2026, 11, 19).date(), datetime(2026, 11, 20).date())]

# ── CHECK 3: Provenance Integrity (Condition #1) ──────────────────────────────
print("\n--- 3. PROVENANCE INTEGRITY (Mandatory Condition #1) ---")
missing_provenance = 0
invalid_fk = 0
lookahead_leaks = 0

poll_ids_query = run_query("SELECT poll_id FROM snapshot_polls")
valid_poll_ids = set(r['poll_id'] for r in poll_ids_query)

for s in two_days_captured:
    # 1. Provenance fields non-null
    if (s['first_captured_actual'] is None or 
        s['first_captured_at_utc'] is None or 
        s['first_poll_id'] is None):
        missing_provenance += 1
    
    # 2. Foreign key valid
    if s['first_poll_id'] not in valid_poll_ids:
        invalid_fk += 1
        
    # 3. Temporal ordering: first_captured_at_utc >= slot_end_utc
    if s['first_captured_at_utc'] < s['slot_end_utc']:
        lookahead_leaks += 1

record_check("Non-Null Provenance on All Captured", missing_provenance == 0, f"{missing_provenance} missing")
record_check("Foreign Key Validity (first_poll_id)", invalid_fk == 0, f"{invalid_fk} orphaned FKs")
record_check("Temporal Ordering (Captured >= Slot End)", lookahead_leaks == 0, f"{lookahead_leaks} lookahead breaches")

# ── CHECK 4: Forward Forecast Timeliness & Availability ───────────────────────
print("\n--- 4. FORECAST PROVENANCE & TIMELINESS ---")
forecast_missing = 0
forecast_after_slot = 0

for s in two_days_captured:
    if s['forecast_intensity'] is None:
        forecast_missing += 1
    elif s['forecast_captured_utc'] is not None and s['forecast_captured_utc'] > s['slot_start_utc']:
        forecast_after_slot += 1

record_check("Forecast Availability for All Slots", forecast_missing == 0, f"{forecast_missing} missing")
record_check("Forecast Captured Before Slot Start", forecast_after_slot == 0, f"{forecast_after_slot} captured late")

# ── CHECK 5: Physical Plausibility & Domain Range ─────────────────────────────
print("\n--- 5. PHYSICAL DOMAIN & PLAUSIBILITY ---")
out_of_range_actual = 0
out_of_range_forecast = 0
invalid_indices = 0
valid_index_labels = {'very low', 'low', 'moderate', 'high', 'very high'}

for s in two_days_captured:
    act = s['first_captured_actual']
    fc  = s['forecast_intensity']
    idx = s['actual_index']
    
    # Grid intensity in UK typically 20 - 450 gCO2/kWh
    if act is None or not (10 <= act <= 450):
        out_of_range_actual += 1
    if fc is None or not (10 <= fc <= 450):
        out_of_range_forecast += 1
    if idx is not None and idx.lower() not in valid_index_labels:
        invalid_indices += 1

record_check("Actual Intensity Range [10-450 gCO2]", out_of_range_actual == 0, f"{out_of_range_actual} out of range")
record_check("Forecast Intensity Range [10-450 gCO2]", out_of_range_forecast == 0, f"{out_of_range_forecast} out of range")
record_check("Carbon Rating Index Conformance", invalid_indices == 0, f"{invalid_indices} invalid labels")

# ── CHECK 6: Snapshot Polls & SHA-256 Hash Verification ───────────────────────
print("\n--- 6. SNAPSHOT POLLS & SHA-256 HASHES ---")
polls = run_query("""
    SELECT poll_id, poll_type, http_status, payload_sha256, payload_bytes, valid_flag
    FROM snapshot_polls
""")

invalid_hash_len = 0
invalid_http = 0
invalid_flags = 0
hex_pattern = re.compile(r'^[0-9a-fA-F]{64}$')

for p in polls:
    if not hex_pattern.match(p['payload_sha256']):
        invalid_hash_len += 1
    if p['http_status'] != 200:
        invalid_http += 1
    if p['valid_flag'] != 1:
        invalid_flags += 1

record_check("SHA-256 Hash Format (64-char Hex)", invalid_hash_len == 0, f"{invalid_hash_len} malformed hashes")
record_check("HTTP Status Code (All 200 OK)", invalid_http == 0, f"{invalid_http} non-200 responses")
record_check("Payload Validation Flag (All Valid)", invalid_flags == 0, f"{invalid_flags} invalid payloads")

# Check quarantine table
q_cnt = run_query("SELECT count(*) as cnt FROM quarantine_payloads")[0]['cnt']
record_check("Quarantine Payloads Isolation", q_cnt == 0, f"{q_cnt} quarantined payloads")

# ── CHECK 7: Model Fit Manifest Leakage Audit (Query 5) ───────────────────────
print("\n--- 7. LEAKAGE AUDIT (Query 5) ---")
q5_leakage = run_query("""
    SELECT count(*) as cnt FROM model_fit_manifest mfm
    JOIN outcomes o ON o.outcome_id = mfm.outcome_id
    WHERE (mfm.run_label = 'VAL_D1' AND o.first_captured_at_utc > TIMESTAMP '2026-11-30 16:00:00')
       OR (mfm.run_label = 'VAL_D2' AND o.first_captured_at_utc > TIMESTAMP '2026-12-01 16:00:00')
       OR (mfm.run_label = 'VAL_D3' AND o.first_captured_at_utc > TIMESTAMP '2026-12-02 16:00:00')
       OR (mfm.run_label = 'FINAL_FREEZE' AND o.first_captured_at_utc > TIMESTAMP '2026-12-04 12:00:00')
""")[0]['cnt']
record_check("Query 5 Leakage Audit (Target 0 rows)", q5_leakage == 0, f"{q5_leakage} leakage rows")

# ── CHECK 8: Summary Statistics for the Two Full Days ─────────────────────────
print("\n--- 8. TWO-DAY SUMMARY STATISTICS ---")
stats_19 = run_query("""
    SELECT count(*) as n,
           ROUND(MIN(actual_intensity),1) as min_act,
           ROUND(MAX(actual_intensity),1) as max_act,
           ROUND(AVG(actual_intensity),2) as avg_act,
           ROUND(AVG(forecast_intensity),2) as avg_fc,
           ROUND(AVG(ABS(actual_intensity - forecast_intensity)),2) as mae,
           ROUND(SQRT(AVG(POWER(actual_intensity - forecast_intensity,2))),2) as rmse
    FROM outcomes
    WHERE TRUNC(slot_start_utc, 'DD') = DATE '2026-11-19'
      AND outcome_status = 'CAPTURED'
""")[0]

stats_20 = run_query("""
    SELECT count(*) as n,
           ROUND(MIN(actual_intensity),1) as min_act,
           ROUND(MAX(actual_intensity),1) as max_act,
           ROUND(AVG(actual_intensity),2) as avg_act,
           ROUND(AVG(forecast_intensity),2) as avg_fc,
           ROUND(AVG(ABS(actual_intensity - forecast_intensity)),2) as mae,
           ROUND(SQRT(AVG(POWER(actual_intensity - forecast_intensity,2))),2) as rmse
    FROM outcomes
    WHERE TRUNC(slot_start_utc, 'DD') = DATE '2026-11-20'
      AND outcome_status = 'CAPTURED'
""")[0]

print(f"  Day 2 (19 Nov): N={stats_19['n']}/48 | Range: [{stats_19['min_act']} - {stats_19['max_act']}] | Mean Act: {stats_19['avg_act']} | Mean Fc: {stats_19['avg_fc']} | MAE: {stats_19['mae']} | RMSE: {stats_19['rmse']}")
print(f"  Day 3 (20 Nov): N={stats_20['n']}/48 | Range: [{stats_20['min_act']} - {stats_20['max_act']}] | Mean Act: {stats_20['avg_act']} | Mean Fc: {stats_20['avg_fc']} | MAE: {stats_20['mae']} | RMSE: {stats_20['rmse']}")

print("\n" + "=" * 80)
if audit_passed:
    print("FINAL INTEGRITY VERDICT: ✅ 100% AUDIT PASS — COMPLETE DATA INTEGRITY CONFIRMED")
else:
    print(f"FINAL INTEGRITY VERDICT: ❌ ISSUES DETECTED ({len(failures)} failures)")
    for f in failures:
        print(f"  - {f}")
print("Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0.")
print("=" * 80)
