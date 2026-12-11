# Project: CPO electricity cost benchmark, Netherlands

Branch `nl-cost-model`, created 2026-12-11 from `de-cost-model`, with the country layer merged in
(`a63a473`): the Dutch project lives in `projects/netherlands/` (config that extends the German base
config, site workbook, grid tariff CSV, use case CSV, `prices/`, `sessions/`). No code change is needed
for the Dutch inputs. Step-by-step: `docs/new_country.md`. Nothing here is a Dutch result yet.

## Status (update at the end of every session)
- **Date:** 2026-12-11
- **Where things are:** country layer merged; `projects/netherlands/` set up from the template (country NL,
  time zone Europe/Amsterdam, grid fee model `components`, no PPA strategies). No Dutch data received:
  the workbook, tariffs, taxes and forward prices are empty placeholders. The German project and its
  results (root `config.yaml`, `data/`, `results/`) stay as they are and continue on `de-cost-model`.
- **Next:** the project lead enters the Dutch inputs (checklist below) in `projects/netherlands/`, runs
  `python -m chargepark check --config projects/netherlands/config.yaml` until 0 errors, then `sites --quick`,
  `sites`, `sensitivity`, `dashboard` with the same `--config`. Every placeholder goes into the
  assumptions register (`country.register`) as an assumption.

## Dutch inputs needed (checklist)
Status: open = not received; each item to be confirmed with the source before use. Where it goes in brackets.
1. Sites: address, operator, charger mix (kW per outlet), grid operator, connection size if known
   (`site_workbook.xlsx`, sheet `sites`). open
2. Demand: session lists (start and plug-in time) per site (`sessions/`, config `sites.session_data`), or
   Charging Radar monthly metrics (workbook sheet `demand`). open
3. Use case per site: highway / urban / destination (`site_use_case.csv`). open
4. Day-ahead prices: Netherlands bidding zone, 15-minute values, the analysis year(s)
   (`prices/DA_<year>.csv`; source to agree, e.g. ENTSO-E). open
5. Grid fees: tariffs of the Dutch grid operators (e.g. Liander, Stedin, Enexis): fixed charges,
   contracted capacity (kW contract), monthly peak (kW max) and energy components per operator and year
   (`grid_tariffs.csv`). open
6. Taxes: energy tax bands and the tax reduction per connection for the year(s) (`taxes_levies.rates`
   as `bands` and `fixed_eur_a`). open
7. Public holidays (`country.holidays`) and the peak-hour definition of the Dutch forward product
   (`sourcing.peak_hours`). open
8. Forward peak prices per quarter with low / high range (`sourcing.forward`, `sourcing.ranges`); PPA
   price and Dutch solar profile only if PPA strategies are wanted. open
9. Sourcing strategies and supplier service fee from the Dutch counterpart, if different. open
10. Provided cost split for the plausibility check, if any (`sensitivity.reported_cost_shares`). open

## Still open from the generalisation (2026-11-26)
- One reusable Charging Radar command (CR export + site list -> demand sheet + check report); for now the
  demand sheet is filled by hand or with a script per project.
- Raw client data (CR exports, client mails) out of git; only derived workbooks and scripts committed.
