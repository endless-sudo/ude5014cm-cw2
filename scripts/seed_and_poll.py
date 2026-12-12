import sys, os, logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(name)s: %(message)s')
sys.path.insert(0, '.')
os.chdir(os.path.dirname(os.path.abspath(__file__)) if '__file__' in dir() else '.')

from app.db import run_query, execute_dml

# Clear any fixture test data using TRUNCATE (bypasses row-level triggers for cleanup)
print('Clearing fixture data...')
execute_dml("TRUNCATE TABLE model_fit_manifest")
execute_dml("TRUNCATE TABLE saved_decisions")
execute_dml("TRUNCATE TABLE outcomes")
execute_dml("TRUNCATE TABLE quarantine_payloads")
execute_dml("TRUNCATE TABLE collection_log")
execute_dml("TRUNCATE TABLE snapshot_polls")
print('Cleared all tables.')

from app.collector import seed_calendar, log_approval_receipt, run_poll_cycle

print('Seeding 1104-slot assessed calendar...')
n = seed_calendar()
print(f'Seeded {n} slots.')

rows = run_query("SELECT outcome_status, COUNT(*) as cnt FROM outcomes GROUP BY outcome_status ORDER BY outcome_status")
for r in rows:
    print(f'  {r["outcome_status"]}: {r["cnt"]}')

log_approval_receipt()
print('Approval receipt logged.')

print('Running first live poll cycle (snapshot + outcome sweep + day7)...')
run_poll_cycle()
print('First poll cycle COMPLETE.')

# Show result
rows2 = run_query("SELECT outcome_status, COUNT(*) as cnt FROM outcomes GROUP BY outcome_status ORDER BY outcome_status")
print('Post-poll status:')
for r in rows2:
    print(f'  {r["outcome_status"]}: {r["cnt"]}')
