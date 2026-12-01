# Current results (update after every run used for a deliverable)

| What | Path |
|---|---|
| Site batch (current) | `results/sites/20261130-215556-9c4e3937` (grid cap placeholder 75 %; metered lists with gap months rebuilt from metered days of other months: ENBW_001 Mar-Jun from Feb/Jul, ARAL_001 Jan-Feb from Mar (replace_months), ENBW_002 Jan-Feb from Mar, ENBW_004 Jan from Feb (fill_gaps); EWEGO_001 Jan from CR Dec 2024 + Feb 2025; spot ALL 238.1 EUR/MWh; 50 simulated years per site, 2025) |
| Dashboard | `results/sites/20261130-215556-9c4e3937/dashboard.html`: on branch `dashboard-guided` this is the new guided view (choose, inputs, results, what if; built 2026-12-01). On `shell-de-2026` the file is still the tabbed dashboard. The 30 Nov v2 share copy is the old tabbed version. |
| Copy for review (project lead, current) | `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-30_v2.html` / `.zip` (= current dashboard, with `_changes.txt` vs the first 30 Nov copy), made 2026-11-30 22:30 |
| Previous batches 30 Nov | 16:23 `20261130-162334-4b9f7f2f` and 17:50 `20261130-175008-4fe33b59` (intermediate steps of the gap filling) |
| Previous batch (30 Nov 11:35, grid cap 75 %, EWEGO_001 Jan from Feb only) | `results/sites/20261130-113541-4b9f7f2f`, sensitivity `20261130-113542-eb3ee2d4`; basis of the 30 Nov share copy and the EnBW/Aral slides (EnBW and Aral results identical in both batches) |
| Previous copy (30 Nov first, superseded) | `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-30.html` / `.zip` (grid cap 75 %, with `_changes.txt`), made 2026-11-30 from the 11:35 batch (EWE Go 0.7 EUR/MWh higher than the current batch) |
| Previous copy (grid cap 50 %, superseded) | `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-27_v2.html` / `.zip` (with `_changes.txt`; v2 adds the utilization and size chart; the first 27 Nov copy is superseded) |
| Sensitivity | `results/sensitivity/20261201-135119-bf3632f4` (30 simulated years per site and scenario, base = current batch inputs; grid cap 40 / 50 / 75 base / 100 % as asked by the project lead 2026-12-01; `sensitivity_buckets.csv` = compact cost buckets per parameter for ALL, CPOs and sites; same table on the dashboard Sensitivity tab) |
| Previous sensitivity (grid cap 0.3 / 0.5 / 0.6 / 0.9 / 1.0) | `results/sensitivity/20261130-220206-e8fb8798` |
| Grid cap 50 % vs 75 % | `results/comparisons/2026-11-30_gridcap_50_vs_75/comparison.md` (27 Nov batch vs 30 Nov batch) |
| Previous batch (grid cap 50 %, 27 Nov) | `results/sites/20261127-123406-9cdd15e6`, sensitivity `20261127-124011-17b1de87`; basis of the v2 share copy below |
| Synthetic vs metered, EnBW + Aral | `results/comparisons/2026-11-27_synthetic_vs_metered_enbw_aral/comparison.md` (batches 20261127-121053-9b7aa09f vs 20261127-120044-eafe0f29) |
| Current vs 26 Nov batch | `results/comparisons/2026-11-27_batch_26nov_vs_27nov/comparison.md` |
| Previous batch (reviewed by the project lead 26 Nov) | `results/sites/20261126-142757-a999fdf0`, sensitivity `20261126-144419-521aa8c0`, copy in `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-26.html` (superseded) |
| Slides (EnBW and Aral Pulse only, 30 Nov batch) | `results/slides/Site_OnePagers_EnBW_Aral_2025_DRAFT_2026-11-30.pptx` (rebuilt from batch 20261130-215556-9c4e3937; 10 one-pagers + sites, CPO, open points; built with `python scripts/slides/build_onepagers.py results/slides/_build/base_op.pptx results/slides/_build/base.pptx results/slides/_build/charts <out> --batch results/sites/20261130-215556-9c4e3937 --cpo EnBW --cpo "Aral Pulse"`) |
| Batch behind the draft slides of 24 Nov | `results/sites/20261120-153341-dacd1a21` (pre-Aldi workbook; slides in `results/slides/`, built by `scripts/slides/`) |

Older batches: `../ChargeParkSimulator_results_archive/` (moved 2026-11-26, not needed for current work).
