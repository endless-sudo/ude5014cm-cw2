# UDE5014CM CW2 — Mid-Collection Check-In Report (2 December 2026)

**Module:** UDE5014CM — Data Science for Developers (CW2)  
**Module Leader:** Sanjar Bekov  
**Student:** Firdavsbek  
**Protocol:** v4 (Git commit `604c45a`, approved `2026-11-18 04:48:00 UTC`)  
**Report Timestamp:** `2026-12-02 04:36 UTC` (`09:36 +05` Tashkent)  
**Database:** Native Oracle Database 23ai Free (`FREEPDB1`, `oracledb` thin mode)

> *Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0.*

---

## 1. Collection Volume & Schedule Compliance

Out of the **1,104 half-hour slots** in the Schedule A calendar spine (`2026-11-18 00:00` → `2026-12-10 23:30 UTC`):

| Partition | Date Range (UTC) | Total Slots | `CAPTURED` | `STARTUP_LOSS` | `PENDING` | Forward Forecasts | Day-7 Checks (`actual_day7`) |
|---|---|---:|---:|---:|---:|---:|---:|
| **TRAIN** | 18 Nov – 30 Nov | 624 | **576** | 48 *(18 Nov)* | 0 | **576** | 224 *(to date)* |
| **VAL** | 1 Dec – 3 Dec | 144 | **57** | 0 | 87 | **97** | 0 *(due 8–10 Dec)* |
| **BUFFER** | 4 Dec | 48 | 0 | 0 | 48 | 0 | 0 |
| **TEST** | 5 Dec – 10 Dec | 288 | 0 | 0 | 288 | 0 | — *(post-cutoff)* |
| **TOTAL** | **18 Nov – 10 Dec** | **1,104** | **633** | **48** | **423** | **673** | **224** |

- **Assignable 720-slot view** *(excluding Day 1 startup losses & Buffer)*: **576** (`19–30 Nov`) + **57** (`1–2 Dec` so far) = **633 slots captured** to date; **100% of collectible TRAIN slots (576/576)** are captured with full provenance (`first_captured_actual`, `first_captured_at_utc`, `first_poll_id`).
- **API & Storage Integrity:** `1,379` total HTTP `200 OK` polls (`522` `SNAPSHOT_POLL`, `633` `OUTCOME_SWEEP`, `224` `DAY7_CHECK`), **0 quarantined payloads**, **0 leakage rows** (Query 5).
- **Mandatory Condition #1 Evidence:** Verified and archived in `outputs/oracle_fixture_evidence_604c45a.txt` (all blocks passing, including `ORA-02290` check constraint `chk_captured_provenance`, `ORA-20001`, and `ORA-20003`).

---

## 2. Transparent Incident Log (PC Downtime on 1 Dec)

Between **`2026-11-30 19:40 UTC`** and **`2026-12-02 04:35 UTC`** (~33 hours), the host PC was powered off/sleeping (`33` missed Task Scheduler runs). Upon restart on `2026-12-02 04:35 UTC`:

1. **Actuals recovered cleanly:** `OUTCOME_SWEEP` immediately swept all **66/66** elapsed slots (`30 Nov 19:30–23:30`, all `48` slots of `1 Dec`, and `2 Dec 00:00–04:00`), preserving their true capture timestamps (`first_captured_at_utc = 2026-12-02 04:35–04:36 UTC`).
2. **Missed `2 Dec` pre-cutoff forecast snapshot:** `1 Dec` already had `48/48` forward forecasts captured on `30 Nov 00:10 UTC` (before `30 Nov 16:00`), and `3 Dec` already has `48/48` forward forecasts captured on `2 Dec 04:35 UTC` (before `2 Dec 16:00`). However, **`2 Dec` (`VAL` Day 2) missed its `1 Dec 16:00 UTC` forecast snapshot** (`1/48` overlapping `23:30` slot only).
3. **Missed Day-7 (`actual_day7`) windows:** Under the strict `[cutoff_7d_utc, cutoff_7d_utc + 30 min]` capture rule, **74** Day-7 checks were missed (`9` on `19 Nov 13:00–17:00`, `8` on `23 Nov 20:00–23:30`, `48` on `24 Nov`, and `9` on `25 Nov 00:00–04:00`) and are logged for Query 14 reporting rather than backfilled outside the window.
4. **Validation Fitting (`VAL_D1`, `VAL_D2`, `VAL_D3`):** Because of the downtime, `model_fit_manifest` has not yet been populated for `VAL_D1` (`30 Nov 16:00`) and `VAL_D2` (`1 Dec 16:00`). Because `outcomes.first_captured_at_utc` is immutable, replaying `VAL_D1` (`<= 2026-11-30 16:00`) and `VAL_D2` (`<= 2026-12-01 16:00`) reproduces the exact eligible training sets without lookahead leakage.

---

## 3. Preliminary Results to Date (Exploratory Snapshot)

### Forecast Baseline (`M0`, Query 6 — Paired Captured Slots)
- **TRAIN (`576` slots):** Mean Actual `159.92` vs Mean Forecast `135.09` gCO₂/kWh | Bias `+24.83` | MAE `36.16` | RMSE `44.26`
- **VAL (`48` slots on 1 Dec):** Mean Actual `113.69` vs Mean Forecast `101.29` gCO₂/kWh | Bias `+12.40` | MAE `16.85` | RMSE `18.66`

### Primary Investigation (Q1 — Signed Diurnal Contrast $\Delta(d)$)
Across the **13 complete days** (`19 Nov – 1 Dec`) meeting coverage ($\ge 5/6$ morning `09:00–11:30` and $\ge 10/12$ overnight `00:00–05:30`):
- **Mean $\Delta(d)$:** **`+27.12 gCO₂/kWh`** (`SD = 23.20`)
- **3-day Moving-Block Bootstrap 95% CI:** `[15.91, 34.76]`
- **5-day Moving-Block Bootstrap 95% CI:** `[20.22, 33.53]`
- **Newey-West HAC 95% CI:** `[18.86, 35.38]` ($p = 1.23 \times 10^{-10}$)

---

## 4. Questions for Module Leader Confirmation

1. **Validation Day 2 (`2 Dec`) missing `D-1 16:00` forecast snapshot:** Is it acceptable to report `2 Dec` (`VAL` Day 2) as missing `M0` forecast coverage due to the logged 1 Dec PC downtime while evaluating `M1–M4` cleanly on `2 Dec` actuals (or restricting `M0` common-support comparison to `1 Dec` + `3 Dec`)?
2. **Manifest replay for `VAL_D1` & `VAL_D2`:** Since `outcomes.first_captured_at_utc` enforces the exact historical cutoff (`<= 2026-11-30 16:00` and `<= 2026-12-01 16:00`), is executing `VAL_D1` and `VAL_D2` now (alongside `VAL_D3` at `2 Dec 16:00`) ahead of the **`4 Dec 12:00 UTC` model-selection freeze** approved?
3. **Day-7 missed windows (`74` slots):** Confirming we keep these as `MISSED` in Query 14 without out-of-window backfilling, strictly respecting Condition #3.
