# ChargeParkSimulator

Estimates the annual electricity cost of DC fast-charging sites (energy sourcing,
DSO grid fees, taxes and levies) when no metered energy is available. Sessions are
built from Charging Radar monthly metrics, energy per session comes from real
charging curves, and a 1-minute simulation applies the site's grid connection limit.
Results are Monte Carlo ranges, shown in an offline HTML dashboard.

## Setup
```
python -m venv .venv
.venv\Scripts\activate          (Windows)   |   source .venv/bin/activate
pip install -e .[dev]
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

## Documentation
- `docs/model.md`: how the model works, inputs, outputs, dashboard.
- `docs/projects/`: one file per engagement (client setup, data checks, decisions, status).
- `CLAUDE.md`: working rules for Claude Code in this repository.
