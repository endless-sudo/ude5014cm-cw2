from __future__ import annotations

import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.db import run_query  # noqa: E402

STAMP = datetime.now(timezone.utc).strftime("%Y%m%d")
OUT = ROOT / "data"
OUT.mkdir(exist_ok=True)

EXPORTS = {
    "outcomes": (
        "outcomes_snapshot",
        """SELECT outcome_id, slot_start_utc, slot_end_utc, day_number, hh_index,
                  partition_label, outcome_status, forecast_intensity, forecast_index,
                  forecast_captured_utc, first_poll_id, actual_intensity, actual_index,
                  first_captured_actual, first_captured_at_utc, cutoff_7d_utc, actual_day7,
                  day7_captured_at_utc, day7_poll_id, is_startup_loss, loss_cause
             FROM outcomes ORDER BY slot_start_utc""",
    ),
    "polls": (
        "polls_snapshot",
        """SELECT poll_id, poll_type, target_date_utc, received_at_utc, http_status,
                  payload_sha256, payload_bytes, valid_flag, quarantine_reason
             FROM snapshot_polls ORDER BY poll_id""",
    ),
    "model_fit_manifest": (
        "model_fit_manifest_snapshot",
        """SELECT run_label, model_id, outcome_id, fitted_at_utc, max_feature_src_utc
             FROM model_fit_manifest ORDER BY run_label, model_id, outcome_id""",
    ),
}

for key, (stem, query) in EXPORTS.items():
    rows = run_query(query)
    path = OUT / f"{stem}_{STAMP}.csv"
    fields = list(rows[0].keys()) if rows else []
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        if fields:
            writer.writeheader()
            writer.writerows(rows)
    print(f"{path.relative_to(ROOT)}: {len(rows)} rows")

print("Excluded: raw quarantine bodies, local credentials, and scheduler logs.")
print("Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0.")
