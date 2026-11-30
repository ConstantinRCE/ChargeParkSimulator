# Current results (update after every run used for a deliverable)

| What | Path |
|---|---|
| Site batch (current) | `results/sites/20261130-113541-4b9f7f2f` (grid cap placeholder 75 % of installed DC kW, was 50 %; otherwise as 27 Nov: checked workbook, metered sessions for EnBW and Aral, synthetic for Ionity, EWE Go, Aldi with plug-in cv 0.95; 50 simulated years per site, 2025) |
| Dashboard | `results/sites/20261130-113541-4b9f7f2f/dashboard.html` |
| Copy for review (project lead) | `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-30.html` / `.zip` (grid cap 75 %, with `_changes.txt`), made 2026-11-30 |
| Previous copy (grid cap 50 %, superseded) | `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-27_v2.html` / `.zip` (with `_changes.txt`; v2 adds the utilization and size chart; the first 27 Nov copy is superseded) |
| Sensitivity | `results/sensitivity/20261130-113542-eb3ee2d4` (30 simulated years per site and scenario, same base; grid cap values 0.3, 0.5, 0.6, 0.9, 1.0) |
| Grid cap 50 % vs 75 % | `results/comparisons/2026-11-30_gridcap_50_vs_75/comparison.md` (27 Nov batch vs 30 Nov batch) |
| Previous batch (grid cap 50 %, 27 Nov) | `results/sites/20261127-123406-9cdd15e6`, sensitivity `20261127-124011-17b1de87`; basis of the v2 share copy below |
| Synthetic vs metered, EnBW + Aral | `results/comparisons/2026-11-27_synthetic_vs_metered_enbw_aral/comparison.md` (batches 20261127-121053-9b7aa09f vs 20261127-120044-eafe0f29) |
| Current vs 26 Nov batch | `results/comparisons/2026-11-27_batch_26nov_vs_27nov/comparison.md` |
| Previous batch (reviewed by the project lead 26 Nov) | `results/sites/20261126-142757-a999fdf0`, sensitivity `20261126-144419-521aa8c0`, copy in `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-26.html` (superseded) |
| Slides (EnBW and Aral Pulse only, 30 Nov batch) | `results/slides/Site_OnePagers_EnBW_Aral_2025_DRAFT_2026-11-30.pptx` (10 one-pagers + sites, CPO, open points; built with `python scripts/slides/build_onepagers.py results/slides/_build/base_op.pptx results/slides/_build/base.pptx results/slides/_build/charts <out> --batch results/sites/20261130-113541-4b9f7f2f --cpo EnBW --cpo "Aral Pulse"`) |
| Batch behind the draft slides of 24 Nov | `results/sites/20261120-153341-dacd1a21` (pre-Aldi workbook; slides in `results/slides/`, built by `scripts/slides/`) |

Older batches: `../ChargeParkSimulator_results_archive/` (moved 2026-11-26, not needed for current work).
