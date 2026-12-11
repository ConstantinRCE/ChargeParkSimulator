# Charging park electricity cost model

Estimates the annual electricity cost of DC fast-charging sites without metered
energy: session lists (start and plug-in time) or, without one, synthetic sessions from
Charging Radar monthly metrics, vehicles and arrival SOC sampled per session, 1-min simulation with load management, then energy
sourcing, DSO grid fees and taxes and levies. Monte Carlo over vehicles and SOC.

## Start of every session
1. Read the Status block of the active project file (on branch `nl-cost-model`:
   `docs/projects/netherlands.md`; the German project is `docs/projects/shell-de-2026.md` on `de-cost-model`)
   and `results/LATEST.md` (still the German results on this branch until Dutch runs exist).
2. Model details are in `docs/model.md`; read the relevant section before changing code.
3. At the end of a session, update the Status block and `results/LATEST.md`.

## Commands
- `python -m chargepark sites [--cpo ..] [--site ..] [--runs N] [--quick]` multi-site batch
- `python -m chargepark sensitivity [--runs N] [--only ..] [--quick]` one-at-a-time sensitivity
- `python -m chargepark years [--batch ..]` batch repriced in 2025 and 2026 (Jan to Nov) for step 4
- `python -m chargepark dashboard [--batch ..] [--sensitivity ..] [--years ..]` HTML dashboard
- `python -m chargepark check [--config projects/<name>/config.yaml]` input check; `new-project <name>`
  new country or client (`docs/new_country.md`); every command takes `--config`
- `python -m chargepark run --sessions <csv>` single site with a session list;
  `curves`, `compare-k`; plots: `python -m chargepark.plots --run <dir>`
- `--quick` = 10 runs per site into `results/quick/` (never picked as the latest batch).
  Use it while iterating; full runs only for deliverables.
- Tests: `pytest -m "not slow"` (about 25 s) while working, full `pytest` (about 4 min) before committing.
  Tests on real data skip if the files are absent.
- Headless dashboard check: Edge `--headless=new --dump-dom "<file>#print=1&site=<id>"`,
  then look for "undefined"/"NaN" and a `window.onerror` title.

## Layout
- `src/chargepark/`: `config`, `io` (sessions, prices), `curves`, `representatives`
  (k-medoids), `vehicles`, `simulate` (numba core + load management), `procurement`,
  `montecarlo`, `examples`, `results`, `report`, `gridfees`, `levies`, `sourcing`,
  `sensitivity`, `yearcompare`, `sites` (workbook, demand cleaning, synthetic sessions), `batch`,
  `dashboard` + `dashboard_template.html`, `cli`, `plots/`.
- `config.yaml`: all parameters. `data/`: inputs (see `docs/model.md`).
- `scripts/`: data preparation for the current project (`add_aldi_sites.py`,
  `apply_cr_checks.py`, `fetch_energy_charts.py`, `grid_fees_2026.py`), `compare_batches.py`, and `scripts/slides/` (one-pager
  builder `build_onepagers.py` + `pack.py`).
- `results/` (ignored; deliverables added with `git add -f`): `sites/`, `sensitivity/`, `years/`,
  `quick/`, `slides/`, `share/`, `comparisons/`, `LATEST.md`. Commit only the current
  batch and sensitivity, without per-site `*.parquet`, `sessions_metered.csv` and `sourcing_quarters.csv`
  (rerun `sites` to rebuild them).
  Superseded runs move to `../ChargeParkSimulator_results_archive/`.

## Conventions
- Python, numpy/pandas, pyarrow, pypdf; the minute loop is numba (`@njit`). Never
  loop over minutes in plain Python.
- All parameters in config.yaml, nothing hardcoded in the logic or the dashboard
  template (numbers, site ids). Relative config paths resolve against the config folder.
- Cost scope: energy, DSO network fees, taxes and levies. Never VAT.
- Colors: #005B4C green, #0000FF blue, #00002C navy, #6544FE purple, #FF7F69 pink;
  taxes and levies always grey #8A8A94 (`style.LEVIES`, dashboard `--c-levies`):
  statutory, cannot be hedged. Legend whenever 2+ series.
- No em dashes in any generated text or labels.
- Never present placeholder assumptions, synthetic sessions or synthetic prices as
  real data; say so in footnotes and on the dashboard (red "F<n> · assumption" tags).
- Client material: name strategies generically (never "the client's strategy").
- Git: commit each agreed step; the user reviews at the end. Do not push unless asked.
