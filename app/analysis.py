"""
app/analysis.py — Q1 (bootstrap+HAC), Q2/Q3 exploratory, 7 robustness checks, 5 figures
UDE5014CM CW2 | Protocol v4 | Commit 604c45a
Attribution: Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import scipy.stats as stats
import statsmodels.api as sm

from app.db import run_query

log = logging.getLogger(__name__)

FIGURES_DIR = Path(os.getenv("FIGURES_DIR", "figures"))
CC_ATTR = "Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0."

# ── Q1: Diurnal contrast with block bootstrap + Newey-West HAC ───────────────

def compute_delta_series() -> pd.DataFrame:
    """
    Load Query 1 data: signed diurnal contrast Δ(d) for each calendar day.
    Returns a DataFrame with columns: day_number, calendar_date, delta_d, coverage_met.
    """
    rows = run_query("""
        SELECT
          day_number,
          TRUNC(slot_start_utc, 'DD')     AS calendar_date,
          COUNT(CASE WHEN hh_index BETWEEN 18 AND 23
                      AND outcome_status = 'CAPTURED' THEN 1 END) AS morning_n,
          AVG(CASE  WHEN hh_index BETWEEN 18 AND 23
                      AND outcome_status = 'CAPTURED' THEN actual_intensity END) AS morning_mean,
          COUNT(CASE WHEN hh_index BETWEEN 0  AND 11
                      AND outcome_status = 'CAPTURED' THEN 1 END) AS overnight_n,
          AVG(CASE  WHEN hh_index BETWEEN 0  AND 11
                      AND outcome_status = 'CAPTURED' THEN actual_intensity END) AS overnight_mean
        FROM outcomes
        WHERE partition_label IN ('TRAIN','VAL','TEST')
        GROUP BY day_number, TRUNC(slot_start_utc, 'DD')
        ORDER BY day_number
    """)

    df = pd.DataFrame(rows)
    if df.empty:
        return df

    df["morning_n"]   = pd.to_numeric(df["morning_n"],   errors="coerce").fillna(0).astype(int)
    df["overnight_n"] = pd.to_numeric(df["overnight_n"], errors="coerce").fillna(0).astype(int)
    df["morning_mean"]   = pd.to_numeric(df["morning_mean"],   errors="coerce")
    df["overnight_mean"] = pd.to_numeric(df["overnight_mean"], errors="coerce")
    df["coverage_met"] = (df["morning_n"] >= 5) & (df["overnight_n"] >= 10)
    df["delta_d"] = np.where(
        df["coverage_met"],
        df["morning_mean"] - df["overnight_mean"],
        np.nan
    )
    return df


def _moving_block_bootstrap(series: np.ndarray, block_size: int = 3,
                              n_boot: int = 9999, seed: int = 42) -> np.ndarray:
    """
    Moving-block bootstrap of the sample mean.
    Returns array of bootstrap mean estimates.
    """
    rng = np.random.default_rng(seed)
    n = len(series)
    boot_means = np.empty(n_boot)
    for i in range(n_boot):
        # Sample ceil(n/block_size) blocks, then trim to n
        n_blocks = int(np.ceil(n / block_size))
        starts   = rng.integers(0, n - block_size + 1, size=n_blocks)
        sample   = np.concatenate([series[s:s + block_size] for s in starts])[:n]
        boot_means[i] = sample.mean()
    return boot_means


def q1_inference(df: pd.DataFrame) -> dict:
    """
    Primary statistical investigation (Q1):
    Test H0: mean Δ(d) = 0 (no diurnal contrast in carbon intensity).
    Uses:
      1. 3-day moving-block bootstrap (n=9999)
      2. 5-day moving-block bootstrap (n=9999)
      3. Newey-West HAC 95% CI via OLS regression intercept
    Returns dict with estimates, CIs, p-values.
    """
    eligible = df[df["coverage_met"] & df["delta_d"].notna()]["delta_d"].values

    if len(eligible) < 3:
        log.warning("Q1: insufficient eligible days (%d) for inference.", len(eligible))
        return {"n_days": len(eligible), "mean_delta": float("nan"), "error": "insufficient data"}

    n = len(eligible)
    mean_delta = float(eligible.mean())

    # 3-day block bootstrap
    boot3 = _moving_block_bootstrap(eligible, block_size=3, n_boot=9999)
    ci3   = np.percentile(boot3, [2.5, 97.5])

    # 5-day block bootstrap
    boot5 = _moving_block_bootstrap(eligible, block_size=5, n_boot=9999)
    ci5   = np.percentile(boot5, [2.5, 97.5])

    # Bootstrap p-values (two-sided: proportion of bootstrap means <= 0)
    p3 = 2 * min(np.mean(boot3 <= 0), np.mean(boot3 >= 0))
    p5 = 2 * min(np.mean(boot5 <= 0), np.mean(boot5 >= 0))

    # Newey-West HAC via OLS: regress delta_d on intercept
    y    = eligible
    X    = np.ones((n, 1))
    model = sm.OLS(y, X).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
    ci_hac = model.conf_int(alpha=0.05)
    hac_lo = float(ci_hac[0][0])
    hac_hi = float(ci_hac[0][1])
    hac_p  = float(model.pvalues[0])

    return {
        "n_days":          n,
        "mean_delta":      mean_delta,
        "std_delta":       float(eligible.std(ddof=1)),
        "boot3_ci_lo":     float(ci3[0]),
        "boot3_ci_hi":     float(ci3[1]),
        "boot3_p":         float(p3),
        "boot5_ci_lo":     float(ci5[0]),
        "boot5_ci_hi":     float(ci5[1]),
        "boot5_p":         float(p5),
        "hac_ci_lo":       hac_lo,
        "hac_ci_hi":       hac_hi,
        "hac_p":           hac_p,
        "reject_h0_5pct":  (hac_p < 0.05 and 0.0 not in range(int(hac_lo*10), int(hac_hi*10)+1)),
    }


def _robustness_checks(df: pd.DataFrame, result: dict) -> list[dict]:
    """
    7 robustness checks on Q1.
    Returns list of {check, description, result, notes}.
    """
    eligible = df[df["coverage_met"] & df["delta_d"].notna()]["delta_d"].values
    checks = []

    # 1. Full-coverage subset (all 6 morning + all 12 overnight)
    full_cov = df[
        (df["morning_n"] >= 6) & (df["overnight_n"] >= 12) & df["delta_d"].notna()
    ]["delta_d"].values
    checks.append({
        "check": "RC1",
        "description": "Full-coverage subset (6/6 morning, 12/12 overnight)",
        "n":      len(full_cov),
        "mean":   float(full_cov.mean()) if len(full_cov) else float("nan"),
        "direction_consistent": (
            (float(full_cov.mean()) > 0) == (result.get("mean_delta", 0) > 0)
            if len(full_cov) > 0 else None
        ),
    })

    # 2. Exclude first 2 days (potential startup data quality issues)
    excl_startup = eligible[2:] if len(eligible) > 2 else eligible
    checks.append({
        "check": "RC2",
        "description": "Exclude first 2 calendar days (startup period)",
        "n":    len(excl_startup),
        "mean": float(excl_startup.mean()) if len(excl_startup) else float("nan"),
    })

    # 3. Trimmed mean (10% trim each side)
    if len(eligible) >= 5:
        trimmed = stats.trim_mean(eligible, 0.10)
        checks.append({
            "check": "RC3", "description": "10% trimmed mean", "n": len(eligible),
            "trimmed_mean": float(trimmed),
        })
    else:
        checks.append({"check": "RC3", "description": "10% trimmed mean", "n": len(eligible), "trimmed_mean": float("nan")})

    # 4. Signed-rank test (Wilcoxon)
    if len(eligible) >= 5:
        stat_w, pval_w = stats.wilcoxon(eligible, alternative="greater")
        checks.append({
            "check": "RC4", "description": "Wilcoxon signed-rank (H1: Δ>0)",
            "statistic": float(stat_w), "p_value": float(pval_w), "n": len(eligible),
        })
    else:
        checks.append({"check": "RC4", "description": "Wilcoxon signed-rank", "n": len(eligible), "note": "insufficient data"})

    # 5. Weekday vs weekend split
    if "calendar_date" in df.columns:
        df2 = df[df["coverage_met"] & df["delta_d"].notna()].copy()
        df2["calendar_date"] = pd.to_datetime(df2["calendar_date"])
        df2["is_weekend"] = df2["calendar_date"].dt.dayofweek >= 5
        wd = df2[~df2["is_weekend"]]["delta_d"].values
        we = df2[ df2["is_weekend"]]["delta_d"].values
        checks.append({
            "check": "RC5", "description": "Weekday vs weekend split",
            "weekday_mean": float(wd.mean()) if len(wd) else float("nan"),
            "weekend_mean": float(we.mean()) if len(we) else float("nan"),
            "n_weekday": len(wd), "n_weekend": len(we),
        })
    else:
        checks.append({"check": "RC5", "description": "Weekday vs weekend", "note": "calendar_date unavailable"})

    # 6. Lag-1 autocorrelation check on delta series
    if len(eligible) >= 4:
        acf1 = float(pd.Series(eligible).autocorr(lag=1))
        checks.append({
            "check": "RC6", "description": "Lag-1 autocorrelation of Δ(d)",
            "acf1": acf1, "note": "Informs block size choice for bootstrap."
        })
    else:
        checks.append({"check": "RC6", "description": "Lag-1 autocorrelation", "n": len(eligible), "note": "insufficient"})

    # 7. Variance ratio stability: first-half vs second-half std
    if len(eligible) >= 6:
        h1 = eligible[:len(eligible)//2]
        h2 = eligible[len(eligible)//2:]
        checks.append({
            "check": "RC7", "description": "Variance stability (first vs second half)",
            "std_first_half":  float(h1.std(ddof=1)),
            "std_second_half": float(h2.std(ddof=1)),
            "n_first": len(h1), "n_second": len(h2),
        })
    else:
        checks.append({"check": "RC7", "description": "Variance stability", "n": len(eligible), "note": "insufficient"})

    return checks


# ── Q2 Exploratory: Model MAE vs M0 on common Test support ───────────────────

def q2_model_comparison() -> pd.DataFrame:
    """
    Q2 exploratory table: MAE/RMSE for each model on common Test-day support.
    Strictly exploratory — no superiority claims.
    """
    rows = run_query("""
        WITH test_support AS (
          SELECT outcome_id, actual_intensity, forecast_intensity
            FROM outcomes
           WHERE outcome_status = 'CAPTURED'
             AND actual_intensity IS NOT NULL
             AND partition_label = 'TEST'
             AND forecast_intensity IS NOT NULL
             AND forecast_captured_utc <= TRUNC(slot_start_utc) - 8/24
        ),
        scored AS (
          SELECT 'M0' AS model_id, outcome_id, actual_intensity,
                 forecast_intensity AS predicted_intensity,
                 forecast_intensity AS m0_prediction
            FROM test_support
          UNION ALL
          SELECT sd.model_id, ts.outcome_id, ts.actual_intensity,
                 sd.predicted_intensity, ts.forecast_intensity AS m0_prediction
            FROM saved_decisions sd
            JOIN test_support ts ON ts.outcome_id = sd.outcome_id
           WHERE sd.model_id <> 'M0'
        )
        SELECT model_id,
               COUNT(*) AS n,
               ROUND(AVG(ABS(predicted_intensity - actual_intensity)),4) AS mae,
               ROUND(SQRT(AVG(POWER(predicted_intensity - actual_intensity,2))),4) AS rmse,
               ROUND(AVG(ABS(m0_prediction - actual_intensity)),4) AS m0_mae,
               ROUND(SQRT(AVG(POWER(m0_prediction - actual_intensity,2))),4) AS m0_rmse
          FROM scored
         GROUP BY model_id
         ORDER BY mae
    """)
    return pd.DataFrame(rows)


# ── Q3 Exploratory: Emissions saving S(d) ────────────────────────────────────

def q3_emissions_saving() -> pd.DataFrame:
    """
    Q3 exploratory: daily emissions saving S(d) = (CI_overnight - CI_morning) × 3 / 1000
    for Test days only. Strictly exploratory.
    """
    rows = run_query("""
        SELECT
          day_number,
          TRUNC(slot_start_utc,'DD') AS calendar_date,
          ROUND(AVG(CASE WHEN hh_index BETWEEN 0 AND 11  AND outcome_status='CAPTURED'
                         THEN actual_intensity END),2)   AS ci_overnight,
          ROUND(AVG(CASE WHEN hh_index BETWEEN 18 AND 23 AND outcome_status='CAPTURED'
                         THEN actual_intensity END),2)   AS ci_morning,
          COUNT(CASE WHEN hh_index BETWEEN 0  AND 11  AND outcome_status='CAPTURED' THEN 1 END) AS overnight_n,
          COUNT(CASE WHEN hh_index BETWEEN 18 AND 23  AND outcome_status='CAPTURED' THEN 1 END) AS morning_n
        FROM outcomes
        WHERE partition_label = 'TEST'
        GROUP BY day_number, TRUNC(slot_start_utc,'DD')
        ORDER BY day_number
    """)
    df = pd.DataFrame(rows)
    if not df.empty:
        df["ci_overnight"] = pd.to_numeric(df["ci_overnight"], errors="coerce")
        df["ci_morning"]   = pd.to_numeric(df["ci_morning"],   errors="coerce")
        df["saving_kg_co2"] = (df["ci_overnight"] - df["ci_morning"]) * 3.0 / 1000
    return df


# ── Coverage & Loss Summary (Query 7 wrapper) ─────────────────────────────────

def coverage_summary() -> pd.DataFrame:
    rows = run_query("""
        SELECT partition_label,
               COUNT(*) AS total,
               SUM(CASE WHEN outcome_status='CAPTURED' THEN 1 ELSE 0 END) AS captured,
               SUM(CASE WHEN is_startup_loss=1         THEN 1 ELSE 0 END) AS startup_loss,
               SUM(CASE WHEN outcome_status='OUTCOME_UNAVAILABLE' THEN 1 ELSE 0 END) AS unavail,
               SUM(CASE WHEN outcome_status='PENDING_AT_ADMIN_CUTOFF' THEN 1 ELSE 0 END) AS pending_cutoff,
               SUM(CASE WHEN outcome_status='PENDING'  THEN 1 ELSE 0 END) AS still_pending
        FROM outcomes
        WHERE partition_label IN ('TRAIN','VAL','TEST')
        GROUP BY partition_label
        ORDER BY partition_label
    """)
    return pd.DataFrame(rows)


# ── 5 Required EDA Figures ────────────────────────────────────────────────────

def generate_all_figures() -> list[str]:
    """
    Generate and save all 5 required figures.
    Returns list of saved file paths.
    """
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.dates as mdates
    except ImportError:
        log.error("matplotlib not installed — skipping figure generation.")
        return []

    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    saved_paths = []

    # ── Figure 1: Time-series of daily mean actual CI ─────────────────────────
    rows = run_query("""
        SELECT TRUNC(slot_start_utc,'DD') AS day_dt,
               AVG(actual_intensity) AS mean_ci,
               AVG(forecast_intensity) AS mean_fc
          FROM outcomes
         WHERE outcome_status = 'CAPTURED'
         GROUP BY TRUNC(slot_start_utc,'DD')
         ORDER BY TRUNC(slot_start_utc,'DD')
    """)
    if rows:
        df1 = pd.DataFrame(rows)
        df1["day_dt"] = pd.to_datetime(df1["day_dt"])
        fig, ax = plt.subplots(figsize=(12, 4))
        ax.plot(df1["day_dt"], df1["mean_ci"], label="Actual", lw=2)
        ax.plot(df1["day_dt"], df1["mean_fc"], label="Forecast", lw=1.5, linestyle="--", alpha=0.8)
        ax.set_title("Fig 1: Daily Mean Carbon Intensity (Actual vs Forecast)")
        ax.set_xlabel("Date (UTC)")
        ax.set_ylabel("gCO₂/kWh")
        ax.legend()
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
        fig.autofmt_xdate()
        fig.text(0.5, -0.05, CC_ATTR, ha="center", fontsize=7, style="italic")
        path1 = FIGURES_DIR / "fig1_daily_mean_ci.png"
        fig.savefig(path1, bbox_inches="tight", dpi=150)
        plt.close(fig)
        saved_paths.append(str(path1))

    # ── Figure 2: Diurnal contrast Δ(d) series with bootstrap CI ────────────
    df_delta = compute_delta_series()
    q1_res   = q1_inference(df_delta) if not df_delta.empty else {}
    if not df_delta.empty and df_delta["delta_d"].notna().any():
        fig, ax = plt.subplots(figsize=(12, 4))
        df_e = df_delta[df_delta["coverage_met"] & df_delta["delta_d"].notna()]
        ax.bar(df_e["day_number"], df_e["delta_d"], color="#1f77b4", alpha=0.7, label="Δ(d)")
        ax.axhline(0, color="black", lw=0.8, linestyle="--")
        if q1_res.get("hac_ci_lo") is not None:
            ax.axhline(q1_res["mean_delta"], color="red", lw=1.5, label=f"Mean={q1_res['mean_delta']:.1f}")
            ax.axhspan(q1_res["hac_ci_lo"], q1_res["hac_ci_hi"],
                       alpha=0.15, color="red", label="HAC 95% CI")
        ax.set_title("Fig 2: Signed Diurnal Contrast Δ(d) = Morning − Overnight CI (gCO₂/kWh)")
        ax.set_xlabel("Day Number")
        ax.set_ylabel("Δ(d) gCO₂/kWh")
        ax.legend()
        fig.text(0.5, -0.05, CC_ATTR, ha="center", fontsize=7, style="italic")
        path2 = FIGURES_DIR / "fig2_diurnal_contrast.png"
        fig.savefig(path2, bbox_inches="tight", dpi=150)
        plt.close(fig)
        saved_paths.append(str(path2))

    # ── Figure 3: Heatmap of mean CI by (day_number, hh_index) ───────────────
    rows3 = run_query("""
        SELECT day_number, hh_index, AVG(actual_intensity) AS mean_ci
          FROM outcomes
         WHERE outcome_status = 'CAPTURED'
         GROUP BY day_number, hh_index
         ORDER BY day_number, hh_index
    """)
    if rows3:
        df3 = pd.DataFrame(rows3)
        pivot3 = df3.pivot(index="hh_index", columns="day_number", values="mean_ci")
        fig, ax = plt.subplots(figsize=(14, 8))
        im = ax.imshow(pivot3.values, aspect="auto", origin="lower",
                       cmap="RdYlGn_r", interpolation="nearest")
        plt.colorbar(im, ax=ax, label="gCO₂/kWh")
        ax.set_yticks(range(0, 48, 4))
        ax.set_yticklabels([f"{h//2:02d}:{(h%2)*30:02d}" for h in range(0, 48, 4)])
        x_positions = np.arange(len(pivot3.columns))
        tick_positions = x_positions[::max(1, len(x_positions) // 10)]
        ax.set_xticks(tick_positions)
        ax.set_xticklabels([str(int(pivot3.columns[i])) for i in tick_positions])
        ax.set_xlabel("Day Number")
        ax.set_ylabel("Half-hour (UTC)")
        ax.set_title("Fig 3: Mean Carbon Intensity Heatmap (Day × Half-hour)")
        fig.text(0.5, -0.02, CC_ATTR, ha="center", fontsize=7, style="italic")
        path3 = FIGURES_DIR / "fig3_heatmap.png"
        fig.savefig(path3, bbox_inches="tight", dpi=150)
        plt.close(fig)
        saved_paths.append(str(path3))

    # ── Figure 4: Model prediction vs actual (Test phase) ────────────────────
    rows4 = run_query("""
        SELECT sd.slot_start_utc, sd.model_id, sd.predicted_intensity,
               o.actual_intensity
          FROM saved_decisions sd
          JOIN outcomes o ON o.outcome_id = sd.outcome_id
         WHERE o.outcome_status = 'CAPTURED'
         ORDER BY sd.slot_start_utc
    """)
    if rows4:
        df4 = pd.DataFrame(rows4)
        df4["slot_start_utc"] = pd.to_datetime(df4["slot_start_utc"])
        fig, ax = plt.subplots(figsize=(12, 4))
        ax.plot(df4["slot_start_utc"], df4["actual_intensity"],
                label="Actual", lw=2, color="black")
        for mid, grp in df4.groupby("model_id"):
            ax.plot(grp["slot_start_utc"], grp["predicted_intensity"],
                    label=mid, alpha=0.7, linestyle="--")
        ax.set_title("Fig 4: Model Predictions vs Actual CI (Test Phase)")
        ax.set_xlabel("Date (UTC)")
        ax.set_ylabel("gCO₂/kWh")
        ax.legend(fontsize=8)
        fig.text(0.5, -0.05, CC_ATTR, ha="center", fontsize=7, style="italic")
        path4 = FIGURES_DIR / "fig4_model_vs_actual.png"
        fig.savefig(path4, bbox_inches="tight", dpi=150)
        plt.close(fig)
        saved_paths.append(str(path4))
    else:
        # Keep the five-figure report complete without inventing unrecorded
        # forecasts. This makes the missing decision evidence explicit.
        fig, ax = plt.subplots(figsize=(10, 4))
        ax.axis("off")
        ax.set_title("Fig 4: Model Predictions vs Actual CI (Test Phase)")
        ax.text(0.5, 0.58, "No saved decision records were available",
                ha="center", va="center", fontsize=15, weight="bold",
                transform=ax.transAxes)
        ax.text(0.5, 0.42,
                "A test-period model-versus-actual comparison cannot be calculated.",
                ha="center", va="center", fontsize=11, transform=ax.transAxes)
        fig.text(0.5, 0.04, CC_ATTR, ha="center", fontsize=7, style="italic")
        path4 = FIGURES_DIR / "fig4_model_vs_actual.png"
        fig.savefig(path4, bbox_inches="tight", dpi=150)
        plt.close(fig)
        saved_paths.append(str(path4))

    # ── Figure 5: Coverage & Loss bar chart (720 assignable slots) ────────────
    df_cov = coverage_summary()
    if not df_cov.empty:
        fig, ax = plt.subplots(figsize=(8, 5))
        x = np.arange(len(df_cov))
        w = 0.15
        bars = ["captured", "startup_loss", "unavail", "pending_cutoff", "still_pending"]
        colors = ["#2ca02c", "#d62728", "#ff7f0e", "#9467bd", "#8c564b"]
        labels = ["Captured", "Startup Loss", "Unavailable", "Pending@Cutoff", "Pending"]
        for i, (col, color, label) in enumerate(zip(bars, colors, labels)):
            vals = [int(row.get(col, 0) or 0) for _, row in df_cov.iterrows()]
            ax.bar(x + i * w, vals, w, label=label, color=color, alpha=0.85)
        ax.set_xticks(x + w * 2)
        ax.set_xticklabels(df_cov["partition_label"].tolist())
        total_slots = int(df_cov["total"].sum())
        ax.set_title(
            f"Fig 5: Coverage & Loss by TRAIN/VAL/TEST (n={total_slots}; BUFFER excluded)"
        )
        ax.set_ylabel("Slot Count")
        ax.legend(fontsize=8)
        fig.text(0.5, -0.05, CC_ATTR, ha="center", fontsize=7, style="italic")
        path5 = FIGURES_DIR / "fig5_coverage_loss.png"
        fig.savefig(path5, bbox_inches="tight", dpi=150)
        plt.close(fig)
        saved_paths.append(str(path5))

    log.info("Generated %d figures in %s.", len(saved_paths), FIGURES_DIR)
    return saved_paths


# ── Full analysis runner ──────────────────────────────────────────────────────

def run_full_analysis() -> dict:
    """Execute all analysis components and return a summary dict."""
    df_delta = compute_delta_series()
    q1_res   = q1_inference(df_delta) if not df_delta.empty else {}
    checks   = _robustness_checks(df_delta, q1_res) if not df_delta.empty else []
    q2_df    = q2_model_comparison()
    q3_df    = q3_emissions_saving()
    cov_df   = coverage_summary()
    figures  = generate_all_figures()

    return {
        "q1": q1_res,
        "robustness_checks": checks,
        "q2_model_comparison": q2_df.to_dict(orient="records"),
        "q3_emissions": q3_df.to_dict(orient="records"),
        "coverage": cov_df.to_dict(orient="records"),
        "figures": figures,
        "attribution": CC_ATTR,
    }
