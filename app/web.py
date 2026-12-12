"""
app/web.py — FastAPI status & schedule dashboard
UDE5014CM CW2 | Protocol v4 | Commit 604c45a
Attribution: Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0.
Run locally: uvicorn app.web:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from datetime import datetime, timezone
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

CC_ATTR = "Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0."

app = FastAPI(
    title="UDE5014CM CW2 — Carbon Intensity Pipeline",
    description=f"Protocol v4 | Commit 604c45a | {CC_ATTR}",
    version="1.0.0",
)


def _db_status() -> dict:
    try:
        from app.db import run_query, health_check
        ok = health_check()
        rows = run_query("""
            SELECT outcome_status, partition_label, COUNT(*) AS cnt
              FROM outcomes
             GROUP BY outcome_status, partition_label
             ORDER BY partition_label, outcome_status
        """) if ok else []
        last_poll = run_query(
            "SELECT MAX(received_at_utc) AS lp FROM snapshot_polls"
        ) if ok else []
        leakage = run_query("""
            SELECT COUNT(*) AS cnt FROM model_fit_manifest mfm
            JOIN outcomes o ON o.outcome_id=mfm.outcome_id
            WHERE (mfm.run_label='VAL_D1' AND o.first_captured_at_utc > TIMESTAMP '2026-11-30 16:00:00')
               OR (mfm.run_label='VAL_D2' AND o.first_captured_at_utc > TIMESTAMP '2026-12-01 16:00:00')
               OR (mfm.run_label='VAL_D3' AND o.first_captured_at_utc > TIMESTAMP '2026-12-02 16:00:00')
               OR (mfm.run_label='FINAL_FREEZE' AND o.first_captured_at_utc > TIMESTAMP '2026-12-04 12:00:00')
        """) if ok else []
        return {
            "oracle_ok": ok,
            "status_rows": rows,
            "last_poll": str(last_poll[0]["lp"]) if last_poll else "N/A",
            "leakage_rows": int(leakage[0]["cnt"]) if leakage else -1,
        }
    except Exception as exc:
        return {"oracle_ok": False, "error": str(exc)}


@app.get("/", response_class=HTMLResponse)
async def dashboard() -> HTMLResponse:
    db = _db_status()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    leak_color = "green" if db.get("leakage_rows") == 0 else ("red" if db.get("leakage_rows", -1) > 0 else "orange")
    leak_txt   = f"{db.get('leakage_rows','?')} rows" if db.get("leakage_rows") != 0 else "✅ 0 rows (clean)"

    rows_html = ""
    for r in db.get("status_rows", []):
        rows_html += f"<tr><td>{r['partition_label']}</td><td>{r['outcome_status']}</td><td>{r['cnt']}</td></tr>"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="refresh" content="60">
<title>UDE5014CM CW2 — Carbon Intensity Dashboard</title>
<style>
  body {{ font-family: Arial, sans-serif; margin: 2em; background: #f4f4f4; }}
  h1   {{ color: #1a1a2e; }}
  .badge {{ display:inline-block; padding: .3em .7em; border-radius: 4px; color: #fff; font-weight:bold; }}
  .green {{ background:#27ae60; }} .red {{ background:#e74c3c; }} .orange {{ background:#e67e22; }}
  table {{ border-collapse: collapse; margin-top: 1em; }}
  th,td {{ border: 1px solid #ccc; padding: .5em 1em; text-align: left; }}
  th    {{ background: #1a1a2e; color: #fff; }}
  .footer {{ margin-top:2em; font-size:.8em; color:#666; font-style:italic; }}
</style>
</head>
<body>
<h1>🌱 Carbon Intensity Pipeline Dashboard</h1>
<p><strong>Protocol v4</strong> | Commit <code>604c45a</code> | Approved 2026-11-18 04:48:00 UTC</p>
<p>Server time: <strong>{now}</strong> <small>(auto-refreshes every 60s)</small></p>

<h2>Oracle Status</h2>
<p><span class="badge {'green' if db.get('oracle_ok') else 'red'}">
  {'✅ Connected' if db.get('oracle_ok') else '❌ Unreachable'}
</span></p>
<p>Last poll: <code>{db.get('last_poll', 'N/A')}</code></p>

<h2>Leakage Audit (Query 5)</h2>
<p><span class="badge" style="background:{leak_color}">{leak_txt}</span></p>

<h2>Outcome Status Counts</h2>
<table>
<tr><th>Partition</th><th>Status</th><th>Count</th></tr>
{rows_html}
</table>

<h2>Protocol Key Dates</h2>
<table>
<tr><th>Event</th><th>UTC Timestamp</th></tr>
<tr><td>Approval Receipt / Collection Start</td><td>2026-11-18 04:48:00</td></tr>
<tr><td>Calendar Start</td><td>2026-11-18 00:00:00</td></tr>
<tr><td>Calendar End</td><td>2026-12-10 23:30:00</td></tr>
<tr><td>Validation Days</td><td>1 Dec – 3 Dec 2026</td></tr>
<tr><td>Model-Selection Freeze</td><td>2026-12-04 12:00:00</td></tr>
<tr><td>Test Days</td><td>5 Dec – 10 Dec 2026</td></tr>
<tr><td>Admin Cutoff</td><td>2026-12-11 18:00:00</td></tr>
<tr><td>Submission Deadline</td><td>2026-12-14</td></tr>
</table>

<h2>Quick Links</h2>
<ul>
  <li><a href="/api/status">JSON Status</a></li>
  <li><a href="/api/leakage">Leakage Audit JSON</a></li>
  <li><a href="/api/coverage">Coverage Summary JSON</a></li>
  <li><a href="/docs">API Docs (Swagger)</a></li>
</ul>

<div class="footer">{CC_ATTR}</div>
</body>
</html>"""
    return HTMLResponse(content=html)


@app.get("/api/status")
async def api_status() -> JSONResponse:
    db = _db_status()
    return JSONResponse({
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "oracle_ok":     db.get("oracle_ok"),
        "last_poll":     db.get("last_poll"),
        "status_rows":   db.get("status_rows", []),
        "attribution":   CC_ATTR,
    })


@app.get("/api/leakage")
async def api_leakage() -> JSONResponse:
    db = _db_status()
    return JSONResponse({
        "leakage_rows": db.get("leakage_rows"),
        "clean":        db.get("leakage_rows") == 0,
        "attribution":  CC_ATTR,
    })


@app.get("/api/coverage")
async def api_coverage() -> JSONResponse:
    try:
        from app.analysis import coverage_summary
        df = coverage_summary()
        return JSONResponse({
            "coverage": df.to_dict(orient="records"),
            "attribution": CC_ATTR,
        })
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


@app.post("/api/poll")
async def api_trigger_poll() -> JSONResponse:
    from app.collector import run_poll_cycle
    run_poll_cycle()
    return JSONResponse({"status": "poll_cycle_complete",
                         "timestamp_utc": datetime.now(timezone.utc).isoformat()})

