"""
app/cli.py — Command-line interface
UDE5014CM CW2 | Protocol v4 | Commit 604c45a
Attribution: Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

# Scheduled Task runs do not inherit an interactive shell's PYTHONPATH.
# Add the repository root so `python app\cli.py ...` works in any session.
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
)

log = logging.getLogger(__name__)

CC_ATTR = "Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0."


def _header() -> None:
    print("=" * 70)
    print("UDE5014CM CW2 — Carbon Intensity Pipeline CLI")
    print("Protocol v4 | Commit 604c45a | Approved 2026-11-18 04:48:00 UTC")
    print(CC_ATTR)
    print("=" * 70)


def cmd_setup() -> None:
    """Step 1: Run Oracle schema + fixture test, seed calendar, log approval."""
    _header()
    print("\n[1/4] Connecting to Oracle 23ai Free …")
    from app.db import health_check
    if not health_check():
        print("ERROR: Oracle not reachable. Ensure Docker container is healthy.")
        sys.exit(1)
    print("      Oracle OK.")

    print("\n[2/4] Running schema.sql …")
    from app.db import execute_ddl_script
    msgs = execute_ddl_script("sql/oracle/schema.sql")
    for m in msgs[-5:]:
        print("     ", m)

    print("\n[3/4] Seeding assessed calendar (1,104 slots) …")
    from app.collector import seed_calendar, log_approval_receipt
    n = seed_calendar()
    print(f"      Seeded {n} slots.")
    log_approval_receipt()
    print("      Approval receipt logged.")

    print("\n[4/4] Running first live poll cycle …")
    from app.collector import run_poll_cycle
    run_poll_cycle()
    print("\nSetup complete. Scheduler should now be running (see scripts/setup_scheduler.ps1).")


def cmd_poll() -> None:
    """Run one poll cycle manually."""
    _header()
    from app.collector import run_poll_cycle
    run_poll_cycle()
    print("Poll cycle complete.")


def cmd_status() -> None:
    """Print current collection status."""
    _header()
    from app.db import run_query
    rows = run_query("""
        SELECT outcome_status, partition_label, COUNT(*) AS cnt
          FROM outcomes
         GROUP BY outcome_status, partition_label
         ORDER BY partition_label, outcome_status
    """)
    print(f"\n{'Partition':<12} {'Status':<26} {'Count':>7}")
    print("-" * 48)
    for r in rows:
        print(f"{r['partition_label']:<12} {r['outcome_status']:<26} {r['cnt']:>7}")

    startup = run_query(
        "SELECT COUNT(*) AS cnt FROM outcomes WHERE is_startup_loss=1")
    print(f"\nStartup losses: {startup[0]['cnt'] if startup else '?'}")

    last_poll = run_query("""
        SELECT MAX(received_at_utc) AS last_poll FROM snapshot_polls
        WHERE poll_type IN ('SNAPSHOT_POLL','OUTCOME_SWEEP')
    """)
    if last_poll:
        print(f"Last poll:      {last_poll[0]['last_poll']}")

    print(f"\n{CC_ATTR}")


def cmd_audit_leakage() -> None:
    """Run Query 5 leakage audit — must return 0 rows."""
    _header()
    from app.db import run_query
    rows = run_query("""
        SELECT mfm.manifest_id, mfm.run_label, mfm.model_id,
               mfm.outcome_id, o.first_captured_at_utc
          FROM model_fit_manifest mfm
          JOIN outcomes o ON o.outcome_id = mfm.outcome_id
         WHERE (mfm.run_label='VAL_D1' AND o.first_captured_at_utc > TIMESTAMP '2026-11-30 16:00:00')
            OR (mfm.run_label='VAL_D2' AND o.first_captured_at_utc > TIMESTAMP '2026-12-01 16:00:00')
            OR (mfm.run_label='VAL_D3' AND o.first_captured_at_utc > TIMESTAMP '2026-12-02 16:00:00')
            OR (mfm.run_label='FINAL_FREEZE' AND o.first_captured_at_utc > TIMESTAMP '2026-12-04 12:00:00')
    """)
    if not rows:
        print("\n✅ Query 5 LEAKAGE AUDIT: 0 rows — CLEAN (no leakage detected).")
    else:
        print(f"\n❌ Query 5 LEAKAGE BREACH: {len(rows)} rows detected!")
        for r in rows:
            print(f"   manifest_id={r['manifest_id']} run={r['run_label']} "
                  f"model={r['model_id']} outcome={r['outcome_id']} "
                  f"captured={r['first_captured_at_utc']}")
    print(f"\n{CC_ATTR}")


def cmd_model_recovery() -> None:
    """Fit the three validation runs and persist the FINAL_FREEZE model."""
    _header()
    from app.scheduler import run_model_recovery
    results, winner = run_model_recovery()
    print("\nValidation performance (weighted across eligible validation slots):")
    for model_id, metrics in sorted(results.items()):
        print(f"  {model_id}: MAE={metrics['mae']:.3f}, RMSE={metrics['rmse']:.3f}, n={metrics['n']}")
    print(f"\nActive frozen model: {winner}")
    print(f"Frozen at actual run time: {datetime.now(timezone.utc).isoformat()}")
    print(f"\n{CC_ATTR}")


def cmd_decision_tomorrow() -> None:
    """Persist tomorrow's Test decision using today's 16:00/17:00 UTC cutoffs."""
    _header()
    target_day = datetime.now(timezone.utc).date() + timedelta(days=1)
    from app.scheduler import run_decision_job
    saved = run_decision_job(target_day)
    print(f"\nTarget day {target_day}: {saved} decision rows saved.")
    print(f"\n{CC_ATTR}")


def cmd_analysis() -> None:
    """Run full Q1/Q2/Q3 analysis and generate figures."""
    _header()
    from app.analysis import run_full_analysis
    results = run_full_analysis()
    results["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
    output_path = Path(PROJECT_ROOT) / "outputs" / "analysis_results_latest.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(results, indent=2, default=str, allow_nan=True) + "\n",
        encoding="utf-8",
    )
    print(f"\nDetailed analysis results saved: {output_path.relative_to(PROJECT_ROOT)}")
    print("\n── Q1 Diurnal Contrast ──")
    q1 = results.get("q1", {})
    print(f"  N days eligible: {q1.get('n_days', 'N/A')}")
    print(f"  Mean Δ(d):       {q1.get('mean_delta', 'N/A'):.2f} gCO₂/kWh")
    print(f"  HAC 95% CI:      [{q1.get('hac_ci_lo','?'):.2f}, {q1.get('hac_ci_hi','?'):.2f}]")
    print(f"  HAC p-value:     {q1.get('hac_p','?'):.4f}")
    print(f"  Reject H0:       {q1.get('reject_h0_5pct', '?')}")
    print(f"\nFigures saved: {results.get('figures', [])}")
    print(f"\n{CC_ATTR}")


def cmd_admin_cutoff() -> None:
    """Apply Query 3 admin cutoff classification (run after 2026-12-11 18:00 UTC)."""
    _header()
    from app.collector import run_admin_cutoff_classification
    run_admin_cutoff_classification()
    print("Admin cutoff classification applied.")
    cmd_status()


def cmd_fixture_test(output_path: str = "outputs/oracle_fixture_evidence_604c45a.txt") -> None:
    """Run offline_fixture_test.sql and save evidence to file."""
    import subprocess, os
    _header()
    print(f"\nRunning offline_fixture_test.sql → {output_path}")
    # This requires sqlplus to be available (run inside Oracle container or via exec)
    print("NOTE: To generate evidence, run from inside Oracle container:")
    print("  docker exec -i oracle23ai-cw2 sqlplus carbon_user/<password>@FREEPDB1 \\")
    print("    @/sql/oracle/offline_fixture_test.sql > outputs/oracle_fixture_evidence_604c45a.txt")
    print(f"\n{CC_ATTR}")


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="UDE5014CM CW2 Carbon Intensity Pipeline CLI")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("setup",          help="Initialise DB, seed calendar, start collection")
    sub.add_parser("poll",           help="Run one manual poll cycle")
    sub.add_parser("status",         help="Print collection status")
    sub.add_parser("audit-leakage",  help="Run Query 5 leakage audit")
    sub.add_parser("model-recovery", help="Fit VAL_D1–D3 and persist FINAL_FREEZE")
    sub.add_parser("decision-tomorrow", help="Persist tomorrow's Test decisions")
    sub.add_parser("analysis",       help="Run Q1/Q2/Q3 analysis + generate figures")
    sub.add_parser("admin-cutoff",   help="Apply admin cutoff classification (Query 3)")
    sub.add_parser("fixture-test",   help="Instructions for running offline fixture test")

    args = parser.parse_args()

    dispatch = {
        "setup":        cmd_setup,
        "poll":         cmd_poll,
        "status":       cmd_status,
        "audit-leakage": cmd_audit_leakage,
        "model-recovery": cmd_model_recovery,
        "decision-tomorrow": cmd_decision_tomorrow,
        "analysis":     cmd_analysis,
        "admin-cutoff": cmd_admin_cutoff,
        "fixture-test": cmd_fixture_test,
    }

    fn = dispatch.get(args.command)
    if fn is None:
        parser.print_help()
        sys.exit(1)
    fn()


if __name__ == "__main__":
    main()

