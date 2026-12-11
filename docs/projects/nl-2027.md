# Project: CPO electricity cost benchmark, Netherlands

Branch `nl-cost-model`, created 2026-12-11 from `de-cost-model` (db9369f, the German model as handed over:
load management as a share of the grid connection, grid connection by site size, hedging strategies,
dashboard with `--no-ppa` copy). Same model and commands as the German project; Dutch inputs replace the
German ones as they arrive. Until then every input, config value and result on this branch is still
GERMAN (see "What is still German"); nothing here is a Dutch result yet.

## Status (update at the end of every session)
- **Date:** 2026-12-11
- **Where things are:** branch created, no Dutch data received. `config.yaml`, `data/`, `results/` and
  `results/LATEST.md` are the German state of 2026-12-11; the German project continues on `de-cost-model`
  (`docs/projects/shell-de-2026.md` there).
- **Next:** decide whether to do the generalisation steps 4 to 6 (below) before the Dutch inputs go in;
  collect the inputs in the checklist; then replace the German inputs one group at a time, rerun with
  `--quick`, and mark every placeholder as an assumption on the dashboard (F tags).

## Dutch inputs needed (checklist)
Status: open = not received; each item to be confirmed with the source before use.
1. Sites: site list with address, operator, charger mix (kW per outlet), grid operator, connection
   size if known (workbook in the format of `data/sites/EV_charging_park_cost_model_checked.xlsx`). open
2. Demand: session lists (start and plug-in time) per site, or Charging Radar monthly metrics. open
3. Day-ahead prices: Netherlands bidding zone, 15-minute values, the analysis year(s)
   (replaces `data/prices/DA_{year}_15min_Germany_SMARD.nc`; source to agree). open
4. Solar profile for the PPA strategies: Dutch national profile (replaces `pv_profile_{year}_15min.csv`). open
5. Grid fees: tariffs of the Dutch grid operators per site. The German model uses a capacity price and
   an energy price below / above 2,500 full-load hours (`gridfees.py`, `config.yaml` section `grid_fees`);
   the Dutch tariff structure is different and needs its own module (see step 4 below). open
6. Taxes and levies: Dutch energy tax and any other per-kWh charges for the year(s), with their bands
   (the German module `levies.py` has electricity tax, Paragraph 19 surcharge, offshore and CHP levies,
   concession fee). open
7. Public holidays and peak-hour definition for the hedges (forward product and peak hours of the Dutch
   market). open
8. Forward / hedge prices and PPA prices for the Netherlands (replaces config `sourcing`). open
9. Sourcing strategies and supplier service fee from the Dutch counterpart, if different. open
10. Provided cost split for the plausibility check (German: `CLIENT_SHARES` in `sensitivity.py`). open

## What is still German on this branch
- `config.yaml`: sites workbook, CPO list, prices, grid fees, levies (2025 and 2026), sourcing and hedge
  prices, year comparison, use case rules, CPO colours.
- Code: `gridfees.py` (2,500 h tariff pair), `levies.py` (German levies), `dashboard.py`
  (`HOLIDAYS_2025` German holidays, "SMARD" price source wording), `sensitivity.py` (`CLIENT_SHARES`),
  dashboard and report wording (DSO, Stromsteuer, German grid operators).
- Data and results: everything in `data/` and `results/` is the German project.

## Generalisation before the Dutch inputs (open decision, from 2026-11-26)
Agreed then to do when a second country starts:
4. Country layer: grid fee and levy modules per country, holidays, price source, wording (config key
   `country`), and one project folder per engagement (config, workbook, scripts; results under
   `results/<project>/`); CLIENT_SHARES and strategy naming into the project config.
5. One reusable Charging Radar command (CR export + site list -> demand sheet + check report).
6. Raw client data (CR exports, client mails) out of git; only derived workbooks and scripts committed.
Doing 4 on `de-cost-model` first and merging it into this branch keeps one code base for both countries;
doing it only here would fork the model.
