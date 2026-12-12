"""
app/models.py — M0–M4 model implementations
UDE5014CM CW2 | Protocol v4 | Commit 604c45a

Models:
  M0  Official CI forecast (retrieved from API, baseline)
  M1  Weekly lag  T-336 (actual intensity 7 days prior)
  M2  Half-hour-of-week historical mean (HoW mean)
  M3  Ridge regression with diurnal + lag features (leakage-safe)
  M4  Gradient Boosting Regressor (leakage-safe)

All models:
  • Accept a training DataFrame with columns from outcomes
  • Record every used outcome_id in model_fit_manifest
  • Enforce max_feature_src_utc <= cutoff param (leakage gate)
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline

from app.db import execute_dml, run_query, get_connection, get_cursor

log = logging.getLogger(__name__)

MODEL_IDS = ("M0", "M1", "M2", "M3", "M4")

# ── Data loader ──────────────────────────────────────────────────────────────

def load_outcomes_df(cutoff_utc: datetime) -> pd.DataFrame:
    """
    Load all CAPTURED outcome rows with first_captured_at_utc <= cutoff_utc.
    Returns a DataFrame with typed columns.
    """
    rows = run_query("""
        SELECT
          outcome_id,
          slot_start_utc,
          slot_end_utc,
          day_number,
          hh_index,
          partition_label,
          outcome_status,
          forecast_intensity,
          actual_intensity,
          first_captured_at_utc
        FROM outcomes
        WHERE outcome_status = 'CAPTURED'
          AND first_captured_at_utc <= :cutoff
        ORDER BY slot_start_utc
    """, {"cutoff": cutoff_utc.replace(tzinfo=None)})

    df = pd.DataFrame(rows)
    if df.empty:
        return df

    # Ensure datetime types
    for col in ("slot_start_utc", "slot_end_utc", "first_captured_at_utc"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], utc=True)

    df["hh_index"]          = df["hh_index"].astype(int)
    df["day_number"]        = df["day_number"].astype(int)
    df["actual_intensity"]  = pd.to_numeric(df["actual_intensity"],  errors="coerce")
    df["forecast_intensity"] = pd.to_numeric(df["forecast_intensity"], errors="coerce")

    # Derived features (leakage-safe — all from slot metadata / past actuals)
    df["dow"]          = df["slot_start_utc"].dt.dayofweek   # 0=Mon
    df["hour_sin"]     = np.sin(2 * np.pi * df["hh_index"] / 48)
    df["hour_cos"]     = np.cos(2 * np.pi * df["hh_index"] / 48)
    df["dow_sin"]      = np.sin(2 * np.pi * df["dow"] / 7)
    df["dow_cos"]      = np.cos(2 * np.pi * df["dow"] / 7)

    # T-48 lag (same half-hour, prior day) — requires merge
    lag48 = df[["slot_start_utc", "actual_intensity"]].copy()
    lag48 = lag48.rename(columns={"actual_intensity": "lag_48"})
    lag48["slot_start_utc"] = lag48["slot_start_utc"] + pd.Timedelta(hours=24)
    df = df.merge(lag48, on="slot_start_utc", how="left")

    # T-336 lag (same half-hour, 7 days prior)
    lag336 = df[["slot_start_utc", "actual_intensity"]].copy()
    lag336 = lag336.rename(columns={"actual_intensity": "lag_336"})
    lag336["slot_start_utc"] = lag336["slot_start_utc"] + pd.Timedelta(days=7)
    df = df.merge(lag336, on="slot_start_utc", how="left")

    return df


# ── Manifest logging ──────────────────────────────────────────────────────────

def log_manifest(
    run_label: str,
    model_id: str,
    outcome_ids: list[int],
    max_feature_src_utc: datetime,
) -> None:
    """
    Log all outcome_ids used in this model fit to model_fit_manifest.
    run_label: VAL_D1 | VAL_D2 | VAL_D3 | FINAL_FREEZE
    """
    if not outcome_ids:
        return
    fitted_at = datetime.now(timezone.utc).replace(tzinfo=None)
    max_feat  = max_feature_src_utc.replace(tzinfo=None)

    sql = """
        INSERT INTO model_fit_manifest
          (run_label, outcome_id, model_id, fitted_at_utc, max_feature_src_utc)
        VALUES
          (:run_label, :outcome_id, :model_id, :fitted_at_utc, :max_feature_src_utc)
    """
    rows = [
        {
            "run_label":          run_label,
            "outcome_id":         int(oid),
            "model_id":           model_id,
            "fitted_at_utc":      fitted_at,
            "max_feature_src_utc": max_feat,
        }
        for oid in outcome_ids
    ]
    with get_connection() as conn:
        with get_cursor(conn) as cur:
            cur.executemany(sql, rows)
        conn.commit()
    log.info("Manifest: %d outcome IDs logged for %s/%s", len(rows), run_label, model_id)


# ── M0: Official forecast (baseline) ─────────────────────────────────────────

class M0OfficialForecast:
    """Uses the API-fetched forecast_intensity as the prediction."""
    model_id = "M0"
    _global_mean = 200.0

    def predict(self, df: pd.DataFrame) -> pd.Series:
        return df["forecast_intensity"].fillna(self._global_mean)

    def fit(self, df: pd.DataFrame, run_label: str, cutoff: datetime,
            record_manifest: bool = True) -> None:
        # M0 has no fitting; log the outcome IDs it 'uses'
        clean = df["actual_intensity"].dropna()
        if not clean.empty:
            self._global_mean = float(clean.mean())
        oids = df["outcome_id"].dropna().astype(int).tolist()
        if record_manifest:
            log_manifest(run_label, self.model_id, oids, cutoff)

    def get_params(self) -> dict:
        return {"type": "official_forecast_passthrough"}


# ── M1: Weekly lag T-336 ──────────────────────────────────────────────────────

class M1WeeklyLag:
    """Predicts using actual_intensity from 7 days prior (T-336 half-hours)."""
    model_id = "M1"
    _global_mean = 200.0

    def fit(self, df: pd.DataFrame, run_label: str, cutoff: datetime,
            record_manifest: bool = True) -> None:
        clean = df["actual_intensity"].dropna()
        if not clean.empty:
            self._global_mean = float(clean.mean())
        oids = df["outcome_id"].dropna().astype(int).tolist()
        if record_manifest:
            log_manifest(run_label, self.model_id, oids, cutoff)

    def predict(self, df: pd.DataFrame) -> pd.Series:
        # lag_336 column built in load_outcomes_df
        return df["lag_336"].fillna(df["forecast_intensity"]).fillna(self._global_mean)

    def get_params(self) -> dict:
        return {"type": "weekly_lag_T336"}


# ── M2: Half-hour-of-week historical mean ─────────────────────────────────────

class M2HoWMean:
    """Predicts using the mean actual_intensity for each (dow, hh_index) pair."""
    model_id = "M2"
    _lookup: dict[tuple[int, int], float] = {}

    def fit(self, df: pd.DataFrame, run_label: str, cutoff: datetime,
            record_manifest: bool = True) -> None:
        clean = df.dropna(subset=["actual_intensity", "dow", "hh_index"])
        self._lookup = (
            clean.groupby(["dow", "hh_index"])["actual_intensity"]
            .mean()
            .to_dict()
        )
        oids = df["outcome_id"].dropna().astype(int).tolist()
        if record_manifest:
            log_manifest(run_label, self.model_id, oids, cutoff)
        self._global_mean = float(clean["actual_intensity"].mean())

    def predict(self, df: pd.DataFrame) -> pd.Series:
        def _lookup_row(row: pd.Series) -> float:
            key = (int(row["dow"]), int(row["hh_index"]))
            return self._lookup.get(key, self._global_mean)
        return df.apply(_lookup_row, axis=1)

    def get_params(self) -> dict:
        return {"type": "how_mean", "n_lookup_keys": len(self._lookup)}


# ── M3: Ridge regression with diurnal/lag features ───────────────────────────

FEATURES_M3 = ["hour_sin", "hour_cos", "dow_sin", "dow_cos", "lag_48", "lag_336", "forecast_intensity"]


class M3Ridge:
    """Ridge regression with leakage-safe diurnal and lag features."""
    model_id = "M3"

    def __init__(self, alpha: float = 10.0):
        self.alpha = alpha
        self._pipe: Pipeline | None = None
        self._global_mean: float = 200.0
        self._feature_fill = pd.Series(dtype=float)

    def _prep(self, df: pd.DataFrame) -> np.ndarray:
        X = df[FEATURES_M3].copy()
        fill = self._feature_fill if not self._feature_fill.empty else X.mean().fillna(0.0)
        X = X.fillna(fill).fillna(0.0)
        return X.values

    def fit(self, df: pd.DataFrame, run_label: str, cutoff: datetime,
            record_manifest: bool = True) -> None:
        clean = df.dropna(subset=["actual_intensity"]).copy()
        if clean.empty:
            log.warning("M3 fit: no clean rows — skipping.")
            return
        self._global_mean = float(clean["actual_intensity"].mean())
        self._feature_fill = clean[FEATURES_M3].mean().fillna(0.0)
        X = self._prep(clean)
        y = clean["actual_intensity"].values
        self._pipe = Pipeline([
            ("scaler", StandardScaler()),
            ("ridge",  Ridge(alpha=self.alpha)),
        ])
        self._pipe.fit(X, y)
        oids = clean["outcome_id"].dropna().astype(int).tolist()
        if record_manifest:
            log_manifest(run_label, self.model_id, oids, cutoff)
        log.info("M3 fitted on %d rows (alpha=%.1f).", len(clean), self.alpha)

    def predict(self, df: pd.DataFrame) -> pd.Series:
        if self._pipe is None:
            return pd.Series([self._global_mean] * len(df), index=df.index)
        X = self._prep(df)
        return pd.Series(self._pipe.predict(X), index=df.index)

    def get_params(self) -> dict:
        return {"type": "ridge", "alpha": self.alpha}


# ── M4: Gradient Boosting Regressor ──────────────────────────────────────────

FEATURES_M4 = ["hour_sin", "hour_cos", "dow_sin", "dow_cos",
                "hh_index", "dow", "lag_48", "lag_336", "forecast_intensity"]


class M4GBR:
    """Gradient Boosting Regressor with leakage-safe features."""
    model_id = "M4"

    def __init__(self, n_estimators: int = 200, max_depth: int = 4,
                 learning_rate: float = 0.05, subsample: float = 0.8):
        self.n_estimators  = n_estimators
        self.max_depth     = max_depth
        self.learning_rate = learning_rate
        self.subsample     = subsample
        self._model: GradientBoostingRegressor | None = None
        self._global_mean: float = 200.0
        self._feature_fill = pd.Series(dtype=float)

    def _prep(self, df: pd.DataFrame) -> np.ndarray:
        X = df[FEATURES_M4].copy()
        fill = self._feature_fill if not self._feature_fill.empty else X.mean().fillna(0.0)
        X = X.fillna(fill).fillna(0.0)
        return X.values

    def fit(self, df: pd.DataFrame, run_label: str, cutoff: datetime,
            record_manifest: bool = True) -> None:
        clean = df.dropna(subset=["actual_intensity"]).copy()
        if clean.empty:
            log.warning("M4 fit: no clean rows — skipping.")
            return
        self._global_mean = float(clean["actual_intensity"].mean())
        self._feature_fill = clean[FEATURES_M4].mean().fillna(0.0)
        X = self._prep(clean)
        y = clean["actual_intensity"].values
        self._model = GradientBoostingRegressor(
            n_estimators=self.n_estimators,
            max_depth=self.max_depth,
            learning_rate=self.learning_rate,
            subsample=self.subsample,
            random_state=42,
        )
        self._model.fit(X, y)
        oids = clean["outcome_id"].dropna().astype(int).tolist()
        if record_manifest:
            log_manifest(run_label, self.model_id, oids, cutoff)
        log.info("M4 fitted on %d rows (n_est=%d).", len(clean), self.n_estimators)

    def predict(self, df: pd.DataFrame) -> pd.Series:
        if self._model is None:
            return pd.Series([self._global_mean] * len(df), index=df.index)
        X = self._prep(df)
        return pd.Series(self._model.predict(X), index=df.index)

    def get_params(self) -> dict:
        return {
            "type":          "gradient_boosting",
            "n_estimators":  self.n_estimators,
            "max_depth":     self.max_depth,
            "learning_rate": self.learning_rate,
            "subsample":     self.subsample,
        }


# ── Model factory ─────────────────────────────────────────────────────────────

def all_models() -> list[Any]:
    return [M0OfficialForecast(), M1WeeklyLag(), M2HoWMean(), M3Ridge(), M4GBR()]


def evaluate(model: Any, df: pd.DataFrame) -> dict[str, float]:
    """Return MAE and RMSE on the given DataFrame."""
    preds = model.predict(df)
    errors = df["actual_intensity"].values - preds.values
    valid_mask = ~np.isnan(errors)
    errors = errors[valid_mask]
    if len(errors) == 0:
        return {"mae": float("nan"), "rmse": float("nan"), "n": 0}
    return {
        "mae":  float(np.mean(np.abs(errors))),
        "rmse": float(np.sqrt(np.mean(errors ** 2))),
        "n":    int(np.sum(valid_mask)),
    }


# ── Freeze management ─────────────────────────────────────────────────────────

def persist_frozen_config(
    model_id: str, frozen_at: datetime,
    val_mae: float, val_rmse: float, params: dict
) -> None:
    """
    Deactivate all existing frozen_model_config rows and insert a new active one.
    Must be called exactly once at FINAL_FREEZE.
    """
    execute_dml("UPDATE frozen_model_config SET is_active = 0")
    execute_dml("""
        INSERT INTO frozen_model_config
          (model_id, frozen_at_utc, val_mae, val_rmse, model_params, is_active)
        VALUES (:mid, :fat, :mae, :rmse, :params, 1)
    """, {
        "mid":    model_id,
        "fat":    frozen_at.replace(tzinfo=None),
        "mae":    val_mae,
        "rmse":   val_rmse,
        "params": json.dumps(params),
    })
    log.info("Frozen model config set: %s (MAE=%.4f, RMSE=%.4f)",
             model_id, val_mae, val_rmse)


def get_active_frozen_model_id() -> str | None:
    """Return the model_id of the single active frozen model, or None."""
    rows = run_query(
        "SELECT model_id FROM frozen_model_config WHERE is_active = 1")
    return rows[0]["model_id"] if rows else None
