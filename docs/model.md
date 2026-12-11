# Model reference

How the charging park cost model works: inputs, simulation, cost blocks, outputs.
Project-specific facts (client, sites, decisions) are in `docs/projects/`.

## Goal
Estimate the annual electricity procurement cost of a DC HPC charging park from
session data that has NO metered energy. Energy per session is modeled from
sampled vehicle type, arrival SOC and SOC-dependent charging curves, limited by
plug-in duration and by the site grid connection (load management).

## Model spec
1. Vehicle catalog = representative real curves with weights. Curves are capped
   at `site.charger_kw` and clustered by weighted k-medoids (PAM, numpy) on
   capped kW at SOC 0, 5, ..., 100 plus `battery_kwh x battery_weight`.
   `representatives.k` is an int or `"all"`; default `"all"` (see Choice of k).
   Member weight 1 per curve by default; `representatives.weights_csv`
   (brand, model, weight) is the hook for registration-based weights.
2. Per Monte Carlo run, sample per session: a catalog entry (by weight) and
   arrival SOC ~ Beta(a, b). Target SOC 1.00 (base case since 2026-12-02: no stop; 0.80 before).
3. Simulate at 1-min resolution. Curve power is linearly interpolated between
   integer SOC points. Requested DC power =
   min(charger kW, curve(SOC) x derating(month), power to reach target).
4. Power convention (assumption): curve values are DC power at the connector.
   Grid draw = P_dc / `site.charger_efficiency` (0.95). SOC gain =
   P_dc x `vehicles.vehicle_efficiency` (1.0) x dt / battery_kwh.
5. Load management on grid power: if the sum of requests exceeds the grid cap,
   allocate by `equal_share` (water-filling, default), `proportional` or `fifo`.
6. Also simulate without the cap, to report energy lost to the cap.
7. Aggregate to 15 min. Procurement: PPA share at fixed price, then
   `da_only` (rest at DA, perfect forecast, no balancing cost; default),
   `forecast` (DA buys the in-sample average profile, ID settles the
   deviation; needs ID) or `fixed_split` (needs ID).
8. Report P10/P50/P90 over runs: energy, energy lost, curtailed sessions,
   binding hours, peak 15-min load, total cost, EUR/MWh.

## Input data
- `data/sessions_*.csv` (single-site `run`): columns `date` (YYYY-MM-DD),
  `arrival_time` (HH:MM), `end_time` (HH:MM). One row per session, one calendar year.
  - `end_time <= arrival_time` means the session ends on the next day.
  - Duration is PLUG-IN time, not charging time. Drivers leave at end_time
    regardless of how much energy they received.
  - Sessions running past 31 Dec are truncated at year end (accepted).
  - Invalid rows are dropped and reported with a reason.
- `data/prices/DA_{year}_15min_Germany_SMARD.nc`: SMARD day-ahead prices,
  Germany, EUR/MWh, 15 min, variable `EUR per MWh`, coordinate `time`, German
  local time (DST gap in March; the repeated October hour is averaged).
  2025 from SMARD. 2026 (1 Jan to 30 Nov, for the year comparison only) from the public
  Energy-Charts API (SMARD data, CC BY 4.0) via `scripts/fetch_energy_charts.py --year 2026
  --end 2026-12-01 --check-workbook`, same format and name; identical to sheet TS_2026 of the
  sourcing workbook on the overlap to 19.11.2026 (checked 2026-12-04). The same script writes
  `pv_profile_2026_15min.csv` (public net solar, DE).
- `data/grid_fees/dso_tariffs_2026.csv` (`scripts/grid_fees_2026.py`): 2026 RLM MS tariffs per DSO
  for the year comparison. 16 DSOs read from their 2026 price sheets (both pairs, checked at 2,500 h);
  6 DSOs whose sheet could not be fetched (host refuses automated downloads or unreachable, 2026-12-04:
  Stuttgart Netze, Westnetz, E.DIS, Syna, Bayernwerk, TraveNetz): >= 2,500 h
  pair from the BNetzA list 2026 (it equals the sheet for 15 of the 16 read; SWK repeated its 2025
  values), < 2,500 h pair = the 2025 pair x the change of the cost at 2,500 h. ASSUMPTION F16.
- No ID prices are available. `prices.id.path` is null and procurement runs in
  `da_only` mode. The loader supports per-series files (NetCDF or CSV), per-series
  timezone (`local`, `UTC+01:00`, IANA) and checks DA/ID alignment when both exist.
- `data/ev_curves/fastned/` (PRIMARY): DC charging-curve databank extracted from
  `ev_charging_curves_databank.zip`; see its README.md. Used files:
  `out/curves_wide.csv` (kW at SOC 0..100 %) and `out/vehicles_databank.csv`.
  Filters: `has_curve == 1`, `battery_kwh_from_name` not null, category in
  `curves.fastned.categories` (default CAR), one curve per `curve_group_id`
  (the version with battery closest to the group median). Result: 133 curves.
  Cite Fastned as the source; check their terms before client use.
- `data/ev_curves/evkx/` (OPTIONAL, off by default, `curves.evkx.enabled`): not
  present yet. The loader assumes a vehicles file + wide curve file with column
  names in `curves.evkx.columns`; verify against the evkx README when the data
  arrives. Filters: `curve_quality == "ok"`, estimated dropped unless
  `include_estimated`, peak_kw <= `max_peak_kw` (600), capacity =
  `usable_kwh_0_100`. Fastned wins when brand/model exists in both.
- `data/processed/`: representatives outputs (`representatives_k{k}*.csv`,
  cluster plots, `elbow.csv/png`), generated by `python -m chargepark curves`.
- `data/grid_fees/nne-liste-fuer-smard-2020-2026-data-data.xlsb`: BNetzA
  Energiemonitoring list, one sheet per year 2020..2026, about 800 DSOs, RLM
  MS Leistungspreis (EUR/kW/a) + Arbeitspreis (ct/kWh), only the >= 2500 h pair.
  Values reported by DSOs, not audited; some DSOs repeat last year's values.
  Cross-check only, not used by the model; DSO price sheets win.
- Site workbook (config `sites.workbook`, layout `data/sites/copilot_prompt_template.txt`):
  sheets `sites` (one row per site: charger_mix, DSO, voltage level, both 2500 h
  tariff pairs, optional grid_connection_kw / metering / PPA), `demand`
  (Charging Radar, DC only, monthly sessions_per_day, avg_duration_min,
  utilization_pct as time occupied, notes), `arrival_profile` (optional h00..h23
  shares; lookup site id, CPO name, CPO_DEFAULT). Read with python-calamine.
  A demand note "CR month YYYY-MM" marks a site that uses a 12-month window other
  than the modelled year (the dashboard shows that window).
- Charging Radar (CR) export format: one row per location x month x power type;
  columns Locationn_id (several ids of one site comma-separated), address,
  Outlets (e.g. "2xDC-150kW, 1xAC-22kW"), DC Outlets, Year/Month of Full Date,
  Session Power Type, Count of Sessions, Avg. Session Duration, Avg. Percentage
  Utilization, Creation Date. sessions_per_day = DC sessions / calendar days.

## Metered session data (`sites.session_data`, `metered.py`)
CPO session lists (xlsx first sheet or csv: Site, Charging Session, Start Date
DD.MM.YYYY, Start Time HH:MM, Duration HH:MM; no energy, no charger id; a file without
a Site column holds one site, named by the file name). A site
named in `site_names` uses its real sessions instead of synthetic ones; A (grid cap),
tariffs, vehicles and SOC are unchanged, B does not apply.
- C on metered data (`fill_gaps`, since 2026-11-30): a month below `demand.gap_threshold`
  x the site median (median over months with sessions), i.e. without usable data (site
  downtime, maintenance or a data gap), is rebuilt from real metered days: each of its days
  takes the sessions (start time of day, plug-in time) of a random day of the same type
  (weekday / weekend) from the nearest valid month before and after. Seeded per site.
  Months with usable data are never replaced (user, 2026-12-01;
  the earlier ENBW_001 Mar-Jun and ARAL_001 Jan-Feb replacements were dropped).
  `replace_months`: EWEGO_005 Jan-Apr (2026-12-02): AC sessions from before the fast
  chargers, rebuilt from May; ALDI_002 Jan-Jul from Aug-Sep and ALDI_004 Jan-Aug from Sep-Oct (2026-12-03, user):
  months where Charging Radar DC is below 50 % of the list (see AC sessions below). Status `gap_filled` or `replaced`, `sessions_metered` = per day as in the file, `filled_from` = donor months.
- Months without any session (`fill_empty_months`, since 2026-12-02: site opened during 2025)
  are rebuilt the same way from the nearest valid month, as ENBW_002 Jan-Feb were, so every
  site covers a full year. Days before the first session are no donors; the opening month
  itself is kept as recorded unless it is below the gap threshold. Without it the annual
  capacity charge falls on a few months of energy (total EUR/MWh, spot: ALDI_005 809 instead of 329,
  ALDI_001 557 / 247, ALDI_003 522 / 372, EWEGO_004 401 / 376).
  Donor days: ALDI_005 from Dec, ALDI_001 from Nov, ALDI_003 from Sep, EWEGO_004 from May, ENBW_002 from Mar.
- Level of the months before opening (`opening_level_from_demand`, since 2026-12-03, user: least uncertainty):
  the filled months before the first month with usable data keep the start and plug-in times of the donor days, but
  their number of sessions is the site's Charging Radar month from the demand sheet (after its gap cleaning). For the
  sites opened in 2025 the sheet holds the later CR window (Aldi Nov 2025 to Oct 2026; ENBW_002, EWEGO_004 Oct 2025 to
  Sep 2026), so Jan 2025 takes CR Jan 2026 etc. Reason: the ramp-up months after the opening were 14 to 49 % below CR 2026
  (check 2026-12-03, Aldi Jan to Oct: ALDI_001 -31 %, ALDI_003 -49 %, ALDI_005 -14 %; EWEGO_004 about 6 vs 16 per day).
  Fewer sessions than the donor days: random subset; more: copies of donor sessions on a random day of the same type in
  the month, same time of day. Plug-in times stay those of the lists (CR average durations are 3 to 16 min longer, a
  different measure). Months inside the operating period (ENBW_001 Jun, IONITY_005 Jul, ARAL_001 Feb) keep the level of
  the neighbouring months. Only sessions per day are checked; no source has energy per session.
- Plug-in time clipped at `max_duration_min` (60 min for HPC since 2026-12-01, was 240); outside the modelled year dropped.
- Charger: fastest free at the real start time. If all are busy (more parallel
  sessions than charger_mix, e.g. outlets added during the year) the session is
  kept on the charger that frees first and counted as `sessions_over_capacity`.
  Documented limitation (2026-12-02): ENBW_001 is modelled with its 16 year-end chargers
  although Charging Radar lists 25 DC outlets in Mar to May 2025; 237 of 63,537 sessions
  (0.4 %) start above the 16 chargers, 236 of them in Mar to May (224 in March).
- `demand_scale` (after the filling): each session gets Poisson(scale) copies on random days of its month.
- `demand_resolved.csv` keeps the Charging Radar values (`sessions_in`) next to the
  metered ones (`sessions_used`); output `sessions_metered.csv`.
- `sites --synthetic-sessions` ignores the files (comparisons);
  `scripts/compare_batches.py A B --labels ..` compares two batches.
- Received 2026-11-27: EnBW and Aral Pulse; 2026-12-02: Ionity, EWE Go and Aldi (one csv per
  site). All 25 modelled sites now have a list, calendar 2025.
- Provenance (confirmed by the user, 2026-12-03): the lists are Charging Radar session records. Evidence seen
  before: ALDI_003 sessions per day equal Charging Radar exactly in Nov and Dec 2025, the same outages and gaps appear in
  both (ENBW_001 Jun, EWEGO_001 Jan, IONITY_005 Jul). Every list is 4 to 17 % above the Charging Radar DC count of the
  mapped locations (2026-12-03 check; reason unknown, kept as listed).
- Sessions that are not the current DC chargers (user, 2026-12-03: must not influence the results): the lists do not mark
  AC and DC. ALDI_002 and ALDI_004 had 61 % and 73 % more sessions than Charging Radar DC; Charging Radar shows no DC sessions
  at ALDI_004 before Sep and under 50 % of the list at ALDI_002 Jan-Jul (no AC sessions at the mapped locations; plug-in
  median 22 to 32 min, so probably an earlier station rather than AC). These months are rebuilt from the first full DC months
  (`replace_months`), as EWEGO_005 Jan-Apr. Later months stay as listed (about 40 % above Charging Radar DC; not separable per
  session). Charging Radar AC sessions at ENBW_001 (744, 1.3 %) and ENBW_005 (214, 2.7 %) cannot be identified in the lists
  and stay.

## Arrival SOC and target by use case (`vehicles.soc_profile`, since 2026-12-02)
Comment received: SOC window should be skewed and differ by site type. The base case (`single`) is one
Beta(2.5, 7) for all sites, drawn independently of plug-in time. **Base case since 2026-12-02 (user's decision):** no stop, every vehicle
charges for its plug-in time, departure SOC is a result compared with the study, not fitted. Upper limit (plug-in time includes time after
charging). Known: arrival median 25 % vs 32 / 33 % published, SOC gained 48 / 50 points vs about 39 / 41, so energy is probably too high.
**Compared with the base case on the dashboard and in the sensitivity (user, 2026-12-02):** only the published study, as `published_no_stop`
(+1.9 EUR/MWh, energy -10.8 %, cost -10.0 %). The other profiles below are kept in config.yaml for later use and are not compared.
vs the stop at 0.80 (profile `stop_80`, reproduces the old base to 0.0): energy +16.6 %, cost +14.8 %, spot 237.5 -> 234.0 EUR/MWh.
- Random error (P10 to P90 over runs) shrinks with the number of sessions; a wrong assumption shared by all runs
  does not. Both are reported: the first as the likely range, the second as sensitivity parameter `soc`.
- `scripts/classify_sites.py` -> `data/sites/site_use_case.csv`, rule in order (`sites.use_case_rule`):
  1 highway = OSM motorway junction or service area within 1 km and weekend index >= 1.05 (approved 2026-12-02);
  2 destination (since 2026-12-03, approved by the user) = known retail / leisure host (`destination_hosts`: the five Aldi
  Süd stores) or shop-hours pattern: Sunday share of sessions < 12 % and 22:00 to 06:00 share < 3 % (German shops close on
  Sundays and at night; the other sites have Sunday 12.5 to 21 %, night 3.4 to 16 %); 3 urban = everything else.
  Result: 7 highway (ENBW_005, ARAL_001, EWEGO_001, IONITY_001 to 004); 8 destination: ALDI_001 to 005 by host (ALDI_002
  night 5.8 % and ALDI_004 Sunday 13 % by host only), ENBW_002, ARAL_004, EWEGO_004 by the pattern; 10 urban.
  Charging Radar "Location Type" lists places near a site, not its host, so it is not used. All shares from recorded
  months only. Column `override` corrects a site by hand; model results are not used.
  The study splits only highway vs. all other sites, so every SOC profile gives destination the study's urban values
  (results identical to the two-group split); `data/sites/departure_soc.csv` also has a destination group.
- Evidence: Silber, Scheubner, Maertz (2024), Int. J. Electr. Power Energy Syst. 155, 109540 (KIT and EnBW, EnBW network,
  Germany, ~500,000 sessions, highway = within 5 min of a highway). Their text: start SOC very similar at highway and
  urban sites, lower tendency to high end SOC at highway sites. Figures 6 read from the vector curves by us (series identified
  by that sentence; figure only, no table): start SOC P10 / median / P90 13 / 32 / 60 % highway, 12 / 33 / 65 % urban; end SOC
  mean 74 / 77 %, median 78 / 81 %, share above 80 % about 44 / 51 %. Base case then: median 25 %, end at most 80 %.
- `published`: Beta fits (1.97, 3.72) highway and (1.69, 3.01) urban, target 0.90 = the value tested (0.8, 0.9, 1.0) whose
  simulated mean end SOC (75 / 77 %) matches. Shape differs (simulated median 85 / 88 %, scalar target).
- `published_no_stop`: study arrival, no stop. `less_energy`: assumed bound: study arrival +5 points, target 0.80. Not data. (`more_energy`
  was dropped 2026-12-02: below the new base case.) Numbers in the next points are against the old base case (0.80).
- `mixed_target` (option C, 2026-12-02, user): published arrival SOC; one draw per session: the driver stops at 0.80 or continues
  to 1.00 (`Fleet.target`). Share who continue 0.76 highway / 0.81 urban = published share above 80 % (44 / 51 %) divided by the
  share that could pass it by plug-in time (no stop, published arrival SOC: 58 / 63 %; `scripts/departure_soc.py`,
  `data/sites/departure_soc.csv`). Fitted, so the share matches by construction; mean end SOC 76 / 79 % vs 74 / 77 % published.
  Spot, 25 sites: -0.8 EUR/MWh, energy +0.1 %, cost -0.2 %; sites -6.1 (ALDI_002) to +2.9 (ALDI_003) EUR/MWh.
  Deriving the departure from plug-in time with the base arrival SOC alone gives 53 % above 80 % (47 % published) but
  overstates energy (+17 %) and depends on the assumed arrival SOC; operators differ through their plug-in times.
- Result (sensitivity 20261202-174543-affa1ce2, spot, 25 sites): published +0.2 EUR/MWh (energy -2.8 %); range -2.6 to +6.0 EUR/MWh
  for the portfolio, up to +46 EUR/MWh at 2-charger sites (EWEGO_002).
- Limits: published data predates 2025 and is one operator; SOC and plug-in time stay independent (step 3 of the
  plan); no metered energy is available (user, 2026-12-02), so the end SOC is the only external check.

## Multi-site runs (`python -m chargepark sites [--cpo ..] [--site ..] [--quick]`)
Sites without a metered session list (none of the 25 since 2026-12-02) get SYNTHETIC sessions (always say so):
- A Grid cap = grid_connection_kw, else from the site size (`sites.grid_connection`; agreed assumption F1, project lead after
  talking to Henrik, 2026-12-10; in line with Pfalzwerke and EnBW data). Summing outlet power overstated the installed power:
  cabinets per power class = ceil(outlets / `outlets_per_cabinet` 2), never paired across classes; installed power
  P = sum of cabinet powers; cap = MIN(P; MAX(factor x P; largest cabinet)), factor by cabinets: 1 -> 1.00, 2 -> 0.75,
  3 or more -> 0.65 (the fewer chargers, the more likely all are in use at once). The use case no longer sets the cap (it
  still sets the SOC profile). History: shares by use case of outlet power (highway 0.75, urban 0.60, destination 0.50) from
  2026-12-03 to 2026-12-10, one share 0.75 before, 0.5 until 2026-11-30. Effect (quick run): large sites stay well below the
  smaller cap (no energy lost); sites with 1 to 3 cabinets sit at the cap, 0.5 to 2.2 % not delivered, 5 to 27 EUR/MWh
  cheaper. The simulation still lets each outlet draw its full rating; a per-cabinet limit (two outlets sharing one
  cabinet) is not modelled, only the site cap. Every run also prices a no-cap scenario on the same fleet (`*_nocap`
  columns). Since 2026-12-11 (team feedback) the grid connection and the load management limit are separate:
  `sites.grid_connection_factor_all` (sensitivity `grid_connection` 0.9 / 1.0) replaces the factor by cabinets with one
  factor for every site (same formula, floor at the largest cabinet kept, so 1-cabinet sites stay at P);
  `sites.dlm_fraction` (sensitivity `grid_cap`) limits the draw to share x grid connection, never above it (null = 100 %).
  The simulated cap is `grid_cap_kw`, the connection `grid_connection_kw` (sites_summary). Until 2026-12-10 the limit was
  `grid_cap_fraction_all` x installed power, which could exceed the connection.
- B Arrival hour from the arrival_profile sheet, else
  `sites.default_arrival_profile` (generic HPC, PLACEHOLDER).
- C Per site and day type: month < 0.35 x median = data gap, replaced by the
  mean of the nearest valid months (sessions and duration); month without a
  row = not open (0 sessions); month > 2 x median flagged, kept.
- Daily count ~ Poisson, plug-in time ~ lognormal(mean, cv 0.95 calibrated on the EnBW and Aral metered sessions 2025)
  clipped 1..60 min (HPC, since 2026-12-01; was 240), fastest free charger, wait up to 15 min else lost. One
  fixed session set per site (seeded); MC runs resample vehicles and SOC.
- Per-site config: charger_kw = largest charger of charger_mix, grid fees from
  the sheet, PPA from the sheet if given, independent MC seed per site.
- `sites.exclude_cpos` drops CPOs unless named with --cpo.
- Sensitivity knobs (default neutral): `grid_cap_scale`, `demand_scale`
  (x sessions_per_day), `metering_fee_eur_a` (override for all sites),
  `metering_points` (fee and 1 GWh levy threshold x n; peak assumed split
  evenly, so capacity charge unchanged). More metering points RAISE levies,
  because the Paragraph 19 rate up to 1 GWh is higher than above.
- `--quick`: `output.quick_runs` (10) runs per site, written to `results/quick/`
  so it never becomes the latest batch. Use for iterating; full runs for deliverables.
- Output `results/sites/<batch_id>/`: batch_summary.txt, sites_summary.csv,
  cpo_summary.csv (per-run sums over a CPO's sites, then P10/P50/P90; row
  cpo = ALL for the whole batch), mc_runs_all.csv, demand_flags.csv,
  input_issues.txt, and per site a normal run directory plus
  demand_resolved.csv and sessions_synthetic.csv.

## Grid fees (`grid_fees`, `gridfees.py`)
Two models (`grid_fees.model`):

**threshold_pair** (Germany, default). Full-load hours h = annual grid kWh / annual peak 15-min kW
(capped load). h < 2500: low capacity price + high energy price; else the other pair (the two
pairs give the same cost at 2500 h; use this to check copied tariffs).
fee = LP x peak + AP x energy + metering. Tariffs per site from the workbook.

**components** (any other country). Tariff per grid operator and year in `grid_fees.tariffs_file`
(template `projects/_template/grid_tariffs.csv`): fee = fixed + peak price x annual 15-min peak +
contract price x grid connection + monthly peak price x sum of the 12 monthly 15-min peaks +
energy price x kWh. Capacity parts are reported as capacity, fixed as metering.

Off for a plain `run` unless `grid_fees.enabled`. Network fees only; concession fee, levies and
taxes are in `taxes_levies`. Partial-year sites pay the full annual capacity price (no pro rata).

## Taxes and levies (`taxes_levies`, `levies.py`, on by default)
Rates per modeled year in config (a year without rates stops the run), one entry per tax or levy:
flat ct/kWh; `{up_to, above}` (lower rate above `threshold_kwh` per year per metering point = per
site; German Paragraph 19 StromNEV); `{bands: [[kwh, ct], ..., [null, ct]]}` consumption bands
(e.g. Dutch energy tax); `{fixed_eur_a}` EUR per year and connection (may be negative). Germany:
electricity tax, Paragraph 19 StromNEV, offshore, KWKG, concession fee. Names on the dashboard from
`taxes_levies.labels`. VAT excluded. Columns levy_<name>_eur, levies_eur, levies_nocap_eur;
total_cost_eur = energy + grid fees + levies.

## Countries and projects (`projects/<name>/config.yaml`, guide `docs/new_country.md`)
A project config starts with `extends: ../../config.yaml` and holds only what differs. Dicts merge
key by key; a dict with `_replace: true` replaces the base dict whole (taxes, labels, site lists).
Relative paths resolve against the file that names them. `country` holds the dashboard wording
(name, day-ahead source, grid fee source, holidays, register overrides by tag). `python -m chargepark
check --config ..` validates all inputs without simulating; `new-project <name>` copies the template.

## Sourcing strategies (`sourcing`, `sourcing.py`, `portfolio.py`, on by default)
Set-up from `data/sensitivities/Sourcing_Sensitivities_Model_Inputs_v2.1.xlsx`
(project lead and expert interview, 2026-12-03; model changes G1 to G11 of sheet
Model_changes, run set of sheet Scenarios). Price year 2025: load 2025, hedges and
PPA fixed during 2024 (rule Y-1). Allocation order PPA, then forward hedges, then spot.
- Peak product (`forward.product: peak`): blocks only in EEX peak quarter hours
  (Mon-Fri 08:00-20:00 local, weekday holidays included, `peak_hours`).
- Hedge share (`hedge_basis: peak_energy`) = hedged MWh / expected peak-hour MWh of
  the quarter (reading of the written answers, to be confirmed). Expected = mean over
  the runs of the priced profile; volume risk is real, forecast error on the level
  is not modelled (C1-S150 = forecast 50 % too high).
- PV-PPA (`ppa_profile: pv`): ppa_t = share x expected annual energy x national
  solar profile 2025 (`pv_profile`, from TS_2025 via `scripts/export_pv_profile.py`,
  69.7 % of it in peak hours), pay as produced; the hedge is sized on the expected
  peak residual max(load - ppa, 0). `ppa_profile: load` = old pay-as-consumed.
- Residual at DA x da_price_factor, surplus sold back at DA - spread; supplier
  service fee (config `handling_fee_eur_mwh`) on all energy; transaction cost on hedged MWh.
- Central prices: peak forwards Cal-25 peak 98.5 split with the EEX quarterly peak futures
  (114.27 / 75.06 / 78.07 / 126.72 since 2026-12-08, team update; before 119.29 / 71.34 / 78.45 / 125.13;
  low / high = central x Cal low or high / Cal central), PPA 52.51 (Cal-25 base x 2024 capture, energy
  only), supplier service fee 2.0, transaction cost 0.5 (separate, forwards exclude it), spread 0. Without `forward.product` /
  `hedge_basis` the old flat base block on total energy applies (tests).
- Price ranges (`ranges`) are recalculated on every run instead of separate
  scenarios (overlays O1 to O7, exact because volumes come from load): O1 forward
  level, O2 neutral quarterly shape, O3 PPA price, O4 supplier service fee, O5 transaction cost,
  O6 sell-back discount, O7 PPA clause B (no delivery or payment at DA < 0).
  Price band = central + O1 + O3. Columns src_<s>_o*_eur, band_low/high_eur.
- Strategies (`label` = generic name for reports): spot (B0-25), hedge_seasonal
  50/20/20/50 (C1-00), hedge_winter 50/0/0/50 (C1-W50), hedge_seasonal_x1_5
  (C1-S150), ppa20_hedge_seasonal (C2-00), ppa20_hedge_winter (C2-W50),
  ppa30_hedge_seasonal (C2-30H). 2026 price block (G8): see Year comparison.
- Portfolio (G7, `portfolio.py`): the batch sums the site profiles run by run per
  CPO, ALL and ALL without `portfolio.robustness_exclude` (ENBW_001) and prices
  once. CPO summary, dashboard (operators, all sites) and sensitivity use it; site
  pages price the site on its own. Outputs portfolio_sourcing.csv,
  portfolio_quarters.csv, portfolio_kpis.csv (Run_KPIs).
Columns src_<s>_* in mc_summary / mc_runs_all (site level); src_<s>_total_eur =
strategy energy + grid fees + levies. `sourcing.quarterly()` gives the same pricing
per run x strategy x quarter (`sourcing_quarters.csv`). Annual columns = sum of the
quarters (one core, `_by_quarter`). Tests: workbook acceptance tests 1, 2, 3, 6 in
tests/test_sourcing.py (4 = export script, 5 = 2026 block).

## Sensitivity (`python -m chargepark sensitivity [--runs] [--cpo] [--only] [--quick]`)
One-at-a-time: base batch + one batch per value in `sensitivity.parameters`
(dotted config path), no per-site run dirs, all strategies priced. Output
`results/sensitivity/<id>/`: sensitivity.csv (scenario x CPO incl. ALL x
strategy), sensitivity_buckets.csv (compact: per parameter the base case and every
value, for ALL, each CPO and each site, baseline strategy: commodity, supplier
service fee, grid fees (and the capacity charge in them), taxes and levies, total
EUR, EUR/MWh, change vs base, grid energy, energy not delivered, peak, value of energy not delivered
(`sensitivity.lost_energy_value_eur_mwh`, placeholder F12, 350 EUR/MWh lost charging margin) and total incl. it; values of the
simulated year closest to the median, so the buckets add up; same numbers as the
dashboard card), sensitivity_summary.txt (incl. the ALL rows of the buckets),
tornado, strategies, strategy_by_scenario, cost_shares (.png/.pdf), batches/<scenario>/.
Default parameters (PLACEHOLDER ranges): grid_cap (dynamic load management limit) 0.1 to 0.9 of the grid
connection in 0.1 steps (1.0 = the base; since 2026-12-11, before a share of the installed power), grid_connection
0.9 / 1.0 of the installed cabinet power for every site (own lever and tornado row), utilization x0.75..1.5, published
arrival SOC, DA price x0.7/1.3. Metering fee and metering points were dropped on 2026-12-11 (team: not a sourcing lever,
cannot be influenced); the knobs still work.
Variants (user, 2026-12-08): a parameter may carry `also` (further dotted paths set with every value),
`variant_of` (kept out of the tornado and the dashboard levers, shown inside that parameter's card) and
`base_scenario` (its reference row in sensitivity_buckets.csv). Used for the load management sharing
rule (`site.lm_mode`): `lm_mode` = proportional / fifo at the base limits, `grid_cap_proportional` and
`grid_cap_fifo` = every grid_cap step with that rule; `grid_cap_gc90` / `grid_cap_gc100` = every grid_cap step on the
grid connection 0.9 / 1.0 (equal share only). Dashboard step 4 "Dynamic load management": grid connection buttons
(by site size = base, 90 %, 100 % of installed power), limit slider 10 to 100 % of the connection (100 % = base),
sharing rule buttons (equal share = base; on the base connection only),
cost and energy not delivered by limit under the chosen rule, and a table of the three rules at the
selected limit. Once the limit binds, the peak is the same under every rule; the rules differ only in
which vehicles are slowed down, so energy not delivered and cost differ little.

## Year comparison (`python -m chargepark years [--batch] [--out]`, `yearcompare.py`, since 2026-12-04)
Sourcing workbook G8, user's request 2026-12-04: the same calculation for 2026 with 2026 prices,
compared with 2025 up to November. No re-simulation: the per-run 15-min profiles of a batch
(`mc_profiles_15min.parquet`) are priced in the base year on their own dates and in the compare
year shifted by `year_compare.shift_days` (364: same weekdays; the last Sundays of March and October
stay the DST days). Both years on the same window `year_compare.window` (01-01 to 11-30, the 2026
price data end on 30.11.), so run i is the same simulated year in both and only prices, tariffs and
levies differ (assumption F17: 2026 demand = 2025 load).
- Grid fees and levies are annual: f = days of the year / days of the window; fee =
  grid_fee(E x f, window peak) / f (capacity price x peak pro rata, tariff pair on the annualised
  full-load hours), levies(E x f) / f (1 GWh threshold pro rata). With a full-year window the
  repricing equals the batch to float32 precision (`tests/test_yearcompare.py`).
- Compare-year inputs: DA from `prices.da.path` with {year}; levies `taxes_levies.rates.2026`
  (published TSO rates, F15); tariffs per DSO from `year_compare.grid_fees_file` (F16); sourcing =
  `sourcing` with `year_compare.sourcing` merged in: Cal-26 peak 94.4 split with the EEX quarterly
  peak futures for 2026 (116.04 / 57.23 / 81.17 / 123.26 since 2026-12-08; before the 2025 factors 114.33 / 68.37 /
  75.19 / 119.93), low / high scaled as in 2025, neutral from the workbook, PPA 44.96 (range
  28.7 to 51.74), 2026 solar profile (F18). Hedge volume of Q4 on Oct-Nov only (workbook Test 5),
  in both years.
- Portfolios (G7) as in the batch. Output `results/years/<id>/`: entities.csv, portfolio_kpis.csv,
  portfolio_quarters.csv, monthly.csv, prices_monthly.csv, prices_quarters.csv, runs.csv,
  summary.txt, run_meta.json. Dashboard step 4 "Price year: 2025 vs. 2026" (latest year run of the
  batch, or `dashboard --years`): cost bars and component table per year, monthly commodity,
  hedging strategies per year with price range, Q1-Q3 vs Q4 and forward vs realised (how-panel).
- Result 2026-12-04 (batch 20261203-130807-a584da6c, Jan-Nov): ALL day-ahead only 229.8 -> 244.1
  EUR/MWh (+14.3: commodity +31.7, grid fees -20.4, levies +2.9); every hedge cheaper than day-ahead
  in 2026 (seasonal -7.6, mostly Q4: DA peak Oct-Nov 234 vs forward 120), not in 2025 (+0.6).

## Dashboard (`python -m chargepark dashboard [--batch] [--sensitivity] [--years] [--out] [--no-ppa]`)
`--no-ppa` (2026-12-11, `dashboard.without_ppa`): copy without the PPA strategies, e.g. while PPA terms are not
confirmed. The strategies with `ppa_share` > 0 and the PPA price ranges are dropped from the config before the data
are collected, so no PPA figure is embedded; the template hides every PPA wording when no strategy has a PPA (`HAS_PPA`).
`dashboard.py` + `dashboard_template.html` (vanilla JS/SVG, data embedded as
JSON, no internet needed) -> `<batch>/dashboard.html`. Default inputs: the
latest site batch and sensitivity run. Needs a site batch with per-site dirs and
src_* columns; also written at the end of a full `sensitivity` run.

Export per graph: SVG (vector) and CSV (the plotted numbers); with the slide master of
`dashboard.export.template` present (local only, `data/templates/` is not in git) also
"PowerPoint": `pptx_export.py` embeds the master's parts (its own slides, thumbnail and
edit history dropped), the browser writes a .pptx on the layout `dashboard.export.layout`
(P3_header_full): chart slide (title, selection, chart as SVG with PNG fallback, figure
note plus `dashboard.export.source`) and up to 4 native table slides (13 rows each, theme
colours). Without the master the button is left out. A dashboard built with the master
embeds client branding: keep it out of the public repo (share it directly).

"Charging Park Cost Simulator": a guided view in four steps (since 2026-12-01; the earlier tabbed dashboard was
retired with the user's agreement). Sites are named by city and operator, never by
site id.
1. Selection: offline map of Germany (states outline from Natural Earth, public domain,
   `data/geo/de_states.json` by `scripts/prepare_map.py`; site coordinates from the
   Charging Radar exports, `data/sites/site_coordinates.csv` by
   `scripts/site_coordinates.py`; paths in config `dashboard`), dot size = chargers,
   colour = operator, click = station panel with the main figures; portfolio and
   operator cards; site list with search.
2. Input data: sessions (by month, arrivals by hour, occupancy; gap months may be site
   downtime or maintenance), energy per session (Monte Carlo and P10 to P90 explained,
   Fastned public charging curves, example session), chargers and grid connection,
   day-ahead prices (by quarter, price the cars paid), grid tariff with a link to the
   operator's price sheet, taxes and levies.
3. Results: cost per MWh (likely range), annual cost, energy; cost bar (EUR/MWh and
   share) with a build-up table; load profile (site: typical weekday with its
   day-ahead price; groups: average day); comparison chart of cost per MWh (total or
   one part) against utilization, sessions per charger and day, full-load hours,
   chargers or installed kW, one dot per site (a site is highlighted among all sites),
   trend on ln(x) and Spearman rank correlation; Further analysis: grid import by month,
   sourcing strategies with volumes, cost split vs. the provided actual cost data.
4. Sensitivity analysis and hedging strategies: a sticky side panel (compare with another
   site, operator or the portfolio; inputs, their tested values, hedging strategies, change
   vs. base) drives the charts; base vs.
   selected cost bars, change in EUR/MWh and kEUR, energy not delivered; grid
   connection card (cost per MWh and energy not delivered per tested size incl. 20 %,
   with a value per MWh not delivered to weigh them, preset from `sensitivity.lost_energy_value_eur_mwh` (F12), folded). Step 4 opens on an overview (tornado of all inputs); selecting an input shows only its details.

Rules: every card has a takeaway title, a caption and a "How is this calculated?"
panel with the selection's own numbers; never hard-code numbers or site ids in the
template. Placeholders carry a red "F<n> · assumption" tag that opens the register
(F1 to F11, numbered as on the slides; F12 to F14 sourcing and lost energy; F15 to F18 the 2026
comparison, shown only with a year run) in the side panel, with data used, model
design and the glossary. No print button, no page footer (user, 2026-12-01).
Export (user, 2026-12-02, replaces the earlier no-downloads rule): every graph except the
map has SVG and CSV links (`fig()` in the template). Files carry title, selection, legend
and a source / assumptions note; CSV separators follow the browser language. New graphs go
through `fig()`. Wording follows the P3 study template: noun section titles, full-sentence
takeaways, "commodity", "grid import", "procured"; no colloquial phrases. Terms stay explained. Hash parameters for checks and links: `#print=1&site=<id>` renders steps
2 to 4 of a selection on one page (headless checks), `#drawer=F7` opens the register
at an entry, `#map=<site_id>` preselects a station, `#cmp=<id>` a comparison in step 4. A script error sets the page
title to `ERROR: ...`.

## Results layout (`results/<run_id>/`)
`run_id` = `YYYYmmdd-HHMMSS-<8-char sha1 of effective config + inputs>`.
`output.dir` (or `--out`) is the results root. The plot package and the
dashboard read ONLY these files and never re-run the simulation.
- `config_snapshot.yaml` effective config (CLI overrides applied),
  `run_meta.json` (inputs, year, runs, reference_run, synthetic_prices,
  price_source, k, runtime).
- `mc_summary.csv` one row per Monte Carlo run (KPIs, cost per channel).
- `sourcing_quarters.csv` (if sourcing) run, strategy, quarter, hedge ratio,
  expected/hedged/sold/day-ahead MWh, forward price, cost and revenue EUR.
- `mc_profiles_15min.parquet` timestamp + `run_000..` mean grid kW per 15 min
  (float32, 0.1 kW) for every run (P10-P90 profile bands).
- `catalog_curves.parquet` (rep_index, curve_id, name, battery_kwh, share,
  soc_0..soc_100 DC kW) and `curve_members.parquet` (every eligible curve with
  its rep_index).
- Reference run = run whose total cost per MWh (baseline strategy, grid fees, levies) is closest to the median (ties: lowest
  run; until 2026-12-02 by energy purchase cost only). It is re-simulated after the loop (deterministic, cost checked):
  - `load_1min.parquet` timestamp, load_kw, load_uncapped_kw,
    n_active_sessions (plugged in), cap_binding.
  - `qh.parquet` timestamp, energy_kwh, da_price, id_price (NaN without ID),
    ppa_volume, da_volume, id_volume (kWh), cost_da/id/ppa_eur, cost_eur.
  - `sessions.parquet` session_id, start, end, duration_min, charger_kw,
    (charger_id if in the input), rep_index, representative_curve_id,
    battery_kwh, soc_arrival, soc_end, energy_kwh, energy_uncapped_kwh (grid
    side), curtailed, target_reached.
  - `example_days.csv` rule, label, date, value, unit, reason. Rules:
    peak_load (highest 1-min load without cap), most_cap_minutes,
    median_energy, most_expensive (daily cost), most_negative_prices (count of
    negative DA quarter hours), typical_weekday / typical_weekend (15-min
    profile with the smallest RMSE to the average). Ties: secondary key, then
    earliest date. Two rules may pick the same day.
  - `session_power_examples.parquet` session_id, timestamp, power_kw
    (allocated grid kW), requested_kw, soc (start of minute) for every minute
    of every session plugged in on an example day (traced simulation).
- Also: summary.txt/.csv, vehicle_catalog.csv, overview.png,
  dropped_sessions.csv (if any).

## Plot catalog (`chargepark.plots`, output `results/plots/<run_id>/`)
`python -m chargepark.plots --run results/<run_id> [--only <section>] [--html] [--workers N] [--no-report]`.
Each plot is one function `f(RunData) -> Figure`, saved as `<name>.pdf` +
`<name>.png` (200 dpi). `report.pdf` = title page (config, P10/P50/P90 KPIs,
caveats) + example-day table + all plots in this order. `--html` writes
`explore.html` (plotly, optional): load and price on a shared zoomable x axis.
- 01 inputs: arrivals_heatmap, duration_hist, arrivals_hour_of_week,
  representative_curves, representative_shares, price_heatmap,
  price_timeseries (year daily / month of most expensive day / week of most
  negative prices).
- 02 mechanics: example_day_<rule> (Gantt colored by delivered power above
  stacked power per session, total without cap, cap line), one per distinct
  example day; requested_vs_delivered (up to 3 most-curtailed + uncurtailed
  sessions from the example days, power vs SOC).
- 03 load: load_year_month, load_example_days (1 min), load_heatmap,
  cap_share_heatmap, load_duration, cap_monthly, occupancy_heatmap.
- 04 sessions: soc_distributions, duration_vs_energy, target_by_hour.
- 05 cost: monthly_cost, weighted_price, daily_profile, load_vs_price.
- 06 montecarlo: kpi_distributions, convergence, profile_band.
Style (`plots/style.py`): Arial, fixed categorical order green, blue, purple,
pink, navy, black; with cap = green, without cap = purple, cap line = black
dashed; taxes and levies grey; sequential maps white to one hue; prices
diverging blue / grey / pink, centered at 0. No second y axis (stacked panels),
units in axis labels, full year aggregated to 15 min or coarser, dense layers
rasterized. Synthetic prices and placeholder assumptions are stated in figure
footnotes and on the title page.
DST: model time is naive local wall-clock time with 24 h every day. Heatmaps
grey out the nonexistent spring hour; the repeated autumn hour is shown once
(prices averaged at load time). Both are noted under each heatmap.
Runtime: about 30 plots render in parallel processes (default min(8, CPUs));
PDFs use Type 3 fonts (3x faster to write than Type 42). report.pdf merges the
per-plot PDFs with pypdf. Dummy data: 47 s for the full set on a busy laptop.

## Choice of k (2025-11-10)
`compare-k` on `sessions_dummy.csv` with 2025 DA prices, 50 runs each:
every k in {3, 5, 8, 12} overestimates annual energy vs. k = "all" by +1.7 to
+3.6 % (EUR/MWh within 0.07). The bias does not fall steadily with k and stays
below 1 % only from about k = 30, because medoids skew towards larger
batteries and higher mid-SOC power. Runtime does not depend on k, so cost runs
use k = "all". Small k are for communication (cluster plots), not for costing.

## Generic assumptions (keep configurable, never present as real data)
- Single-site default: chargers 150 kW DC each, grid cap 500 kW.
- Arrival SOC distribution, PPA price, forward prices, supplier service fee, sell-back
  spread, summer hedge ratio: placeholders.
- Vehicle mix: equal weight per distinct curve, NOT market shares, until a
  weights CSV is provided.
- Fastned curves reflect about 30 C battery conditions. Optional
  `vehicles.temperature_derating` (12 monthly factors on curve power), off by default.
- `charger_class` is kept in the curve data but not used yet.
