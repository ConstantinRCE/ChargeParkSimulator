# Current results (update after every run used for a deliverable)

| What | Path |
|---|---|
| Site batch (current) | `results/sites/20261201-170355-25ded824` (grid cap placeholder 75 %; metered lists with gap months rebuilt from metered days of other months: ENBW_001 Mar-Jun from Feb/Jul, ARAL_001 Jan-Feb from Mar (replace_months), ENBW_002 Jan-Feb from Mar, ENBW_004 Jan from Feb (fill_gaps); EWEGO_001 Jan from CR Dec 2024 + Feb 2025; plug-in time capped at 60 min (HPC, since 2026-12-01; was 240); spot ALL 238.1 EUR/MWh; 50 simulated years per site, 2025). In git without the per-site `*.parquet` run files: rerun `python -m chargepark sites` to rebuild them before rebuilding the dashboard from a fresh clone. |
| Dashboard | `results/sites/20261201-170355-25ded824/dashboard.html`: on branch `dashboard-guided` the guided view (map, inputs, results, sensitivity and hedging; 2026-12-01). On `shell-de-2026` it is still the tabbed dashboard. |
| Sensitivity | `results/sensitivity/20261201-170552-f65cb477` (30 simulated years per site and scenario, base = current batch inputs; grid cap 20 / 40 / 50 / 75 base / 100 % (project lead 40 to 100, user added 20); `sensitivity_buckets.csv` = compact cost buckets per parameter for ALL, CPOs and sites) |
| Copy for review (project lead) | `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-30_v2.html` / `.zip` (with `_changes.txt`), made 2026-11-30 22:30 from batch 20261130-215556-9c4e3937 (240 min plug-in cap; now in the archive); old tabbed dashboard, previous grid cap values. A new copy of the guided view is still to be made. |
| Grid cap 50 % vs 75 % | `results/comparisons/2026-11-30_gridcap_50_vs_75/comparison.md` (27 Nov batch vs 30 Nov batch) |
| Slides (EnBW and Aral Pulse only) | `results/slides/Site_OnePagers_EnBW_Aral_2025_DRAFT_2026-11-30.pptx` (from batch 20261201-170355-25ded824; 10 one-pagers + sites, CPO, open points; built with `python scripts/slides/build_onepagers.py results/slides/_build/base_op.pptx results/slides/_build/base.pptx results/slides/_build/charts <out> --batch results/sites/20261201-170355-25ded824 --cpo EnBW --cpo "Aral Pulse"`) |

Superseded runs, share copies, comparisons and slide drafts are in `../ChargeParkSimulator_results_archive/`
(`sites/`, `sensitivity/`, `share/`, `comparisons/`, `slides/`, `quick/`; cleaned up 2026-12-01). Earlier
states remain in git history: e.g. the 30 Nov intermediate batches (11:35, 16:23, 17:50) and sensitivities
up to commit 427b749.
