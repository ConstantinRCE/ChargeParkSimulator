# Project: CPO electricity cost benchmark, Germany (2026)

## Status (update at the end of every session)
- **Date:** 2026-11-27
- **Current results:** see `results/LATEST.md` (batch 20261127-123406-9cdd15e6 with metered
  sessions for EnBW and Aral, sensitivity and dashboard on the same base).
- **Done 2026-11-27:** metered session lists for EnBW and Aral Pulse (`sites.session_data`,
  `metered.py`) replace the synthetic sessions for those 10 sites; synthetic plug-in time
  spread calibrated on them (cv 0.6 -> 0.95, min 5 -> 1 min); dashboard wording for metered
  sites; `scripts/compare_batches.py`. Synthetic vs metered on the same 10 sites: energy
  -9 %, total cost -8 %, total EUR/MWh +2 % (shorter, more varied plug-in times; ENBW_002
  Leipzig -38 % because real 2025 is below the shifted CR window; ENBW_001 Mar to May
  doubling and June outage are real). Full portfolio vs 26 Nov batch: energy -9 %, cost
  -8 %, EUR/MWh +1 %.
- **Project lead feedback 2026-11-27:** cost vs utilization / size chart added (Summary tab,
  portfolio and CPO view). Findings: utilization rank corr. -0.57 with total EUR/MWh, all via
  grid fees (energy price 0.10); size -0.53 to -0.58, explained by full-load hours (-0.79):
  peak / installed kW 0.50 at 2-charger sites (= placeholder grid cap) vs 0.26 at 8 to 24.
  In share copy `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-27_v2.zip`.
- **Git:** local branch `shell-de-2026` created for the project lead, push refused (403):
  GitHub user rorobert13 has read-only access to ConstantinRCE/ChargeParkSimulator (public
  repo). Waiting for a collaborator invite; then `git push -u origin shell-de-2026`
  (branch must first be moved to the current main: `git branch -f shell-de-2026 main`).
- **Open with the client:** session lists for Ionity, EWE Go, Aldi; grid connection size per
  site (F1, largest driver), voltage level per site (all modelled at MS), metering fees,
  actual forward/hedge prices, handling fee, PPA plans for 2027. ENBW_001 charger count in
  spring 2025 (22 sessions at once on 16 chargers in the workbook).
- **Share copy:** `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-27.html` / `.zip`
  (with a changes note), made 2026-11-27 for the project lead.
- **Next:** process the project lead's feedback on the 27 Nov dashboard;
  slides updated from the current batch (scripts in `scripts/slides/`, still pointing at
  the 20 Nov batch); consider removing the ENBW_001 / ARAL_001 CR corrections from
  `apply_cr_checks.py` notes now that metered data supersedes them.
- **Later (remind the user when NL / UK or another project starts):**
  4. country layer (grid fee and levy modules per country, holidays, price source,
     wording; config key `country`) and a project folder per engagement
     (`projects/<name>/config.yaml`, workbook, scripts; results under `results/<project>/`);
     move CLIENT_SHARES and strategy naming into the project config.
  5. one reusable Charging Radar command (CR export + site list -> demand sheet +
     check report), replacing `scripts/add_aldi_sites.py` and `scripts/apply_cr_checks.py`.
  6. keep raw client data (CR exports, client mails) out of git; commit only derived
     workbooks and scripts.

## Client setup (kick-off mail, `data/client input/*.pdf`, received 2026-11-25)
- Selected CPOs: EnBW, Aral Pulse, Ionity, EWE Go, Aldi (Allego is in the workbook
  but excluded via `sites.exclude_cpos`).
- Sourcing: fixed-quantity hedges from the client's trading arm, the rest with an
  end-to-end supplier who carries the imbalance risk for a handling fee; hedge up
  to 50 % in winter, much lower in summer (PV, avoid selling back); no PPA in 2026
  (planned 2027); green certificates out of scope.
- The mail says "Q1/Q2 up to 50 %, Q2/Q3 much lower"; modelled as 50 % in Q1 and Q4,
  20 % (PLACEHOLDER) in Q2 and Q3 (agreed 2026-11-26).
- The model strategy mirroring this setup is called `seasonal`, deliberately generic:
  never call it the client's strategy in any output.
- Actual cost split Jan to Sep 2026 (portfolio): commodity 38.8, grid 37.9, taxes and
  levies 21.7, service/green/metering 1.6 % (`CLIENT_SHARES` in `sensitivity.py`).
  `procurement.share_ppa` = 0.

## Taxes and levies 2025 (config `taxes_levies.rates.2025`)
From the team lead's table (`data/taxes_levies/Screenshot 2026-11-20 153102.png`):
electricity tax 2.050, Paragraph 19 StromNEV 1.558 (0.050 above 1 GWh), offshore
0.816, KWKG 0.277, concession fee 0.110 (max. special-contract rate); total 4.811
ct/kWh up to 1 GWh, 3.303 above.

## Site workbook lineage (config `sites.workbook`)
1. `data/sites/EV_charging_park_cost_model_populated.xlsx` (2025-11-20): 25 sites,
   5 each for EnBW, Aral Pulse, Allego, EWE Go, Ionity; year 2025; no
   grid_connection_kw, no arrival profile, no avg_energy_kwh.
2. `..._populated_aldi.xlsx` = 1 + 5 Aldi sites, built by `scripts/add_aldi_sites.py`
   from `data/sites/aldi/20261125_Aldi_CR.xlsx` (70 Aldi Sued locations). No Aldi
   site has a full 2025, so demand = Nov 2025 to Oct 2026 mapped to calendar months,
   priced as 2025; opening month uses days open since the CR creation date.
3. `..._checked.xlsx` (current) = 2 + corrections by `scripts/apply_cr_checks.py`
   (CR exports in `data/sites/<cpo>/`, 2026-11-18/19).

## Charging Radar check (2026-11-26)
Every demand row equals one CR location (DC sessions / calendar days, CR average
duration) and every charger_mix equals the CR DC outlets of Dec 2025 (Aldi Oct
2026), except the corrections below.
- ENBW_001: charger mix was the kick-off example; now CR 10x300;4x400;2x50.
  Mar to May 2025 CR shows 25 DC outlets and about 2x sessions, June an outage:
  Mar to Jun replaced by the mean of Feb and Jul (user decision).
- ARAL_001: CR split the site into two records in Jan/Feb 2025; now summed.
- ENBW_002 (opened Mar 2025), EWEGO_004 (Apr), EWEGO_005 (May): CR Oct 2025 to
  Sep 2026 mapped to calendar months, priced as 2025 (user decision; EWEGO_004
  has no Oct 2026, EWEGO_005 Jul 2026 = mean of neighbours).
- ENBW_005: one of the two EnBW stations at Raststaette Elztal (one per motorway side).
- Utilization in CR does not always match sessions x duration / chargers (charger
  count changes within the year); informational only, the model uses sessions and duration.

## DSO and grid fee check (2026-11-26)
- All tariffs are 2025 MS Jahresleistungspreis pairs from the DSO price sheets.
  BNetzA list differs for Halle, Froendenberg, Kaiserslautern and Neu-Isenburg
  because it repeats 2024 values there; the price sheets were re-read and win.
- Price sheets re-read: Netze BW, EWE NETZ, Halle, Froendenberg, Kaiserslautern,
  Neu-Isenburg. E.DIS, Westnetz and Syna block automated download (>= 2500 h pair
  matches the BNetzA list; pairs consistent at 2500 h).
- DSO per address confirmed from public sources: Glasin = E.DIS (outage report),
  Boetzingen = Netze BW (council minutes 2022; concession re-tender pending),
  Delmenhorst = EWE NETZ (operates the leased Stromnetz Delmenhorst grid),
  Schweich = Westnetz (concession until 2032), Oberhonnefeld-Gierend = Syna
  (EnergyMap plant register). Evidence also in the workbook notes.
- All 25 sites fall below 2500 full-load hours (low-utilisation tariff pair).
- An independent recomputation of grid fees, levies and totals from mc_summary
  matched the model to 0.00 EUR for every site and run (2026-11-26).

## Findings to raise with the client
- About 40 % of hedged energy is sold back under the seasonal strategy: a flat
  24 h block does not fit charging that is near zero at night. A daytime block
  could be added as an option.
- Sites with one large charger get a small placeholder connection and are curtailed
  for many hours; the real grid_connection_kw matters most there.
- "Seasonal hedge + PPA" is cheapest only because of the placeholder PPA price
  (70 EUR/MWh); consider hiding it from client material.

## Slides
Draft decks of 24 Nov in `results/slides/` (not in git), built by
`scripts/slides/build_slides.py` and `build_onepagers.py` (+ `pack.py`) from the
batch 20261120-153341-dacd1a21 and the client template in `data/templates/`.
They still need updating to the current batch, Aldi and the strategies.
