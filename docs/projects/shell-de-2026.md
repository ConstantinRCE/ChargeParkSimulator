# Project: CPO electricity cost benchmark, Germany (2026)

## Status (update at the end of every session)
- **Date:** 2026-12-11
- **Where things are:** work continues on branch `de-cost-model` (renamed from `dashboard-guided` 2026-12-03, pushed; older entries below name the old branch);
  branch `shell-de-2026` deleted 2026-12-02 (fully contained, last commit `68480d1`); `main` is the original and stays as it is (user). Current results and the team share
  copy (`results/share/Charging_Park_Cost_Simulator_2026-12-10_v4.zip`) in `results/LATEST.md`;
  colleagues reproduce with the README steps (fresh-clone test passed 2026-12-02: all 25 sites identical to the committed batch, 0.0).
- **Next (from 2026-12-10):** arrival SOC by use case AND plug-in duration (project lead, from Henrik: longer and highway
  sessions start lower, skewed distribution); the project lead sends a distribution, then implement (recommended input:
  per use case P10 / P50 / P90 plus strength of the link to duration, rank pairing with plug-in time). Still open from before: team to confirm 2026 levies (F15) and the 6 missing 2026 DSO
  sheets (F16); slides only once everything else is final.
- **Done 2026-12-11, country layer (user: the project lead enters the inputs of another country himself):** no code
  change needed for a new country or client. `python -m chargepark new-project <name>` copies `projects/_template/`
  (commented config that `extends` the base, empty site workbook, grid tariff CSV, use case CSV); `python -m chargepark
  check --config ..` reads every input and builds every site without simulating (ERROR / WARN / OK). Country wording
  of the dashboard from config `country` (name, day-ahead source, grid fee source, holidays, register overrides by tag);
  grid fee model `components` (fixed, annual peak, contracted capacity, monthly peaks, energy; per grid operator and
  year); taxes as bands or fixed EUR per connection, labels in config; provided cost split in config
  (`sensitivity.reported_cost_shares`); `_replace: true` replaces a base dict in a project config. Guide:
  `docs/new_country.md`. German results unchanged: batch and year comparison rerun, max difference 0.0 in every file;
  dashboard text differs only in wording (levy names, source lines). End-to-end test with a made-up second country
  (2 sites, components tariffs, banded energy tax): check, sites, sensitivity and dashboard ran, 0 errors / NaN.
- **Done 2026-12-11, team feedback for the next iteration (load management and dashboard polish):** dynamic load
  management limit is now a share of the grid connection, never above it (`sites.dlm_fraction`, 100 % = base; before
  `grid_cap_fraction_all` x installed power, which could exceed the connection); grid connection 90 % / 100 % of installed
  cabinet power for every site (`sites.grid_connection_factor_all`, floor at the largest cabinet kept) as own lever and as
  buttons in the load management card, limit steps 10 to 90 % on all three connections, sharing rules on the base
  connection only; metering fee and metering points out of the sensitivity. Dashboard: F1 source "in line with internal
  data", F6 / F7 out of the register, PPA wording "fixed price for the agreed offtake, fixed for a certain time period"
  (model unchanged: solar-shaped offtake), no data-gap text in step 1, no arrival column and no recorded-months note in
  step 2, billed 15-minute peak in step 4, no metering fee in step 5. Base case unchanged (batch and years kept).
  Sensitivity `results/sensitivity/20261211-114308-92fe4b2b` (56 batches, 30 runs): ALL base 229.3; limit 10 / 50 / 90 %
  of the connection 191.6 / 217.7 / 228.0 EUR/MWh, 49.4 / 2.9 / 0.35 % not delivered; connection 90 % / 100 % +1.9 / +2.2;
  sessions x0.75 / x1.5 +7.3 / -8.5; published arrival SOC +2.3; DA ±25.3. 10 Dec sensitivity archived. Dashboard rebuilt
  (committed without the slide master). Share copies v5 (not pushed): `results/share/Charging_Park_Cost_Simulator_2026-12-11_v5`
  (internal, all strategies, changes note vs v4) and `..._v5_preliminary` (user: for preliminary sharing with the
  project's counterpart while the PPA terms are not confirmed; built with `dashboard --no-ppa`: PPA strategies and PPA
  prices left out of the embedded data and every PPA wording conditional; readme instead of a changes note). v4 archived.
  Open: slides (still old load management and metering items).
- **Done 2026-12-10, grid connection by site size (project lead after talking to Henrik; Pfalzwerke and EnBW data):** summing
  outlet power was wrong. Cabinets per power class = ceil(outlets / 2), never across classes; installed power P = cabinet
  power; cap = MIN(P; MAX(factor x P; largest cabinet)), factor 1.00 / 0.75 / 0.65 for 1 / 2 / 3+ cabinets
  (`sites.grid_connection`; replaces the shares by use case; use case still sets the SOC profile). Sensitivity `grid_cap`
  = share x cabinet power, no floor. Not modelled: per-cabinet power sharing between its two outlets (only the site cap).
  Batch `results/sites/20261210-150328-214ae3c2`, years `results/years/20261210-151202-214ae3c2`, sensitivity
  `results/sensitivity/20261210-151202-ff9dcbec`, comparison `results/comparisons/2026-12-10_grid_connection_by_cabinets/`.
  Caps 34,676 -> 18,036 kW; spot ALL 232.1 -> 229.3 EUR/MWh, not delivered 0.1 -> 0.2 %; large sites unchanged, 1 to 4
  cabinets 3 to 27 EUR/MWh cheaper (EWEGO_004 358.5 -> 332.0), up to 2.2 % not delivered; 2025 / 2026 ALL 227.1 / 241.7.
  Dashboard rebuilt (cabinets, formula per site, glossary). Previous runs archived. Share copy
  `results/share/Charging_Park_Cost_Simulator_2026-12-10_v4.zip` (changes note vs v3), pushed; v3 archived. Slides not rebuilt.
- **Done 2026-12-09, sanity check and assumptions closed (user):** full check of batch, sensitivity and share copy (tests pass, headless render clean, components add up, levies recomputed by hand, headline figures consistent). User confirmed all assumptions: F6 (metering fee 0), F11, F12, F13 kept as they are; F5, F7, F9, F10, F14, F15, F16, F18 confirmed; F4 / F8 do not appear (all 25 sites have session lists). Dashboard register: every entry now "agreed", empty sections hidden, tooltips reworded; `batch.py` summary text no longer says PLACEHOLDER. Share copy `results/share/Charging_Park_Cost_Simulator_2026-12-09_v3.zip` (no figure changes; v2 archived). Known weak spots, not changed: ALDI_005 / ALDI_001 / ALDI_003 / EWEGO_004 have 11 / 10 / 8 / 4 months rebuilt (F7); small 2-charger sites sit at their grid limit. Slides still show old hedge prices and wording (rebuild later). No open inputs left.
- **Done 2026-12-08, EEX quarterly hedge prices and 'supplier service fee' (team feedback, user):** quarterly peak hedge
  prices for 2025 and 2026 now from the EEX quarterly futures (config `sourcing` forward and `year_compare` 2026, central,
  low, high; transaction cost 0.5 separate; PPA, day-ahead, service fee, sell-back, hedge shares and neutral unchanged).
  The cost item formerly named after the expert source is 'supplier service fee' everywhere (dashboard, summaries, slide
  builder, docs; never the old name, see memory). Reruns: batch `results/sites/20261208-144539-ea23f958`, years
  `results/years/20261208-144819-ea23f958`, sensitivity `results/sensitivity/20261208-153444-11e85f1f`: spot identical,
  hedges 0.03 to 0.29 EUR/MWh cheaper (ALL 2025: seasonal +1.09 -> +0.97; 2026 hedge minus spot: seasonal -7.56 -> -7.40,
  winter -6.22 -> -5.90). Sensitivity summary and cost-share plot say 'reported actual' instead of the former wording.
  Share copy `results/share/Charging_Park_Cost_Simulator_2026-12-08_v2.zip` (changes note), pushed (19d7197); old runs, quick runs and the
  first 2026-12-08 copy archived. **Slides NOT rebuilt** (user: work on them later); the weekly deck still shows the old
  hedge prices and wording.
- **Done 2026-12-08, dynamic load management and utilization (user, after the weekly):** site selection shows use case and
  utilization per site (map panel and list). Step 4 "Grid connection" became "Dynamic load management": limit slider 10 to
  100 % in 10 % steps plus 75 % (same share for every site; "by use case" = base), sharing rule equal share (base) /
  proportional / first come first served, table of the three rules at the selected limit. Config: sensitivity parameters may
  carry `also`, `variant_of`, `base_scenario` (rules as variants of grid_cap, kept out of the tornado). Sensitivity
  `results/sensitivity/20261208-131216-9ee6d7e9` (45 batches, 64 min; identical to the 3 Dec run on all common rows). ALL:
  10 % 208.3 EUR/MWh, 12.5 % not delivered; 20 % 221.0, 2.6 %; 100 % 234.0. The rule changes cost by at most 0.1 EUR/MWh
  and energy not delivered by at most 0.25 pp: the limit matters, the rule hardly. Share copy
  `results/share/Charging_Park_Cost_Simulator_2026-12-08.zip` (changes vs v4), not pushed; v4 and the 3 Dec sensitivity
  archived. Possible next: charging speed impact of the limit (share of sessions throttled, minutes added; needs a batch rerun).
- **Done 2026-12-07, slides for the weekly (2026-12-08):** `results/slides/Cost_Benchmark_25_sites_Sensitivity_PriceYear_2026-12-08.pptx`, 32 slides from `scripts/slides/build_onepagers.py` (new options `--sensitivity`, `--years`, `--date`): 25 one-pagers, all sites, CPOs, 3 sensitivity slides (tornado: day-ahead ±30 % -25 / +25, grid connection 20 / 100 % -11.1 / +2.0, sessions -25 / +50 % +7.3 / -7.7 EUR/MWh; grid connection: smaller stays cheaper even at 350 EUR/MWh lost margin (F12), a service-level choice; sessions and day-ahead level per strategy: hedges cut the ±25 swing to ±16 to 20), price year 2025 vs 2026 (DA base 89 -> 125 EUR/MWh Jan-Nov, total 229.8 -> 244.0, every hedge saves 6 to 12 in 2026), open points F1 to F18 aligned with the dashboard register (supplier fee now F13 on the one-pagers). Wording: 'session list' instead of 'metered'. Sensitivity slides light up the 'Sensitivities and Implications' tab. EnBW/Aral draft archived.
- **Done 2026-12-04, 2026 DSO check:** grid operator of all 25 sites confirmed by coordinates (VNBdigital, MS and NS): all match the
  workbook. Seven more 2026 price sheets read (Leipzig, EWE NETZ, Regionetz, Froendenberg Wickede, Osterholz, Sangerhausen,
  Neu-Isenburg): now 16 from sheets, 6 from the BNetzA list (hosts refuse automated downloads: Stuttgart Netze, Westnetz,
  E.DIS, Syna, Bayernwerk; TraveNetz unreachable). All 16 sheets confirm the BNetzA >= 2,500 h pair except SWK. Rerun
  `results/years/20261204-114751-a584da6c`: ALL 244.1 -> 244.0; ENBW_003 -4.1, ENBW_004 +4.3, EWEGO_001 -1.2, EWEGO_005 -10.6.
  Share copy v4 (pushed) with these figures; v3 archived.
- **Done 2026-12-04, share copy v3 (pushed):** `results/share/Charging_Park_Cost_Simulator_2026-12-04_v3.zip` (dashboard with the
  2025 vs 2026 comparison, without the slide master; changes note vs v2; v2 archived).
- **Done 2026-12-04, 2025 vs 2026 (G8, user: same calculation for 2026 with 2026 spot prices, comparison up to November in
  the sensitivity part):** user agreed: prices to 30 Nov, levies and DSO tariffs looked up, 2025 load shifted 364 days.
  Inputs: `data/prices/DA_2026_15min_Germany_SMARD.nc` + `pv_profile_2026_15min.csv` (Energy-Charts API = SMARD data,
  `scripts/fetch_energy_charts.py`; equal to the workbook TS_2026 to 19 Nov); levies 2026 in config (offshore 0.941, KWKG
  0.446, surcharge 1.559 / 0.05, tax 2.05, concession 0.11; F15); `data/grid_fees/dso_tariffs_2026.csv`
  (`scripts/grid_fees_2026.py`: 16 DSOs from 2026 price sheets, 6 from the BNetzA list with the < 2,500 h pair scaled; F16);
  hedge / PPA 2026 from the workbook (Cal-26 peak 94.4 x 2025 shape, PPA 44.96; F18). New `yearcompare.py`, command
  `years`, run `results/years/20261204-114751-a584da6c`, dashboard step 4 "Price year" (F15 to F18 in the register).
  Result, Jan-Nov, day-ahead only: ALL 229.8 -> 244.0 EUR/MWh (+14.2: commodity +31.7, grid fees -20.4 (federal subsidy on
  transmission fees), levies +2.9); CPOs +5 (Ionity) to +22 (EnBW); sites -19 (ARAL_003) to +44 (ARAL_002, BS|NETZ raised
  its capacity price below 2,500 h). Hedging: 2025 seasonal +0.6, 2026 every strategy cheaper (seasonal -7.6, PPA 20 % +
  seasonal -10.4), mostly from Q4 2026 (DA peak Oct-Nov 234 vs forward 120 EUR/MWh).
- **Done 2026-12-03, end of day:** PowerPoint export per graph on the local slide master `data/templates/ShellxP3_Slide_Master.pptx` (config `dashboard.export`; chart slide + native table slides; master never in git: committed dashboards and share copies are built without it, the local dashboard.html with it stays uncommitted). Input sections renamed "Step 1: ..." to "Step 5: ..."; "PPA" in the terms list. Dashboard and share copy v2 rebuilt in place (same results) and pushed.
- **Done 2026-12-03, share copy v2:** `results/share/Charging_Park_Cost_Simulator_2026-12-03_v2.zip` (hedging strategies, P3 look, brand colours per operator; first 3 Dec copy archived).
- **Done 2026-12-03, hedging strategies:** set-up from the sourcing workbook v2.1 (`data/sensitivities/`, kept local, gitignored): peak hedges on expected peak-hour energy (C1-00, C1-W50, C1-S150), PV-PPA 20 / 30 % plus peak hedge (C2-00, C2-W50, C2-30H), price ranges O1 to O7 per run, priced per portfolio (G7) with robustness ALL excl. ENBW_001. Batch 20261203-130807-a584da6c, sensitivity 20261203-135009-777a39db. ALL: every hedge costs more than day-ahead in 2025 (seasonal +1.09, winter +0.49, PPA 20 % + seasonal +2.15 EUR/MWh); ranges cross zero. Open: 2026 price block (G8, later per project lead); confirm hedge share = share of peak-hour energy (F14); supplier terms (F13).
- **Done 2026-12-03, share copy:** `results/share/Charging_Park_Cost_Simulator_2026-12-03.zip` (dashboard of batch 20261203-114756-1dc6eeb0 with changes note vs v3; v3 archived). Slides stay as they are until everything else is final (user).
- **Done 2026-12-03, grid connection by use case (branch `dashboard-guided`):** user agreed highway 75 %, urban 60 %, destination
  50 % of installed DC power (`sites.grid_cap_fraction_by_use_case`, F1). Basis: grid cap sensitivity by use case (energy not delivered
  at 40 / 50 / 75 %: highway 0.03 / 0.01 / 0.00 %, urban 0.41 / 0.11 / 0.01 %, destination 1.14 / 0.48 / 0.09 %; smaller is always
  cheaper even at 350 EUR/MWh lost energy, so a service-level choice; site size matters more than use case). Effect vs 75 % for all:
  spot ALL 233.9 -> 232.6 EUR/MWh; 12 sites change, e.g. ALDI_003 314.6 -> 291.4, EWEGO_002 353.6 -> 327.4, ALDI_002 261.3 -> 248.1;
  energy not delivered: destination 1.3 % mean, up to 5.5 % at the 2-charger Aldi sites (ALDI_001 / ALDI_003), urban up to 0.8 %.
  Sensitivity `grid_cap` now gives every site the same share (`grid_cap_fraction_all`: 20 / 40 / 50 / 60 / 75 / 100 %); the dashboard
  shows the base at its effective share (portfolio 66 %). Batch 20261203-114756-1dc6eeb0, sensitivity 20261203-115027-727121c0,
  `results/comparisons/2026-12-03_gridcap_by_use_case/`.
- **Done 2026-12-03, fix: copies queue for a free charger (branch `dashboard-guided`):** sessions added as copies (months before
  opening raised to the Charging Radar level, `demand_scale` above 1 in the utilization sensitivity) could charge on a busy charger,
  so uncapped peaks reached 150 to 200 % of installed power at ALDI_001 / ALDI_003. Copies now wait up to 15 min like modelled
  sessions, else they are lost; recorded sessions unchanged. `demand_scale` below 1 now thins, above 1 keeps every session plus
  Poisson(scale - 1) copies. ALDI_001 / ALDI_003 sessions -66 / -22 (+0.6 / +0.5 EUR/MWh), other sites identical, spot ALL 233.9.
  Remaining: the recorded lists of ALDI_001 / ALDI_003 still have 113 / 30 sessions above the 2 modelled chargers (donor days of
  Nov / Sep repeated), uncapped peak 132 % of installed: possibly more outlets than chargers. Batch 20261203-111333-56ec1ef0,
  sensitivity 20261203-111634-1d710e41.
- **Done 2026-12-03, dashboard comments and destination use case (branch `dashboard-guided`):** monthly session bars shown as is
  (no light part, legend or per-month notes; source note and F7 still explain the filling); session list badges removed (one source);
  no grid connection waiting text left on the dashboard (the EnBW/Aral slide draft keeps it until rebuilt). Third use case
  `destination` (user approved the rule): highway unchanged; destination = known retail / leisure host (five Aldi Süd stores) or
  shop-hours pattern (Sunday < 12 %, night 22-06 h < 3 % of sessions): ENBW_002, ARAL_004, EWEGO_004; urban = the rest.
  7 highway, 8 destination, 10 urban. Destination uses the study's non-highway values, so no result changes; criteria per
  site on the dashboard (step 2); `departure_soc.csv` rerun with the destination group (base: departure 80 % mean, 62 % above 80 %).
- **Done 2026-12-03, months before opening at the Charging Radar level (branch `dashboard-guided`):** check against Charging Radar DC
  Jan to Oct 2026 (no 2026 session lists, no energy anywhere): today's ALDI_002 / ALDI_004 rebuild within +5 / +14 %, but the months
  filled before opening from ramp-up months were 14 to 49 % low (ALDI_001 -31, ALDI_003 -49, ALDI_005 -14 %; EWEGO_004 about 6 vs
  16 per day). User: least uncertainty, so those months now take sessions per day from the site's Charging Radar month (demand sheet,
  later CR window) with start and plug-in times of recorded days (`session_data.opening_level_from_demand`); applies to filled months
  before the first usable month. Total EUR/MWh: ALDI_001 234 -> 222, ALDI_003 353 -> 314, ALDI_005 316 -> 308, EWEGO_004 365 -> 358,
  ENBW_002 218 -> 219 (sessions +6 %), ENBW_004 and EWEGO_001 Jan about 0; spot ALL 233.5 -> 233.9 (energy +1.5 %). Batch
  20261203-100555-8363a04c, sensitivity 20261203-101100-0c20769d, `results/comparisons/2026-12-03_opening_level_cr/`. Plug-in times
  stay those of the lists (CR averages 3 to 16 min longer). EWEGO_004 now shows Jan-Apr (CR 2026, 16 to 19 per day) above its
  recorded May-Aug ramp-up (7 to 11), ALDI_003 Sep (opening month, 2.7) below the filled months.
- **Done 2026-12-03, user decisions on the open points (branch `dashboard-guided`):** (1) months before opening stay filled
  (harmonized full year for every CPO); (2) value per MWh not delivered: 350 EUR/MWh lost charging margin, assistant's
  recommendation, placeholder F12 (`sensitivity.lost_energy_value_eur_mwh`; dashboard preset, two columns in `sensitivity_buckets.csv`);
  (3) arrival battery level stays (25 % median), modify later if needed; (6) session lists are Charging Radar records (confirmed;
  dashboard says "session list", no longer "metered"); grid connection 75 % is final (F1), wording that waits for the real size to be
  removed the same day (dashboard, slide generator, run summaries, docs). ALDI_002 Jan-Jul and ALDI_004 Jan-Aug (Charging Radar DC below 50 % of the list, sessions of an
  earlier station) rebuilt from Aug-Sep / Sep-Oct: sessions +9 / +21 %, total EUR/MWh 274 -> 261 / 255 -> 240, Aldi 271 -> 259,
  spot ALL 234.0 -> 233.5; other 23 sites identical. Batch 20261203-092406-919c115d, sensitivity 20261203-092641-f7020d97,
  `results/comparisons/2026-12-03_aldi_early_months/`. Every list is 4 to 17 % above the Charging Radar DC count (cause unknown, kept).
  Next today: hedging strategies from a new expert interview.
- **Done 2026-12-02, new base case (branch `dashboard-guided`, pushed):** user's approach: departure SOC from the plug-in time
  (Monte Carlo arrival SOC, no 80 % stop), compared with the published study, not fitted ("modifications later if needed"). Batch
  20261202-191652-db1f545f (replaced by 20261202-231859-628f03bc, see below), sensitivity 20261202-192137-6d1beb4e (combined from three runs, base identical). Spot, ALL 237.5 -> 234.0
  EUR/MWh, energy +16.6 %, cost +14.8 %; `results/comparisons/2026-12-02_departure_from_plugin_time/`. Energy probably high (arrival
  25 % vs 32 to 33 %). EnBW / Aral slides rebuilt on the new base (below).
  Dashboard and sensitivity compare only the base case and the published study (user, 2026-12-02): step 2 = levels, step 3 =
  assumption range 234 to 236 EUR/MWh, step 4 = published arrival level, no stop (+1.9 EUR/MWh, energy -10.8 %, cost -10.0 %). Use case
  scenario, previous base (stop 80 %) and less energy dropped from the comparison, profiles kept in config.yaml; the run
  with all of them is in the archive (`sensitivity/20261202-192137-6d1beb4e_all_soc_scenarios`).
- **Done 2026-12-02, reference run rule and rebuild (branch `dashboard-guided`, pushed):** the simulated year shown per site (dashboard site
  pages, one-pagers) is now the one with total cost per MWh closest to the median (`montecarlo.reference_run`; before: energy purchase
  cost only, grid peaks ignored). Batch 20261202-231859-628f03bc: P50, operator and portfolio values unchanged (0.0), so the sensitivity
  stays; site figures move by up to 14 EUR/MWh (EWEGO_004 381.6 -> 367.2, ARAL_002 239.0 -> 234.2), all 25 sites now inside P10 to P90.
  `departure_soc.csv` refreshed (at most 0.5 points). EnBW / Aral slides rebuilt: `Site_OnePagers_EnBW_Aral_2025_DRAFT_2026-12-02.pptx` (13 slides,
  30 Nov deck in the archive). Share copy v3 (v2 in the archive).
- **Done 2026-12-02, share copy v2 and workspace clean-up (branch `dashboard-guided`, pushed):** older share copies and the 30 Nov grid
  cap comparison to the archive; `sessions_metered.csv` and `sourcing_quarters.csv` per site out of git (rebuilt by `sites`); generated
  `data/processed/`, unused code and styles removed. No results changed.
- **Done 2026-12-02, dashboard clean-up (branch `dashboard-guided`, pushed):** step 2 in five numbered sections, battery card
  with one table (base case, study) and details folded away; step 4 opens on the ranking and shows one input
  at a time; assumption range next to the likely range in step 3; portfolio month bars split into recorded and filled.
  No results changed.
- **Done 2026-12-02, site bias (branch `dashboard-guided`, pushed):** comment on a SOC window per site type.
  Steps 1, 2, 4 agreed with the user; no metered kWh available. Done: site use case (7 highway, 18 urban, approved
  2026-12-02; criteria per site on the dashboard), SOC profiles per use case from a published KIT / EnBW study, sensitivity parameter `soc` (`docs/model.md`,
  Arrival SOC and target by use case). Base case unchanged (checked 0.0 on 3 sites).
  Sensitivity 20261202-174543-affa1ce2 = SOC scenarios incl. `mixed_target` (run 2026-12-02) + the other scenarios of 20261202-150014-383f9379
  (base case identical to 0.0, so combined instead of rerun: low memory). Spot, ALL, EUR/MWh vs base 237.5: published +0.2 (energy -2.8 %, cost -2.7 %),
  less energy +6.0 (energy -24 %, cost -22 %), more energy -2.6 (energy +11 %, cost +10 %). Mixed target (option C) -0.8 EUR/MWh, energy +0.1 %, cost -0.2 %.
  Superseded the same day by the new base case above.
  Dashboard rebuilt on the same results: use case per site, card "Battery level by use case" (model vs published), likely-range text.
- **Done 2026-12-02, session lists (branch `dashboard-guided`, pushed):** session lists for
  Ionity, EWE Go and Aldi received and used the same way as EnBW and Aral (60 min cap, gap rule);
  no site has synthetic sessions any more, F4 and F8 no longer apply (hidden on the dashboard).
  Months before a site opened are filled from its first months (`fill_empty_months`, decided
  by the assistant to keep the full-year basis, user to confirm): ALDI_001 Jan-Oct from Nov, ALDI_003
  Jan-Aug from Sep, ALDI_005 Jan-Nov from Dec, EWEGO_004 Jan-Apr from May. EWEGO_005 Jan-Apr are
  AC sessions (Charging Radar): rebuilt from May. EnBW and Aral unchanged to 0.0.
  Spot EUR/MWh: ALL 237.3 -> 237.5, Aldi 265.5 -> 282.2, EWE Go 253.2 -> 251.3, Ionity 236.5 -> 236.2
  (`results/comparisons/2026-12-02_session_lists_all_sites/`). Open: origin of the lists and the AC sessions at
  ALDI_002 / ALDI_004 (`docs/model.md`, Metered session data).
- **Done 2026-12-02, later (branch `dashboard-guided`, pushed):** dashboard comments:
  SVG and CSV export on every graph, EUR/MWh label on the day-ahead chart in step 2, wording
  in the P3 style (component "Energy" is now "Commodity"), operator legend on the site
  benchmark, fix: the 20 % point of the grid connection charts was off the chart. Same batch
  and sensitivity, no model numbers changed. New share copy of 2 Dec; the 30 Nov v2 copy
  moved to the archive.
- **Done 2026-12-02 (branch `dashboard-guided`, pushed):** ENBW_001 Mar to May 2025
  closed as a documented limitation (user): the 16 chargers stay; 237 of 63,537 sessions
  (0.4 %) above capacity, 236 of them Mar to May (`docs/model.md`). The ENBW_001,
  ARAL_001 and ENBW_002 demand corrections in `apply_cr_checks.py` are marked superseded by the metered
  data (kept as Charging Radar reference and for `--synthetic-sessions`; workbook and
  results unchanged). Stale result pointers in this block removed.
- **Done 2026-12-01, late (branch `dashboard-guided`):** title "Charging Park Cost
  Simulator"; F1 to F3 agreed (F1 75 % baseline confirmed by the user, F2 via Monte Carlo,
  F3 no registration weights); "modelled results" and "F-numbers match the slides" removed;
  manual month replacements dropped (user: only months without usable data are filled):
  ENBW_001 keeps Mar-May metered data (25 outlets then), 223.6 EUR/MWh (was 227.3),
  237 sessions above the 16 modelled chargers; ARAL_001 Jan kept; portfolio 237.3 EUR/MWh.
  Step 4: compare with another site, operator or the portfolio. Batch
  20261201-174552-017a8f90, sensitivity 20261201-174759-a7e85ad1.
- **Done 2026-12-01, evening (branch `dashboard-guided`):** user's review of the guided view:
  map of the stations on the start page (offline outline, CR coordinates), no downloads /
  print / footer, plug-in time capped at 60 min (HPC; cost effect at most 2.6 EUR/MWh per
  site, portfolio unchanged at 238.1), gap months may be downtime or maintenance, sites
  named by city, 20 % grid connection added (portfolio 226.2 EUR/MWh, 1.9 % energy not
  delivered; ARAL_003 26 %), comparison chart cost vs. utilization / size back, Monte Carlo
  and P10-P90 explained, Fastned public data named, step 4 renamed "Sensitivity analysis
  and hedging strategies" with a sticky side panel, "client" replaced by "provided data".
  Batch 20261201-170355-25ded824, sensitivity 20261201-170552-f65cb477.
- **Done 2026-12-01 (branch `dashboard-guided`, pushed):** dashboard redesigned as a
  guided view (choose, inputs, results, what if), every card explained, grid connection
  trade-off card with a value per MWh not delivered, clearer tornado; the tabbed dashboard
  was retired (user agreed to drop its remaining extras). Next on that branch: clean up
  unused files and data (done the same day: superseded runs and per-site parquet files out
  of git and into the archive folder, generated `data/processed/` and the unused 2026 price
  file removed, prototype and old ENBW_001 slide script deleted, dashboard data trimmed to
  what the page shows), then push it as a new GitHub branch.
- **Done 2026-12-01:** grid connection sensitivity as asked by the project lead (40 / 50 /
  75 base / 100 % of installed) and a compact output: `sensitivity_buckets.csv` (per
  parameter: base and every value; ALL, CPO, site; commodity, service fee, grid fees,
  taxes and levies, total, EUR/MWh, change vs base, energy not delivered) and the same
  table as a card on the dashboard Sensitivity tab (parameter selector, CSV download).
  Sensitivity 20261201-135119-bf3632f4. ALL: 40 % 234.4 (-3.7), 50 % 236.1 (-1.9),
  75 % 238.1, 100 % 238.9 (+0.8) EUR/MWh; energy not delivered 0.24 / 0.07 / 0.01 / 0 %.
  Sites with 8+ chargers: no effect. 2-charger sites: -25 to -77 EUR/MWh at 40 % with
  4 to 7 % energy not delivered, and +13 to +25 at 100 %. The model gives energy not
  delivered no value (no lost margin), so the trade-off the lead describes needs a value
  per MWh not delivered (open).
- **Current results:** see `results/LATEST.md`.
- **Done 2026-11-30 (late):** ARAL_001 Jan-Feb added to `replace_months` (from Mar days;
  metered 29 / 27 per day vs 60 to 100 in the rest of the year, site split in CR then).
  Aral Pulse 235.6 -> 234.4, ALL 238.6 -> 238.1 EUR/MWh vs the first 30 Nov share copy.
- **Done 2026-11-30 (evening):** gap filling for metered session lists (user decision):
  months below the CR gap threshold and `replace_months` (ENBW_001 Mar-Jun from Feb and Jul,
  as the CR decision of 26 Nov) take the sessions of random metered days of the same day
  type from the donor months (`metered.py fill_months`, `sites.session_data.fill_gaps`).
  Rebuilt: ENBW_001 Mar-Jun (metered 296/245/251/2 -> about 150/day), ENBW_002 Jan-Feb
  (pre-opening, from Mar), ENBW_004 Jan (from Feb), ARAL_001 Feb (superseded: Jan-Feb from Mar, see below). ENBW_001 sessions over capacity 843 -> 0. EnBW
  spot 230.2 -> 229.7, ALL 238.5 -> 238.3 EUR/MWh. Dashboard and slides mark these months
  (light bars, notes, F7).
- **Done 2026-11-30 (later):** CR gap months reviewed against the raw exports (see
  "Charging Radar check"): EWEGO_001 Jan 2025 now the mean of CR Dec 2024 and Feb 2025
  (`scripts/apply_cr_checks.py`, NEIGHBOURS). Effect: EWE Go spot 254.6 -> 253.9, ALL
  238.6 -> 238.5 EUR/MWh; other sites identical. The 30 Nov share copy stays on the 11:35
  batch (superseded; new copy at the user's call).
- **Done 2026-11-30:** placeholder grid cap (`sites.grid_cap_fraction_of_installed`, F1)
  raised from 50 % to 75 % of installed DC kW at the user's request; sensitivity grid cap
  values then 0.3, 0.5, 0.6, 0.9, 1.0 (now 0.4, 0.5, 1.0, see 2026-12-01). Effect vs 27 Nov (full batch): portfolio total
  EUR/MWh 234 -> 236 (+1 %), all via grid fees (104 -> 106); energy unchanged. Hits the
  small sites whose peak sat at the old cap: peak +50 %, total EUR/MWh +14 to +17 % at
  ENBW_003, ARAL_003, EWEGO_002, +6 to +9 % at ALDI_001/003, ENBW_004; large sites
  unchanged (peak below 50 % already). Portfolio cost shares (spot): grid 44.5 % vs client
  actual 37.9 % (was 44.0 %). Comparison in
  `results/comparisons/2026-11-30_gridcap_50_vs_75/`. Share copy
  `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-30.zip` (with a changes note;
  size correlations now chargers -0.62, installed kW -0.67, full-load hours -0.84).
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
  (Findings on the 50 % cap; with the 75 % cap from 30 Nov the 2-charger sites peak higher.)
  In share copy `results/share/CPO_cost_benchmark_DE_dashboard_2026-11-27_v2.zip`.
- **Git:** work pushed 2026-11-27 to branch `shell-de-2026` on GitHub
  (ConstantinRCE/ChargeParkSimulator, public; user has write access since 27 Nov) for the
  project lead to review (branch deleted 2026-12-02; its commits are in `dashboard-guided`). `main` is the original and
  stays as it is: no merge, no pull request into it (user, 2026-12-02). Raw client files
  (`data/client input/`, `data/templates/`) stay out of git.
- **Open with the client:** voltage level per site (all modelled at MS), metering fees,
  actual forward/hedge prices, handling fee, PPA plans for 2027. ENBW_001 charger count in
  spring 2025 (22 sessions at once on 16 chargers in the workbook).
- **Share copy:** see `results/LATEST.md`.
- **Slides 2026-11-30:** one-pagers for the 10 EnBW and Aral Pulse sites (metered sessions)
  plus sites, CPO and open-points slides on those 10, from batch 20261130-113541-4b9f7f2f:
  `results/slides/Site_OnePagers_EnBW_Aral_2025_DRAFT_2026-11-30.pptx`. Generator
  `scripts/slides/build_onepagers.py` now takes `--batch` and `--cpo`; cost basis = dashboard
  baseline (day-ahead + supplier service fee); F1 to F11 as on the dashboard; levies grey.
  Ionity, EWE Go, Aldi slides: lists arrived 2026-12-02 (same command with their `--cpo`).
- **Outputs in git (2026-11-30, user's request):** `results/` stays in `.gitignore`; the
  30 Nov batch, sensitivity, comparison, share copy, EnBW/Aral deck, `results/slides/_build/`
  and `results/LATEST.md` were force-added (`git add -f`). The GitHub repo is public.
- **Next:** hedging strategies (expert interview, 2026-12-03); team feedback on the 2026-12-03 share copy; slides only once everything else is final,
  after further iterations (user, 2026-12-02): EnBW / Aral draft matches the current batch, Ionity, EWE Go, Aldi not started.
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
From the team lead's table (`data/taxes_levies/levy_rates_2025_team_table.png`):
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
- EWEGO_001 (2026-11-30, user decision): Jan 2025 is a CR data gap (11.5 sessions/day,
  median about 41). The model's gap rule found no month before January in the 2025
  table and used Feb alone (16.5); now the mean of CR Dec 2024 (27.2) and Feb 2025
  (16.5) = 21.9 sessions/day, 30.7 min. Raw CR check 2026-11-30: no other month is
  missing in any site's window except EWEGO_005 Jul 2026 (above); low months are
  filled by the model (IONITY_005 Jul, ALDI_005 Nov opening month).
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
  for many hours (grid connection 75 % of installed for every site, agreed assumption since 2026-12-03).
- "Seasonal hedge + PPA" is cheapest only because of the placeholder PPA price
  (70 EUR/MWh); consider hiding it from client material.

## Slides
Current deck: EnBW and Aral one-pagers (`results/slides/`, see `results/LATEST.md`),
built by `scripts/slides/build_onepagers.py` (+ `pack.py`) from any batch and CPO
selection, using the template extracts in `results/slides/_build/` (from the client
template in `data/templates/`, local only). The 24 Nov drafts and the ENBW_001
deep-dive script (`build_slides.py`) were retired on 2026-12-01 (archive folder).
