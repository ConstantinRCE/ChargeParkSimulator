# ChargeParkSimulator

Estimates the annual electricity cost of DC fast-charging sites (energy sourcing,
DSO grid fees, taxes and levies) when no metered energy is available. Sessions come
from session lists (start and plug-in time) or, without one, from Charging Radar monthly
metrics; energy per session comes from real charging curves, and a 1-minute simulation applies the site's grid connection limit.
Results are Monte Carlo ranges, shown in an offline HTML dashboard.

## Setup
```
python -m venv .venv
.venv\Scripts\activate          (Windows)   |   source .venv/bin/activate
pip install -e .[dev,scripts]
```

## Typical run
```
python -m chargepark sites          # all sites of the workbook in config.yaml (about 2 min)
python -m chargepark sensitivity    # one-at-a-time sensitivity (about 10 min)
python -m chargepark dashboard      # results/sites/<batch>/dashboard.html
```
Add `--quick` to `sites` or `sensitivity` for a fast check (10 runs per site,
written to `results/quick/`).

The current results are listed in `results/LATEST.md`.

## Reproduce the current results on your machine
The work is on branch `de-cost-model` (renamed from `dashboard-guided` on 2026-12-03). All inputs are in the repo
(`data/`, `config.yaml`); the runs are seeded, so the same inputs give the same numbers.
```
git clone https://github.com/ConstantinRCE/ChargeParkSimulator.git
cd ChargeParkSimulator
git checkout de-cost-model
python -m venv .venv  &&  .venv\Scripts\activate      (macOS/Linux: source .venv/bin/activate)
pip install -e .[dev,scripts]
python -m chargepark sites          # new batch in results/sites/<id>/ (a few minutes)
python -m chargepark sensitivity    # new sensitivity run; also rebuilds the dashboard
```
Open `results/sites/<id>/dashboard.html` of the new batch in a browser. The committed
batch in `results/sites/` holds the summaries and the dashboard but not the large
per-site run files (`*.parquet`, `sessions_metered.csv`, `sourcing_quarters.csv`); to rebuild a dashboard you need a batch you ran
yourself. Optional: `pytest -m "not slow"` (about 30 s) checks the installation.

## Documentation
- `docs/model.md`: how the model works, inputs, outputs, dashboard.
- `docs/projects/`: one file per engagement (client setup, data checks, decisions, status).
- `CLAUDE.md`: working rules for Claude Code in this repository.
