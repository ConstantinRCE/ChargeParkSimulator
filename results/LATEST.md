# Current results (update after every run used for a deliverable)

| What | Path |
|---|---|
| Site batch (current) | `results/sites/20261202-191652-db1f545f` (session lists for all 25 sites, Ionity, EWE Go and Aldi added 2026-12-02; plug-in time capped at 60 min; grid cap placeholder 75 %; months without usable data rebuilt from metered days of neighbouring months, incl. months before opening: ENBW_001 Jun, ENBW_002 Jan-Feb, ENBW_004 Jan, ARAL_001 Feb, EWEGO_001 Jan, EWEGO_004 Jan-Apr, EWEGO_005 Jan-Apr (AC sessions), IONITY_005 Jul, ALDI_001 Jan-Oct, ALDI_003 Jan-Aug, ALDI_005 Jan-Nov; no stop at 80 %, departure from plug-in time (base case since 2026-12-02); spot ALL 234.0 EUR/MWh; 50 simulated years per site, 2025). In git without the per-site `*.parquet` run files: rerun `python -m chargepark sites` to rebuild them before rebuilding the dashboard from a fresh clone. |
| Dashboard | `results/sites/20261202-191652-db1f545f/dashboard.html` (guided view, built 2026-12-02). On `shell-de-2026` it is still the tabbed dashboard. |
| Sensitivity | `results/sensitivity/20261202-192137-6d1beb4e` (30 simulated years per site and scenario, base = current batch inputs; battery level: base case vs published arrival level only, version with all SOC scenarios in the archive as `20261202-192137-6d1beb4e_all_soc_scenarios`; grid cap 20 / 40 / 50 / 75 base / 100 % (project lead 40 to 100, user added 20); `sensitivity_buckets.csv` = compact cost buckets per parameter for ALL, CPOs and sites) |
| Copy for the team (latest sent, previous batch) | `results/share/Charging_Park_Cost_Simulator_2026-12-02.html` / `.zip` (with `_changes.txt` vs the 1 Dec copy): guided dashboard of batch 20261201-174552-017a8f90 and sensitivity 20261201-174759-a7e85ad1. On GitHub: branch `dashboard-guided`, folder `results/share/`. |
| Previous copy (1 Dec, superseded) | `results/share/Charging_Park_Cost_Simulator_2026-12-01.*` (same batch; grid connection graphs cut off the 20 % point) |
| Grid cap 50 % vs 75 % | `results/comparisons/2026-11-30_gridcap_50_vs_75/comparison.md` (27 Nov batch vs 30 Nov batch) |
| Before vs. session lists for all sites | `results/comparisons/2026-12-02_session_lists_all_sites/comparison.md` (1 Dec batch vs 20261202-145809-13951760, archived) |
| Stop at 80 % vs. plug-in time | `results/comparisons/2026-12-02_departure_from_plugin_time/comparison.md` (old vs current base case) |
| Slides (EnBW and Aral Pulse only; old base case, outdated) | `results/slides/Site_OnePagers_EnBW_Aral_2025_DRAFT_2026-11-30.pptx` (from batch 20261201-174552-017a8f90 (archive); 10 one-pagers + sites, CPO, open points; built with `python scripts/slides/build_onepagers.py results/slides/_build/base_op.pptx results/slides/_build/base.pptx results/slides/_build/charts <out> --batch results/sites/20261202-191652-db1f545f --cpo EnBW --cpo "Aral Pulse"`) |

Superseded runs, share copies, comparisons and slide drafts are in `../ChargeParkSimulator_results_archive/`
(`sites/`, `sensitivity/`, `share/`, `comparisons/`, `slides/`, `quick/`; cleaned up 2026-12-01). Earlier
states remain in git history: e.g. the 30 Nov intermediate batches (11:35, 16:23, 17:50) and sensitivities
up to commit 427b749.
