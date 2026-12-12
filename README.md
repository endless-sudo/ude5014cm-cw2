# UDE5014CM Coursework 2 — Carbon Intensity Forecasting

A reproducible data collection, forecasting and evaluation project for UK regional carbon intensity. This repository is a current snapshot prepared on 12 December 2026; it does not recreate historical checkpoint commits.

## Setup

Requires Python 3.11+ and Oracle Database Free with the project schema initialized from `sql/`.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Set Oracle connection values in `.env` before running commands. Never commit `.env`.

## Commands

```powershell
python app/cli.py status
python app/cli.py analysis
python app/cli.py admin-cutoff
```

The analysis command writes its detailed tables and metrics to `outputs/analysis_results_latest.json` and saves the five figures under `figures/`. The collector and scheduler use the configured database and Carbon Intensity API. See `app/cli.py --help` for supported commands. If no decision rows were recorded, Figure 4 says the model comparison is unavailable instead of fabricating predictions.

## Data and reproducibility

The live Oracle database is not included. `data/` contains only explicitly exported, non-secret snapshots and notes. Model configuration and fit manifests are recorded in the database. Results should be regenerated against the documented database schema and environment.

## Submission record

Prepared 12 December 2026. Historical checkpoint records are not reconstructed or backdated. The operational handoff documents are intentionally excluded from this repository.
