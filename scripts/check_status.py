import sys
sys.path.insert(0, '.')
from app.collector import run_poll_cycle
from app.db import run_query

print('Running live poll cycle #2...')
run_poll_cycle()

print('\n=== Current Database Status ===')
rows = run_query('SELECT outcome_status, COUNT(*) as cnt FROM outcomes GROUP BY outcome_status ORDER BY outcome_status')
print('Outcome status breakdown:')
for r in rows:
    print(f'  {r["outcome_status"]}: {r["cnt"]}')

polls = run_query('SELECT COUNT(*) as cnt, MAX(received_at_utc) as last FROM snapshot_polls')
print(f'\nTotal polls: {polls[0]["cnt"]}')
print(f'Last poll:   {polls[0]["last"]}')

fc = run_query('SELECT COUNT(*) as cnt FROM outcomes WHERE forecast_intensity IS NOT NULL')
print(f'With forecast: {fc[0]["cnt"]}')

cap = run_query('SELECT COUNT(*) as cnt FROM outcomes WHERE outcome_status = \'CAPTURED\'')
print(f'CAPTURED:      {cap[0]["cnt"]}')

print('\n=== Attribution ===')
print('Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0.')
