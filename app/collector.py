"""
app/collector.py — Carbon Intensity API client & scheduler jobs
UDE5014CM CW2 | Protocol v4 | Commit 604c45a

Jobs:
  SNAPSHOT_POLL  — fetch 24h forecast for target date, store to snapshot_polls & outcomes
  OUTCOME_SWEEP  — for every PENDING slot whose slot_end_utc has passed, fetch actual
  DAY7_CHECK     — capture actual_day7 within [cutoff_7d, cutoff_7d + 30 min]
  DECISION_JOB   — called before 17:00 GMT on each Test day to persist saved_decisions
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Any

import requests
from dotenv import load_dotenv

from app.db import execute_dml, executemany_dml, run_query, get_connection, get_cursor

load_dotenv()

log = logging.getLogger(__name__)

API_BASE = os.getenv("CI_API_BASE", "https://api.carbonintensity.org.uk")
HEADERS  = {"Accept": "application/json"}

# Protocol anchors (UTC)
COLLECTION_START = datetime(2026, 11, 18,  4, 48,  0, tzinfo=timezone.utc)
CALENDAR_START   = datetime(2026, 11, 18,  0,  0,  0, tzinfo=timezone.utc)
CALENDAR_END     = datetime(2026, 12, 10, 23, 30,  0, tzinfo=timezone.utc)
ADMIN_CUTOFF     = datetime(2026, 12, 11, 18,  0,  0, tzinfo=timezone.utc)
FREEZE_UTC       = datetime(2026, 12,  4, 12,  0,  0, tzinfo=timezone.utc)

# 16:00 / 17:00 cutoff rule: for day D, eligible data received_at_utc <= D 16:00
CUTOFF_16H = timedelta(hours=16)
CUTOFF_17H = timedelta(hours=17)


# ── Utility helpers ──────────────────────────────────────────────────────────

def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _api_get(url: str, timeout: int = 15) -> tuple[int, bytes, dict | None]:
    """HTTP GET to Carbon Intensity API. Returns (status, body_bytes, parsed_json | None)."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        body = resp.content
        try:
            payload = resp.json()
        except Exception:
            payload = None
        return resp.status_code, body, payload
    except requests.RequestException as exc:
        log.error("API request failed: %s — %s", url, exc)
        return 0, b"", None


def _validate_forecast_payload(payload: dict | None) -> tuple[bool, str]:
    """Validate a /intensity/DATE/fw24h style response."""
    if payload is None:
        return False, "null payload"
    if "data" not in payload:
        return False, "missing 'data' key"
    data = payload["data"]
    if not isinstance(data, list) or len(data) == 0:
        return False, "data list empty"
    for item in data:
        if "from" not in item or "to" not in item or "intensity" not in item:
            return False, "missing from/to/intensity"
        inten = item["intensity"]
        if "forecast" not in inten:
            return False, "missing intensity.forecast"
    return True, "ok"


def _validate_actual_payload(payload: dict | None) -> tuple[bool, str]:
    """Validate a /intensity/DATE/DATE2 (actual) response."""
    if payload is None:
        return False, "null payload"
    if "data" not in payload:
        return False, "missing 'data' key"
    return True, "ok"


def _record_poll(
    poll_type: str,
    target_date: datetime,
    received_at: datetime,
    url: str,
    http_status: int,
    body: bytes,
    valid_flag: int = 1,
    quarantine_reason: str | None = None,
) -> int:
    """Insert a snapshot_polls row and return the new poll_id."""
    sha = _sha256(body)
    sql = """
        INSERT INTO snapshot_polls
          (poll_type, target_date_utc, received_at_utc, url,
           http_status, payload_sha256, payload_bytes,
           valid_flag, quarantine_reason)
        VALUES
          (:poll_type, :target_date_utc, :received_at_utc, :url,
           :http_status, :payload_sha256, :payload_bytes,
           :valid_flag, :quarantine_reason)
        RETURNING poll_id INTO :poll_id
    """
    with get_connection() as conn:
        with get_cursor(conn) as cur:
            out_id = cur.var(int)
            cur.execute(sql, {
                "poll_type":         poll_type,
                "target_date_utc":   target_date.replace(tzinfo=None),
                "received_at_utc":   received_at.replace(tzinfo=None),
                "url":               url,
                "http_status":       http_status,
                "payload_sha256":    sha,
                "payload_bytes":     len(body),
                "valid_flag":        valid_flag,
                "quarantine_reason": quarantine_reason,
                "poll_id":           out_id,
            })
            conn.commit()
            return int(out_id.getvalue()[0])


def _quarantine(poll_id: int, reason: str, body: bytes) -> None:
    """Insert to quarantine_payloads for failed-validation payloads."""
    sql = """
        INSERT INTO quarantine_payloads (poll_id, failure_reason, raw_body)
        VALUES (:poll_id, :reason, :body)
    """
    execute_dml(sql, {"poll_id": poll_id, "reason": reason[:500],
                      "body": body.decode("utf-8", errors="replace")})
    log.warning("Quarantined poll_id=%s: %s", poll_id, reason)


def _log_event(event_type: str, details: str, poll_id: int | None = None) -> None:
    sql = """INSERT INTO collection_log (event_type, event_utc, details, poll_id)
             VALUES (:et, SYSTIMESTAMP, :det, :pid)"""
    try:
        execute_dml(sql, {"et": event_type[:50], "det": details[:4000],
                          "pid": poll_id})
    except Exception as exc:
        log.error("collection_log insert failed: %s", exc)


# ── Calendar seeding ──────────────────────────────────────────────────────────

def seed_calendar() -> int:
    """
    Seed the 1,104-slot outcomes calendar if not already seeded.
    Marks startup-loss slots (all 48 slots for 2026-11-18, plus any elapsed
    before COLLECTION_START on 2026-11-18) per protocol rule.
    Returns count of rows inserted.
    """
    # Check if already seeded
    existing = run_query(
        "SELECT COUNT(*) AS cnt FROM outcomes "
        "WHERE slot_start_utc = TIMESTAMP '2026-11-18 00:00:00'"
    )
    if existing and existing[0]["cnt"] > 0:
        log.info("Calendar already seeded — skipping.")
        return 0

    rows: list[dict] = []
    slot = CALENDAR_START

    while slot <= CALENDAR_END:
        slot_end = slot + timedelta(minutes=30)
        day_number = (slot.date() - CALENDAR_START.date()).days + 1
        hh_index   = slot.hour * 2 + slot.minute // 30

        # Partition assignment per protocol
        # Train: 18 Nov (day1) 00:00 → 30 Nov (day13) 23:30 (days 1–13 → 624 slots)
        # Val:   1 Dec (day14) 00:00 → 3 Dec  (day16) 23:30 (days 14–16 → 144 slots)
        # Test:  5 Dec (day18) 00:00 → 10 Dec (day23) 23:30 (days 18–23 → 288 slots)
        # Buffer: 4 Dec (day17) — 48 slots (between val and test, freeze day)
        d = slot.date()
        from datetime import date
        if d <= date(2026, 11, 30):
            partition = "TRAIN"
        elif d <= date(2026, 12, 3):
            partition = "VAL"
        elif d == date(2026, 12, 4):
            partition = "BUFFER"
        else:
            partition = "TEST"

        # Startup loss: ALL 48 slots on 2026-11-18 (day 1)
        # because the Day+1 forecast snapshot for 18 Nov required a
        # 2026-11-17 16:00 UTC snapshot which pre-dates approval receipt.
        is_loss = 0
        loss_cause: str | None = None
        if slot.date() == CALENDAR_START.date():
            is_loss = 1
            loss_cause = "STARTUP"
        elif slot < COLLECTION_START and slot.date() == COLLECTION_START.date():
            # Any elapsed slots before 04:48 on 18 Nov (hh_index 0-9 = 00:00-04:30)
            is_loss = 1
            loss_cause = "STARTUP"

        rows.append({
            "slot_start_utc":  slot.replace(tzinfo=None),
            "slot_end_utc":    slot_end.replace(tzinfo=None),
            "day_number":      day_number,
            "hh_index":        hh_index,
            "partition_label": partition,
            "outcome_status":  "STARTUP_LOSS" if is_loss else "PENDING",
            "is_startup_loss": is_loss,
            "loss_cause":      loss_cause,
        })
        slot += timedelta(minutes=30)

    sql = """
        INSERT INTO outcomes
          (slot_start_utc, slot_end_utc, day_number, hh_index,
           partition_label, outcome_status, is_startup_loss, loss_cause)
        VALUES
          (:slot_start_utc, :slot_end_utc, :day_number, :hh_index,
           :partition_label, :outcome_status, :is_startup_loss, :loss_cause)
    """
    with get_connection() as conn:
        with get_cursor(conn) as cur:
            cur.executemany(sql, rows)
        conn.commit()

    inserted = len(rows)
    log.info("Seeded %d outcome slots (startup losses flagged).", inserted)
    _log_event("CALENDAR_SEEDED", f"Seeded {inserted} slots. "
               f"All 48 slots on 2026-11-18 marked STARTUP_LOSS.")
    return inserted


def log_approval_receipt() -> None:
    """Log the protocol approval receipt timestamp to collection_log."""
    _log_event(
        "APPROVAL_RECEIPT",
        "Protocol v4 approved by Sanjar Bekov at 2026-11-18 04:48:00 UTC "
        "(commit 604c45a). Assessed collection start recorded."
    )
    log.info("Approval receipt logged.")


# ── SNAPSHOT_POLL job ─────────────────────────────────────────────────────────

def run_snapshot_poll(target_date: datetime | None = None) -> int | None:
    """
    Fetch the 24h-forward forecast for `target_date` (default: today UTC).
    Stores to snapshot_polls and updates outcomes rows with forecast_intensity.
    Returns poll_id or None on failure.
    """
    now = _now_utc()
    if target_date is None:
        target_date = now.replace(hour=0, minute=0, second=0, microsecond=0)

    date_str = target_date.strftime("%Y-%m-%dT%H:%MZ")
    url = f"{API_BASE}/intensity/{date_str}/fw24h"
    log.info("SNAPSHOT_POLL: %s", url)

    status, body, payload = _api_get(url)
    received_at = _now_utc()

    valid, reason = _validate_forecast_payload(payload)
    poll_id = _record_poll(
        "SNAPSHOT_POLL", target_date, received_at, url, status, body,
        valid_flag=1 if valid else 0,
        quarantine_reason=None if valid else reason,
    )

    if not valid:
        _quarantine(poll_id, reason, body)
        _log_event("SNAPSHOT_POLL_QUARANTINED", reason, poll_id)
        return None

    # Update outcomes with forecast_intensity where slot is PENDING or missing forecast
    items = payload["data"]  # type: ignore[index]
    updates: list[dict] = []
    for item in items:
        # API format: "from": "2026-11-18T00:00Z"
        try:
            from_dt = datetime.fromisoformat(
                item["from"].replace("Z", "+00:00")
            ).replace(tzinfo=None)
        except Exception:
            continue
        inten = item.get("intensity", {})
        forecast_val = inten.get("forecast")
        forecast_idx = inten.get("index", "")
        if forecast_val is None:
            continue
        updates.append({
            "forecast_intensity":   float(forecast_val),
            "forecast_index":       forecast_idx,
            "forecast_captured_utc": received_at.replace(tzinfo=None),
            "poll_id":              poll_id,
            "slot_start_utc":       from_dt,
        })

    if updates:
        sql = """
            UPDATE outcomes
               SET forecast_intensity    = :forecast_intensity,
                   forecast_index        = :forecast_index,
                   forecast_captured_utc = :forecast_captured_utc,
                   first_poll_id         = COALESCE(first_poll_id, :poll_id)
             WHERE slot_start_utc = :slot_start_utc
               AND outcome_status IN ('PENDING')
               AND forecast_intensity IS NULL
        """
        with get_connection() as conn:
            with get_cursor(conn) as cur:
                cur.executemany(sql, updates)
            conn.commit()
        log.info("SNAPSHOT_POLL: updated %d forecast rows (poll_id=%d).",
                 len(updates), poll_id)

    _log_event("SNAPSHOT_POLL_OK", f"{len(updates)} forecasts stored", poll_id)
    return poll_id


# ── OUTCOME_SWEEP job ─────────────────────────────────────────────────────────

def run_outcome_sweep() -> int:
    """
    For every PENDING outcome whose slot_end_utc has elapsed,
    call the actual carbon intensity endpoint and MERGE result.
    Enforces received_at_utc <= 2026-12-11 18:00 (admin cutoff).
    Returns count of slots captured.
    """
    now = _now_utc()
    if now > ADMIN_CUTOFF:
        log.info("OUTCOME_SWEEP: past admin cutoff — skipping.")
        return 0

    # Find all PENDING slots with slot_end_utc <= now
    pending = run_query("""
        SELECT outcome_id, slot_start_utc, slot_end_utc
          FROM outcomes
         WHERE outcome_status = 'PENDING'
           AND slot_end_utc  <= :now
         ORDER BY slot_start_utc
    """, {"now": now.replace(tzinfo=None)})

    if not pending:
        log.info("OUTCOME_SWEEP: no PENDING slots to sweep.")
        return 0

    captured = 0
    for row in pending:
        slot_start: datetime = row["slot_start_utc"].replace(tzinfo=timezone.utc) if hasattr(row["slot_start_utc"], "replace") else row["slot_start_utc"]
        slot_end:   datetime = row["slot_end_utc"].replace(tzinfo=timezone.utc)   if hasattr(row["slot_end_utc"],   "replace") else row["slot_end_utc"]

        # Build actual intensity URL for this half-hour slot
        from_str = slot_start.strftime("%Y-%m-%dT%H:%MZ")
        to_str   = slot_end.strftime("%Y-%m-%dT%H:%MZ")
        url = f"{API_BASE}/intensity/{from_str}/{to_str}"

        status, body, payload = _api_get(url)
        received_at = _now_utc()

        valid, reason = _validate_actual_payload(payload)
        poll_id = _record_poll(
            "OUTCOME_SWEEP", slot_start, received_at, url, status, body,
            valid_flag=1 if valid else 0,
            quarantine_reason=None if valid else reason,
        )

        if not valid:
            _quarantine(poll_id, reason, body)
            execute_dml(
                "UPDATE outcomes SET outcome_status='API_ERROR', "
                "loss_cause='API_ERROR' WHERE outcome_id=:oid",
                {"oid": row["outcome_id"]}
            )
            continue

        # Extract actual intensity from payload
        data_items = payload.get("data", [])  # type: ignore[union-attr]
        if not data_items:
            continue
        inten = data_items[0].get("intensity", {})
        actual_val = inten.get("actual") or inten.get("forecast")
        actual_idx = inten.get("index", "")
        if actual_val is None:
            continue

        # MERGE (Query 2 pattern) — implemented as UPDATE to avoid Oracle MERGE bind issues
        execute_dml("""
            UPDATE outcomes
               SET actual_intensity      = :actual_intensity,
                   actual_index          = :actual_index,
                   first_captured_actual = :actual_intensity,
                   first_captured_at_utc = :received_at_utc,
                   first_poll_id         = COALESCE(first_poll_id, :poll_id),
                   outcome_status        = 'CAPTURED'
             WHERE slot_start_utc = :slot_start_utc
               AND outcome_status = 'PENDING'
        """, {
            "actual_intensity": float(actual_val),
            "actual_index":     actual_idx,
            "received_at_utc":  received_at.replace(tzinfo=None),
            "poll_id":          poll_id,
            "slot_start_utc":   slot_start.replace(tzinfo=None),
        })
        captured += 1
        log.debug("OUTCOME_SWEEP: captured slot %s = %.1f gCO2/kWh",
                  slot_start.isoformat(), actual_val)

    log.info("OUTCOME_SWEEP: captured %d / %d slots.", captured, len(pending))
    _log_event("OUTCOME_SWEEP_OK", f"Captured {captured}/{len(pending)}")
    return captured


# ── DAY7_CHECK job ────────────────────────────────────────────────────────────

def run_day7_check() -> int:
    """
    For the pre-cutoff cohort (slot_start < 2026-12-04 18:00),
    capture actual_day7 within [cutoff_7d_utc, cutoff_7d_utc + 30 min],
    capped at 2026-12-11 18:00 UTC.
    Returns count of day7 checks performed.
    """
    now = _now_utc()
    # Only run if admin cutoff not yet reached
    if now > ADMIN_CUTOFF:
        log.info("DAY7_CHECK: past admin cutoff — skipping.")
        return 0

    # Identify slots needing day7 capture:
    # slot is CAPTURED, actual_day7 is NULL, cutoff_7d_utc <= now <= cutoff_7d_utc + 30 min
    # cutoff_7d_utc = slot_start_utc + 7 days
    rows = run_query("""
        SELECT outcome_id, slot_start_utc,
               slot_start_utc + INTERVAL '7' DAY AS cutoff_7d_utc
          FROM outcomes
         WHERE outcome_status   = 'CAPTURED'
           AND actual_day7      IS NULL
           AND slot_start_utc   < TIMESTAMP '2026-12-04 18:00:00'
           AND partition_label IN ('TRAIN','VAL','TEST')
           AND (slot_start_utc + INTERVAL '7' DAY) <= :now
           AND (slot_start_utc + INTERVAL '7' DAY + INTERVAL '30' MINUTE) >= :now
           AND (slot_start_utc + INTERVAL '7' DAY) <= TIMESTAMP '2026-12-11 18:00:00'
         ORDER BY slot_start_utc
    """, {"now": now.replace(tzinfo=None)})

    if not rows:
        return 0

    checked = 0
    for row in rows:
        slot_start = row["slot_start_utc"]
        cutoff_7d  = row["cutoff_7d_utc"]
        # The 7d actual is at the same hh as the original slot, 7 days later
        from_dt = slot_start if hasattr(slot_start, "strftime") else slot_start
        # Ensure tz-aware
        if hasattr(from_dt, "tzinfo") and from_dt.tzinfo is None:
            from_dt = from_dt.replace(tzinfo=timezone.utc)
        to_dt = from_dt + timedelta(minutes=30)

        from_str = from_dt.strftime("%Y-%m-%dT%H:%MZ")
        to_str   = to_dt.strftime("%Y-%m-%dT%H:%MZ")
        url = f"{API_BASE}/intensity/{from_str}/{to_str}"

        status, body, payload = _api_get(url)
        received_at = _now_utc()

        valid, reason = _validate_actual_payload(payload)
        poll_id = _record_poll(
            "DAY7_CHECK", from_dt, received_at, url, status, body,
            valid_flag=1 if valid else 0,
            quarantine_reason=None if valid else reason,
        )
        if not valid:
            _quarantine(poll_id, reason, body)
            continue

        data_items = payload.get("data", [])  # type: ignore[union-attr]
        if not data_items:
            continue
        inten = data_items[0].get("intensity", {})
        actual7 = inten.get("actual") or inten.get("forecast")
        if actual7 is None:
            continue

        execute_dml("""
            UPDATE outcomes
               SET actual_day7         = :actual7,
                   day7_captured_at_utc = :received_at,
                   day7_poll_id         = :poll_id,
                   cutoff_7d_utc        = :cutoff_7d
             WHERE outcome_id = :oid
        """, {
            "actual7":    float(actual7),
            "received_at": received_at.replace(tzinfo=None),
            "poll_id":    poll_id,
            "cutoff_7d":  (cutoff_7d if hasattr(cutoff_7d, "replace") and cutoff_7d.tzinfo is None
                           else (cutoff_7d.replace(tzinfo=None) if hasattr(cutoff_7d, "replace") else cutoff_7d)),
            "oid":        row["outcome_id"],
        })
        checked += 1

    if checked:
        log.info("DAY7_CHECK: captured %d day-7 actuals.", checked)
        _log_event("DAY7_CHECK_OK", f"Captured {checked} day-7 actuals.")
    return checked


# ── Admin cutoff classification ───────────────────────────────────────────────

def run_admin_cutoff_classification() -> None:
    """
    At 2026-12-11 18:00 UTC: classify remaining PENDING slots (Query 3).
    Safe to call; guard clause prevents premature execution.
    """
    if _now_utc() < ADMIN_CUTOFF:
        log.info("Admin cutoff not yet reached — skipping classification.")
        return

    r1 = execute_dml("""
        UPDATE outcomes SET outcome_status = 'OUTCOME_UNAVAILABLE'
         WHERE outcome_status = 'PENDING'
           AND slot_end_utc  <= TIMESTAMP '2026-12-04 18:00:00'
    """)
    r2 = execute_dml("""
        UPDATE outcomes SET outcome_status = 'PENDING_AT_ADMIN_CUTOFF'
         WHERE outcome_status = 'PENDING'
           AND slot_end_utc  >  TIMESTAMP '2026-12-04 18:00:00'
    """)
    log.info("Admin cutoff: %d OUTCOME_UNAVAILABLE, %d PENDING_AT_ADMIN_CUTOFF", r1, r2)
    _log_event("ADMIN_CUTOFF", f"Classified {r1} OUTCOME_UNAVAILABLE, {r2} PENDING_AT_ADMIN_CUTOFF.")


# ── Combined poll cycle (called every 30 min by scheduler) ───────────────────

def run_poll_cycle() -> None:
    """
    Main entry point for the 30-minute recurring job.
    Runs: snapshot_poll (for tomorrow) → outcome_sweep → day7_check
    """
    now = _now_utc()
    log.info("=== POLL CYCLE START %s ===", now.isoformat())

    # 1. Snapshot poll — target tomorrow (D+1) for forward forecast
    tomorrow = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    run_snapshot_poll(tomorrow)

    # 2. Outcome sweep
    run_outcome_sweep()

    # 3. Day-7 check
    run_day7_check()

    log.info("=== POLL CYCLE END %s ===", now.isoformat())
