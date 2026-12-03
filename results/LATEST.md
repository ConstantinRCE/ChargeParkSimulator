# Current results (update after every run used for a deliverable)

| What | Path |
|---|---|
| Site batch (current) | `results/sites/20261203-092406-919c115d` (Charging Radar session lists for all 25 sites; plug-in time capped at 60 min; grid cap 75 % (F1, agreed); months without usable data rebuilt from recorded days of neighbouring months, incl. months before opening: ENBW_001 Jun, ENBW_002 Jan-Feb, ENBW_004 Jan, ARAL_001 Feb, EWEGO_001 Jan, EWEGO_004 Jan-Apr, IONITY_005 Jul, ALDI_001 Jan-Oct, ALDI_003 Jan-Aug, ALDI_005 Jan-Nov; replaced (not the current DC chargers): EWEGO_005 Jan-Apr (AC), ALDI_002 Jan-Jul and ALDI_004 Jan-Aug (Charging Radar DC below 50 % of the list, since 2026-12-03); no stop at 80 %, departure from plug-in time; spot ALL 233.5 EUR/MWh; 50 simulated years per site, 2025). In git without the per-site `*.parquet`, `sessions_metered.csv` and `sourcing_quarters.csv` run files: rerun `python -m chargepark sites` to rebuild them before rebuilding the dashboard from a fresh clone. |
| Dashboard | `results/sites/20261203-092406-919c115d/dashboard.html` (guided view, built 2026-12-03; value of energy not delivered preset 350 EUR/MWh, F12). |
| Sensitivity | `results/sensitivity/20261203-092641-f7020d97` (30 simulated years per site and scenario, base = current batch inputs; battery level: base case vs published arrival level only; grid cap 20 / 40 / 50 / 75 base / 100 %; `sensitivity_buckets.csv` = compact cost buckets per parameter for ALL, CPOs and sites, incl. value of energy not delivered at 350 EUR/MWh (F12) and total incl. it) |
| Copy for the team (current) | `results/share/Charging_Park_Cost_Simulator_2026-12-02_v3.html` / `.zip` (with `_changes.txt` vs the first 2 Dec copy): batch 20261202-231859-628f03bc and sensitivity 20261202-192137-6d1beb4e (archived; predates the 3 Dec Aldi change, new copy at the user's call). On GitHub: branch `dashboard-guided`, folder `results/share/`. Earlier copies are in the archive. |
| Before vs. session lists for all sites | `results/comparisons/2026-12-02_session_lists_all_sites/comparison.md` (1 Dec batch vs 20261202-145809-13951760, archived) |
| Aldi early months rebuilt (3 Dec) | `results/comparisons/2026-12-03_aldi_early_months/comparison.md` (2 Dec batch vs 20261203-092406-919c115d: only ALDI_002 and ALDI_004 change) |
| Stop at 80 % vs. plug-in time | `results/comparisons/2026-12-02_departure_from_plugin_time/comparison.md` (old vs current base case) |
| Slides (draft, EnBW and Aral Pulse only; next version after further iterations) | `results/slides/Site_OnePagers_EnBW_Aral_2025_DRAFT_2026-12-02.pptx` (from batch 20261202-231859-628f03bc, EnBW and Aral identical in 20261203-092406-919c115d; 10 one-pagers + sites, CPO, open points; built with `python scripts/slides/build_onepagers.py results/slides/_build/base_op.pptx results/slides/_build/base.pptx results/slides/_build/charts <out> --batch results/sites/20261202-231859-628f03bc --cpo EnBW --cpo "Aral Pulse"`) |

Superseded runs, share copies, comparisons and slide drafts are in `../ChargeParkSimulator_results_archive/`
(`sites/`, `sensitivity/`, `share/`, `comparisons/`, `slides/`, `quick/`; cleaned up 2026-12-01 and 2026-12-02). Earlier
states remain in git history: e.g. the 30 Nov intermediate batches (11:35, 16:23, 17:50) and sensitivities
up to commit 427b749.
