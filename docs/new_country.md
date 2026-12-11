# New country or client: entering the inputs

The model runs for any country without code changes. Everything that is specific to a country or
client lives in one project folder, `projects/<name>/`, with its own config that extends the base
`config.yaml`. Germany is the base config itself (`config.yaml` at the repository root).

## 1. Create the project
```
python -m chargepark new-project netherlands
```
This copies `projects/_template/` to `projects/netherlands/`:

| File | What goes in |
|---|---|
| `config.yaml` | country wording, taxes and levies, forward prices, file names; only what differs from the base |
| `site_workbook.xlsx` | one row per site (sheet `sites`), monthly demand (sheet `demand`); the `readme` sheet explains every column |
| `grid_tariffs.csv` | grid tariff per grid operator and year |
| `site_use_case.csv` | highway / urban / destination per site |
| `prices/` | day-ahead prices per year (and a solar profile if PPA strategies are used) |
| `sessions/` | session lists, if there are any |

Results go to `projects/<name>/results/` (not in git, like `results/`).

## 2. Fill in the inputs
Work through `config.yaml` from top to bottom; every block says what it expects. In short:

1. **Country** (`country`): name, adjective, day-ahead source, public holidays of the simulated year.
   These are the words the dashboard uses. `register` replaces any entry of the dashboard's
   assumptions register by its tag, e.g. the forward price source:
   `register: {F5: {src: "EEX Dutch power futures, traded 2024"}}`.
2. **Sites** (`site_workbook.xlsx`): `site_id`, `cpo`, `data_year`, `n_chargers`, `charger_kw` are
   required; `charger_mix` (e.g. `4x150;4x300`) for mixed sites; `grid_connection_kw` if known, else
   the model estimates it from the cabinets (base config `sites.grid_connection`); `dso_name` must
   match `grid_tariffs.csv`. Sheet `demand`: one row per site and month (`period` 1 to 12) with
   `sessions_per_day` and `avg_duration_min` (e.g. from Charging Radar). Rows with site_id `EXAMPLE`
   are ignored.
3. **Session lists** (optional, `sites.session_data`): files with one row per session (start time,
   plug-in time). Set `enabled: true`, list the files and map each name in the file to a site_id in
   `site_names`. Sites without a list get synthetic sessions from the demand sheet.
4. **Use case** (`site_use_case.csv`): `site_id,use_case,reason`, use case `highway`, `urban` or
   `destination`. It sets the arrival battery level in the SOC sensitivity. With session lists and site
   coordinates, `python scripts/classify_sites.py --config projects/<name>/config.yaml` applies the
   rule of the German project instead (needs `sites.motorway_access_file`, see section 5).
5. **Day-ahead prices** (`prices/DA_<year>.csv`): columns `timestamp` and `price_eur_mwh`, EUR/MWh,
   15-minute or hourly values, local time (or set `timestamps_tz`). One file per year; a year needs
   complete data (short gaps up to 2 hours are filled).
6. **Grid fees** (`grid_tariffs.csv`, model `components`): per grid operator (and year; empty year = all
   years) the charges that apply, all others empty or 0:

   | Column | Charged on |
   |---|---|
   | `fixed_eur_a` | each connection, per year (standing charge, metering) |
   | `peak_eur_per_kw_a` | the year's highest 15-minute peak (kW) |
   | `contract_eur_per_kw_a` | the contracted capacity = the site's grid connection (kW) |
   | `monthly_peak_eur_per_kw_month` | each month's highest 15-minute peak (kW) |
   | `energy_ct_per_kwh` | each kWh drawn from the grid |

   The German two-tariff model (2,500 full-load hours, tariffs in the workbook) is `threshold_pair`.
7. **Taxes and levies** (`taxes_levies.rates`, per year): flat ct/kWh, consumption bands
   (`{bands: [[10000, 10.15], [50000, 6.94], [10000000, 3.87], [null, 0.32]]}`, upper limit in kWh per
   site and year, last band `null`), a fixed amount per connection and year (`{fixed_eur_a: -635}`,
   negative for a reduction) or a split rate above a threshold (`{up_to: .., above: ..}`). Give each
   name a label in `taxes_levies.labels`. Never VAT.
8. **Sourcing** (`sourcing`): peak forward price per quarter and its low / high / neutral range. PPA
   strategies stay commented out until the terms are known; they need a solar profile
   (`prices/pv_profile_<year>_15min.csv`) and a PPA price.
9. **Dashboard** (optional): `dashboard.map` (GeoJSON outline), `dashboard.coordinates`
   (`site_id,lat,lon`), `dashboard.cpo_colors`. Without them the map is left out.
10. **Year comparison** (optional, step 4 of the dashboard): `year_compare.compare_year` and the prices
    of that year; grid tariffs of that year as rows in `grid_tariffs.csv`.

Placeholders must never look like real data: anything assumed goes into the assumptions register
(red "assumption" tags on the dashboard) with its source.

## 3. Check, then run
```
python -m chargepark check --config projects/<name>/config.yaml
```
Reads every input and builds every site exactly as the run does, without simulating. `ERROR` lines must
be fixed; `WARN` lines say what is missing or falls back to a default. Then, always with the same
`--config`:
```
python -m chargepark sites --quick          # 10 runs per site, a few minutes: look at the numbers first
python -m chargepark sites                  # full batch
python -m chargepark years                  # only with year_compare.compare_year
python -m chargepark sensitivity            # 56 batches, long
python -m chargepark dashboard              # projects/<name>/results/sites/<batch>/dashboard.html
```
A quick batch is not picked up by `dashboard`; pass it with `--batch` and `--sensitivity` to look at it.

## OpenStreetMap motorway access (only for classify_sites.py)
Overpass query (https://overpass-turbo.eu), export as CSV with `|` as separator and the columns
`type|id|lat|lon|highway|name`:
```
[out:csv(::type,::id,::lat,::lon,highway,name;true;"|")][timeout:180];
area["ISO3166-1"="NL"][admin_level=2]->.a;
(node["highway"="motorway_junction"](area.a); node["highway"="services"](area.a); way["highway"="services"](area.a););
out center;
```
