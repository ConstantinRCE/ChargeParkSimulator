# Current results (update after every run used for a deliverable)

| What | Path |
|---|---|
| Site batch (current) | `results/sites/20261201-174552-017a8f90` (grid cap placeholder 75 %; metered lists: only months without usable data rebuilt from metered days of neighbouring months (ENBW_001 Jun from May/Jul, ENBW_002 Jan-Feb from Mar, ENBW_004 Jan from Feb, ARAL_001 Feb from Jan/Mar); months with data kept (no manual replacements since 2026-12-01); EWEGO_001 Jan from CR Dec 2024 + Feb 2025; plug-in time capped at 60 min (HPC, since 2026-12-01; was 240); spot ALL 237.3 EUR/MWh; 50 simulated years per site, 2025). In git without the per-site `*.parquet` run files: rerun `python -m chargepark sites` to rebuild them before rebuilding the dashboard from a fresh clone. |
| Dashboard | `results/sites/20261201-174552-017a8f90/dashboard.html`: on branch `dashboard-guided` the guided view (map, inputs, results, sensitivity and hedging; rebuilt 2026-12-02 with graph export, P3 wording and the 20 % grid connection point fixed; newer than the share copy). On `shell-de-2026` it is still the tabbed dashboard. |
| Sensitivity | `results/sensitivity/20261201-174759-a7e85ad1` (30 simulated years per site and scenario, base = current batch inputs; grid cap 20 / 40 / 50 / 75 base / 100 % (project lead 40 to 100, user added 20); `sensitivity_buckets.csv` = compact cost buckets per parameter for ALL, CPOs and sites) |
| Copy for the team (current) | `results/share/Charging_Park_Cost_Simulator_2026-12-01.html` / `.zip` (with `_changes.txt` vs the 30 Nov v2 copy): guided dashboard of batch 20261201-174552-017a8f90 and sensitivity 20261201-174759-a7e85ad1. On GitHub: branch `dashboard-guided`, folder `results/share/`. |
| Previous copy (30 Nov v2, superseded) | `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-30_v2.*` (old tabbed dashboard, batch 20261130-215556-9c4e3937) |
| Grid cap 50 % vs 75 % | `results/comparisons/2026-11-30_gridcap_50_vs_75/comparison.md` (27 Nov batch vs 30 Nov batch) |
| Slides (EnBW and Aral Pulse only) | `results/slides/Site_OnePagers_EnBW_Aral_2025_DRAFT_2026-11-30.pptx` (from batch 20261201-174552-017a8f90; 10 one-pagers + sites, CPO, open points; built with `python scripts/slides/build_onepagers.py results/slides/_build/base_op.pptx results/slides/_build/base.pptx results/slides/_build/charts <out> --batch results/sites/20261201-174552-017a8f90 --cpo EnBW --cpo "Aral Pulse"`) |

Superseded runs, share copies, comparisons and slide drafts are in `../ChargeParkSimulator_results_archive/`
(`sites/`, `sensitivity/`, `share/`, `comparisons/`, `slides/`, `quick/`; cleaned up 2026-12-01). Earlier
states remain in git history: e.g. the 30 Nov intermediate batches (11:35, 16:23, 17:50) and sensitivities
up to commit 427b749.
