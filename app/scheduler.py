"""
app/scheduler.py — Decision persistence for Test phase (5–10 Dec)
UDE5014CM CW2 | Protocol v4 | Commit 604c45a

Rules:
  • 43 contiguous 6-slot candidate windows (hh_index 0–43 start index)
  • Tie-break by earliest start_hh_index
  • 16:00 / 17:00 GMT cutoffs enforced
  • Decisions persisted in saved_decisions with SHA-256
  • M0 fallback if frozen model unavailable
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone, timedelta, date

import numpy as np
import pandas as pd

from app.db import execute_dml, run_query, get_connection, get_cursor
from app.models import (
    all_models, load_outcomes_df, evaluate, get_active_frozen_model_id,
    persist_frozen_config, M0OfficialForecast, M1WeeklyLag, M2HoWMean,
    M3Ridge, M4GBR,
)

log = logging.getLogger(__name__)

WINDOW_SIZE = 6     # 6 × 30 min = 3 hours
TOTAL_HH    = 48    # half-hours per day
N_WINDOWS   = 43    # contiguous 6-slot windows (0..42)

TEST_DAYS = [
    date(2026, 12, 5),
    date(2026, 12, 6),
    date(2026, 12, 7),
    date(2026, 12, 8),
    date(2026, 12, 9),
    date(2026, 12, 10),
]

CUTOFF_16H = timedelta(hours=16)   # feature data received_at must be <= D 16:00
CUTOFF_17H = timedelta(hours=17)   # decision must be saved_at <= D 17:00
FINAL_FREEZE_CUTOFF = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def _sha256_decision(slot_start: datetime, model_id: str, predicted: float) -> str:
    raw = f"{slot_start.isoformat()}|{model_id}|{predicted:.6f}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _candidate_windows(day_scores: pd.Series) -> list[tuple[int, float]]:
    """
    For a Series indexed by hh_index (0–47) of predicted intensities,
    return all 43 contiguous 6-slot window means, sorted ascending
    (lowest intensity = best for running a load in a low-carbon window).
    Returns list of (start_hh_index, mean_intensity) sorted by mean, tie-break earliest.
    """
    results = []
    for start in range(N_WINDOWS):
        end = start + WINDOW_SIZE  # exclusive
        window_vals = [day_scores.get(hh, np.nan) for hh in range(start, end)]
        if any(np.isnan(v) for v in window_vals):
            continue
        results.append((start, float(np.mean(window_vals))))

    if not results:
        return []

    # Sort: ascending mean, tie-break earliest start
    results.sort(key=lambda x: (x[1], x[0]))
    return results


def run_decision_job(target_day: date, frozen_model: any = None) -> int:
    """
    For each of the 48 slots on target_day (a TEST day),
    compute the best 6-slot window and persist predictions in saved_decisions.

    Features eligible: received_at_utc <= (target_day - 1 day) 16:00 UTC
    Decision must be saved: <= (target_day - 1 day) 17:00 UTC

    Returns count of decisions saved.
    """
    now_utc = datetime.now(timezone.utc)
    day_start = datetime(target_day.year, target_day.month, target_day.day,
                         0, 0, 0, tzinfo=timezone.utc)
    day_end   = day_start + timedelta(hours=23, minutes=30)
    decision_day = day_start - timedelta(days=1)
    cutoff_16 = decision_day + CUTOFF_16H
    cutoff_17 = decision_day + CUTOFF_17H

    if now_utc > cutoff_17:
        log.warning("DECISION_JOB: past 17:00 cutoff for %s — skipping.", target_day)
        return 0

    # Determine which model to use
    if frozen_model is None:
        model_id = get_active_frozen_model_id()
        if model_id is None:
            log.warning("No frozen model — falling back to M0.")
            model_id    = "M0"
            frozen_model = M0OfficialForecast()
            fallback_reason = "No frozen model at decision time"
        else:
            fallback_reason = None
            # instantiate the matching model class
            _model_map = {
                "M0": M0OfficialForecast, "M1": M1WeeklyLag,
                "M2": M2HoWMean, "M3": M3Ridge, "M4": M4GBR,
            }
            frozen_model = _model_map[model_id]()
    else:
        model_id = frozen_model.model_id
        fallback_reason = None

    # Load features with leakage gate: first_captured_at_utc <= cutoff_16
    df_train = load_outcomes_df(cutoff_16)
    if df_train.empty:
        log.error("No training data available for decision on %s.", target_day)
        return 0

    # The model stays frozen on FINAL_FREEZE data throughout TEST.
    # Reconstruct deterministically without appending duplicate manifest rows.
    if hasattr(frozen_model, "fit"):
        df_frozen = load_outcomes_df(FINAL_FREEZE_CUTOFF)
        frozen_model.fit(df_frozen, "FINAL_FREEZE", FINAL_FREEZE_CUTOFF,
                         record_manifest=False)

    # Load test-day outcome rows (might be PENDING at decision time — that's OK,
    # we predict from features, not future actuals)
    test_slots = run_query("""
        SELECT outcome_id, slot_start_utc, hh_index,
               forecast_intensity, actual_intensity, first_captured_at_utc,
               forecast_captured_utc
          FROM outcomes
         WHERE slot_start_utc >= :day_start
           AND slot_start_utc <= :day_end
           AND partition_label = 'TEST'
         ORDER BY hh_index
    """, {
        "day_start": day_start.replace(tzinfo=None),
        "day_end":   day_end.replace(tzinfo=None),
    })

    if not test_slots:
        log.warning("No TEST slots found for %s.", target_day)
        return 0

    df_test = pd.DataFrame(test_slots)
    df_test["slot_start_utc"] = pd.to_datetime(df_test["slot_start_utc"], utc=True)
    df_test["hh_index"]       = df_test["hh_index"].astype(int)
    df_test["forecast_intensity"] = pd.to_numeric(df_test["forecast_intensity"], errors="coerce")
    df_test["forecast_captured_utc"] = pd.to_datetime(df_test["forecast_captured_utc"], utc=True, errors="coerce")
    df_test.loc[df_test["forecast_captured_utc"] > pd.Timestamp(cutoff_16), "forecast_intensity"] = np.nan

    # Augment test rows with lag features using training data
    df_test["dow"]      = df_test["slot_start_utc"].dt.dayofweek
    df_test["hour_sin"] = np.sin(2 * np.pi * df_test["hh_index"] / 48)
    df_test["hour_cos"] = np.cos(2 * np.pi * df_test["hh_index"] / 48)
    df_test["dow_sin"]  = np.sin(2 * np.pi * df_test["dow"] / 7)
    df_test["dow_cos"]  = np.cos(2 * np.pi * df_test["dow"] / 7)

    # Lag features from training data
    lag_map = df_train.set_index("slot_start_utc")["actual_intensity"].to_dict()
    df_test["lag_48"]  = df_test["slot_start_utc"].apply(
        lambda t: lag_map.get(t - pd.Timedelta(hours=24), np.nan))
    df_test["lag_336"] = df_test["slot_start_utc"].apply(
        lambda t: lag_map.get(t - pd.Timedelta(days=7), np.nan))

    # Generate predictions
    preds = frozen_model.predict(df_test)
    df_test["predicted"] = preds.values

    # Identify max feature source timestamp (leakage control)
    max_feature_src = cutoff_16  # conservatively cap at 16:00

    # Find optimal 6-slot window (minimum mean predicted intensity)
    scores = df_test.set_index("hh_index")["predicted"]
    windows = _candidate_windows(scores)

    if not windows:
        log.warning("No complete windows found for %s — using hh=18 fallback.", target_day)
        windows = [(18, float(df_test["predicted"].mean()))]
        fallback_reason = (fallback_reason or "") + " | no complete window"

    best_start, best_mean = windows[0]
    best_end   = best_start + WINDOW_SIZE - 1

    # The schema and protocol require one prediction per TEST slot (288 total),
    # each row carrying the day's selected window.
    saved = 0
    for _, slot_row in df_test.iterrows():
        slot_start_utc = slot_row["slot_start_utc"]
        pred_val       = float(slot_row["predicted"])
        sha            = _sha256_decision(slot_start_utc, model_id, pred_val)

        # Check not already saved
        existing = run_query(
            "SELECT decision_id FROM saved_decisions "
            "WHERE slot_start_utc = :s",
            {"s": slot_start_utc.replace(tzinfo=None)}
        )
        if existing:
            continue

        execute_dml("""
            INSERT INTO saved_decisions
              (slot_start_utc, outcome_id, model_id, predicted_intensity,
               window_start_hh, window_end_hh,
               max_feature_src_utc, saved_at_utc, decision_sha256, fallback_reason)
            VALUES
              (:slot_start_utc, :outcome_id, :model_id, :pred,
               :win_start, :win_end,
               :max_feat, SYSTIMESTAMP, :sha256, :fallback)
        """, {
            "slot_start_utc": slot_start_utc.replace(tzinfo=None),
            "outcome_id":     int(slot_row["outcome_id"]) if slot_row["outcome_id"] else None,
            "model_id":       model_id,
            "pred":           pred_val,
            "win_start":      best_start,
            "win_end":        best_end,
            "max_feat":       max_feature_src.replace(tzinfo=None),
            "sha256":         sha,
            "fallback":       fallback_reason,
        })
        saved += 1

    log.info(
        "DECISION_JOB %s: saved %d decisions (model=%s, window=%d–%d, mean=%.1f)",
        target_day, saved, model_id, best_start, best_end, best_mean
    )
    return saved


def run_all_test_decisions() -> dict[str, int]:
    """Run decision job for all 6 test days. Returns {date_str: saved_count}."""
    results = {}
    for d in TEST_DAYS:
        count = run_decision_job(d)
        results[str(d)] = count
    return results


# ── Validation fitting orchestrator ──────────────────────────────────────────

def run_validation_fitting(val_day: date, run_label: str) -> dict:
    """
    Train all candidate models (M1–M4) using data captured <= (val_day-1) 16:00.
    Evaluate on val_day outcomes (if any are captured).
    Returns {model_id: {mae, rmse, n}}.
    """
    from datetime import timedelta
    cutoff = datetime(val_day.year, val_day.month, val_day.day,
                      tzinfo=timezone.utc) - timedelta(days=1) + CUTOFF_16H

    df_train = load_outcomes_df(cutoff)
    if df_train.empty:
        log.warning("No training data for %s validation.", run_label)
        return {}

    models = all_models()
    results = {}
    for m in models:
        already_logged = run_query(
            "SELECT 1 AS found FROM model_fit_manifest "
            "WHERE run_label = :label AND model_id = :model_id FETCH FIRST 1 ROWS ONLY",
            {"label": run_label, "model_id": m.model_id},
        )
        if hasattr(m, "fit"):
            m.fit(df_train, run_label, cutoff, record_manifest=not bool(already_logged))
        # Evaluation outcomes are separate from training. Build all predictors
        # using only the history eligible at the cutoff.
        val_start = datetime(val_day.year, val_day.month, val_day.day,
                             tzinfo=timezone.utc)
        val_end   = val_start + timedelta(hours=24)
        rows = run_query("""
            SELECT outcome_id, slot_start_utc, hh_index, forecast_intensity,
                   actual_intensity, first_captured_at_utc
              FROM outcomes
             WHERE slot_start_utc >= :start_utc AND slot_start_utc < :end_utc
               AND partition_label = 'VAL' AND outcome_status = 'CAPTURED'
             ORDER BY hh_index
        """, {"start_utc": val_start.replace(tzinfo=None),
              "end_utc": val_end.replace(tzinfo=None)})
        df_val = pd.DataFrame(rows)
        if not df_val.empty:
            df_val["slot_start_utc"] = pd.to_datetime(df_val["slot_start_utc"], utc=True)
            df_val["hh_index"] = df_val["hh_index"].astype(int)
            df_val["forecast_intensity"] = pd.to_numeric(df_val["forecast_intensity"], errors="coerce")
            df_val["actual_intensity"] = pd.to_numeric(df_val["actual_intensity"], errors="coerce")
            df_val["dow"] = df_val["slot_start_utc"].dt.dayofweek
            df_val["hour_sin"] = np.sin(2 * np.pi * df_val["hh_index"] / 48)
            df_val["hour_cos"] = np.cos(2 * np.pi * df_val["hh_index"] / 48)
            df_val["dow_sin"] = np.sin(2 * np.pi * df_val["dow"] / 7)
            df_val["dow_cos"] = np.cos(2 * np.pi * df_val["dow"] / 7)
            lag_map = df_train.set_index("slot_start_utc")["actual_intensity"].to_dict()
            df_val["lag_48"] = df_val["slot_start_utc"].apply(lambda t: lag_map.get(t - pd.Timedelta(hours=24), np.nan))
            df_val["lag_336"] = df_val["slot_start_utc"].apply(lambda t: lag_map.get(t - pd.Timedelta(days=7), np.nan))
        if not df_val.empty:
            results[m.model_id] = evaluate(m, df_val)
        else:
            results[m.model_id] = {"mae": float("nan"), "rmse": float("nan"), "n": 0}

    return results


def run_final_freeze(validation_results: dict[str, dict]) -> str:
    """Fit all models on the approved freeze cohort and persist the selected model."""
    existing = run_query("SELECT model_id FROM frozen_model_config WHERE is_active = 1")
    if existing:
        return existing[0]["model_id"]
    df_freeze = load_outcomes_df(FINAL_FREEZE_CUTOFF)
    if df_freeze.empty:
        raise RuntimeError("No eligible data for FINAL_FREEZE")

    eligible = [m for m in all_models() if m.model_id in validation_results
                and np.isfinite(validation_results[m.model_id].get("mae", np.nan))]
    if not eligible:
        raise RuntimeError("Validation results contain no selectable model")
    winner = min(eligible, key=lambda m: (validation_results[m.model_id]["mae"], m.model_id))

    fitted = {}
    for model in all_models():
        already_logged = run_query(
            "SELECT 1 AS found FROM model_fit_manifest "
            "WHERE run_label = 'FINAL_FREEZE' AND model_id = :model_id "
            "FETCH FIRST 1 ROWS ONLY", {"model_id": model.model_id})
        model.fit(df_freeze, "FINAL_FREEZE", FINAL_FREEZE_CUTOFF,
                  record_manifest=not bool(already_logged))
        fitted[model.model_id] = model
    metrics = validation_results[winner.model_id]
    persist_frozen_config(winner.model_id, datetime.now(timezone.utc),
                          metrics["mae"], metrics["rmse"], winner.get_params())
    return winner.model_id


def run_model_recovery() -> tuple[dict[str, dict], str]:
    """Backfill validation and freeze manifests using their original data cutoffs."""
    validation = {}
    for day, label in (
        (date(2026, 12, 1), "VAL_D1"),
        (date(2026, 12, 2), "VAL_D2"),
        (date(2026, 12, 3), "VAL_D3"),
    ):
        validation[label] = run_validation_fitting(day, label)

    aggregate = {}
    for model_id in ("M0", "M1", "M2", "M3", "M4"):
        rows = [v[model_id] for v in validation.values()
                if model_id in v and v[model_id].get("n", 0) > 0
                and np.isfinite(v[model_id].get("mae", np.nan))]
        if rows:
            n_total = sum(r["n"] for r in rows)
            aggregate[model_id] = {
                "mae": sum(r["mae"] * r["n"] for r in rows) / n_total,
                "rmse": float(np.sqrt(sum(r["rmse"] ** 2 * r["n"] for r in rows) / n_total)),
                "n": n_total,
            }
    winner = run_final_freeze(aggregate)
    return aggregate, winner
