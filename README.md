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
python -m chargepark sites          # all sites of the workbook in config.yaml (a few minutes)
python -m chargepark years          # the batch priced in 2025 and 2026, Jan to Nov (step 4 "Price year")
python -m chargepark sensitivity    # one-at-a-time sensitivity, 56 batches (about 80 min, needs free memory)
python -m chargepark dashboard      # results/sites/<batch>/dashboard.html from the latest batch, years and sensitivity
```
Add `--quick` to `sites` or `sensitivity` for a fast check (10 runs per site,
written to `results/quick/`, never picked as the latest run).

The current results are listed in `results/LATEST.md`; the project status, decisions and next steps
are in the Status block of `docs/projects/shell-de-2026.md`.

## Reproduce the current results on your machine
The work is on branch `de-cost-model` (`main` is the original version and stays as it is). All inputs are in the
repo (`data/`, `config.yaml`); the runs are seeded, so the same inputs give the same numbers.
```
git clone https://github.com/ConstantinRCE/ChargeParkSimulator.git
cd ChargeParkSimulator
git checkout de-cost-model
python -m venv .venv  &&  .venv\Scripts\activate      (macOS/Linux: source .venv/bin/activate)
pip install -e .[dev,scripts]
pytest -m "not slow"                # about 30 s, checks the installation
python -m chargepark sites          # 1. new batch in results/sites/<id>/
python -m chargepark years          # 2. price year comparison for that batch
python -m chargepark sensitivity    # 3. sensitivity (about 80 min)
python -m chargepark dashboard      # 4. dashboard of the new batch
```
Check: in `results/sites/<id>/batch_summary.txt` all sites, day-ahead only, should read 229.3 EUR/MWh
(sensitivity: same base; years: 227.1 in 2025 and 241.7 in 2026, Jan to Nov), as in `results/LATEST.md`.
Open `results/sites/<id>/dashboard.html` in a browser. The committed batch in `results/sites/` holds the summaries and
the dashboard but not the large per-site run files (`*.parquet`, `sessions_metered.csv`, `sourcing_quarters.csv`);
to rebuild a dashboard you need a batch you ran yourself (steps 1 to 3).

## Share copies
`results/share/` holds the current copies for sharing (built without the slide master):
- `Charging_Park_Cost_Simulator_<date>_v<n>.html` with all hedging strategies, plus a `_changes.txt` note.
- `..._preliminary.html` without the PPA strategies (PPA terms not yet confirmed):
  `python -m chargepark dashboard --no-ppa --out <file>`. The PPA strategies and prices are left out of the
  embedded data, not only hidden.

Local only, not in git: `data/templates/` (slide master for the "PowerPoint" button per chart; without it the
button is hidden, everything else works) and `data/sensitivities/` (sourcing workbook v2.1; its values are
already in `config.yaml`, section `sourcing`, so it is not needed to run the model). Superseded runs are kept
outside the repo in `../ChargeParkSimulator_results_archive/` and in git history.

## Another country or client
```
python -m chargepark new-project <name>                             # projects/<name>/ from projects/_template/
python -m chargepark check --config projects/<name>/config.yaml     # all inputs, without simulating
python -m chargepark sites --config projects/<name>/config.yaml     # then years, sensitivity, dashboard the same way
```
Step-by-step input guide: `docs/new_country.md`. No code changes are needed: country wording, grid tariffs
(fixed, peak, contracted capacity, monthly peak and energy components), banded or fixed taxes and the
sourcing inputs are all in the project config and its files.

## Documentation
- `docs/new_country.md`: entering the inputs of a new country or client.
- `docs/model.md`: how the model works, inputs, outputs, dashboard.
- `docs/projects/`: one file per engagement (client setup, data checks, decisions, status).
- `CLAUDE.md`: working rules for Claude Code in this repository.
