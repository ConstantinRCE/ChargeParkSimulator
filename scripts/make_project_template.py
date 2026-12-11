"""Writes the input files of projects/_template/ (rerun after a change of the workbook columns):

  site_workbook.xlsx   empty site workbook: sheets sites, demand, arrival_profile, readme;
                       one EXAMPLE row per sheet (ignored by the model)
  grid_tariffs.csv     grid tariff per grid operator and year (grid fee model `components`)
  site_use_case.csv    use case per site, set by hand (or scripts/classify_sites.py)

Usage: python scripts/make_project_template.py
"""

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "projects" / "_template"

SITES = [  # column, description (readme sheet), example value
    ("site_id", "text; unique id, e.g. OPERATOR_001; used in every sheet and file", "EXAMPLE"),
    ("site_name", "text; name or address shown on the dashboard", "Example street 1, Example city"),
    ("cpo", "text; charge point operator (portfolio)", "Example CPO"),
    ("street", "text; street address", "Example street 1"),
    ("postcode", "text; keep leading zeros", "1234 AB"),
    ("city", "text; city (dashboard names sites by city)", "Example city"),
    ("data_year", "integer; year of the demand data and of the simulation, e.g. 2025", 2025),
    ("n_chargers", "integer; number of DC outlets", 8),
    ("charger_kw", "number; DC rating per outlet in kW; dominant rating if mixed", 300),
    ("charger_mix", "optional text; outlets per rating, format 4x150;4x300", "4x150;4x300"),
    ("grid_connection_kw", "optional number; contracted grid connection in kW; empty = estimated from the cabinets (sites.grid_connection)", None),
    ("dso_name", "text; grid operator; must match dso_name in grid_tariffs.csv (model components)", "Example DSO"),
    ("voltage_level", "optional text; voltage level of the connection", "MV"),
    ("grid_fee_source", "optional text; price sheet URL or other source (dashboard)", "https://example.org/tariffs-2025.pdf"),
    ("notes", "optional text", "Template row, ignored"),
]
DEMAND = [
    ("site_id", "text; as in sheet sites", "EXAMPLE"),
    ("period", "integer; month 1 to 12 (one row per month and day type)", 1),
    ("day_type", "text; all | weekday | weekend", "all"),
    ("sessions_per_day", "number; average DC sessions per day in that month", 40.0),
    ("avg_duration_min", "number; average plug-in time in minutes", 30.0),
    ("utilization_pct", "optional number; 0 to 100 (plausibility check only)", 12.0),
    ("utilization_definition", "optional text; time_occupied | energy_vs_capacity | other", "time_occupied"),
    ("avg_energy_kwh", "optional number; average energy per session, kWh", None),
    ("source", "text; e.g. Charging Radar export file name", "Example export"),
    ("notes", "optional text", "Template row, ignored"),
]
ARRIVAL = ([("site_id", "text; site_id, a CPO name (all its sites) or CPO_DEFAULT", "EXAMPLE"),
            ("day_type", "text; all | weekday | weekend", "all")]
           + [(f"h{h:02d}", f"number; percent of daily arrivals starting {h:02d}:00-{h:02d}:59", round(100 / 24, 4)) for h in range(24)])
GENERAL = [
    "Rows with site_id EXAMPLE are ignored. Delete them or keep them as a guide.",
    "Empty cells mean unknown. Do not write 0 for unknown values.",
    "Numbers only, with a decimal point; units are in the column name.",
    "Optional sheet arrival_profile: hourly arrival shares for sites without a session list.",
    "Sites with a session list (sites.session_data in the project config) use it; the demand sheet then only fills months without data.",
]
TARIFF_COLS = [
    ("dso_name", "grid operator, exactly as in the workbook column dso_name"),
    ("year", "tariff year; empty = all years"),
    ("fixed_eur_a", "fixed charges per connection and year (standing charge, metering), EUR"),
    ("peak_eur_per_kw_a", "per kW of the highest 15-minute peak of the year, EUR per kW and year"),
    ("contract_eur_per_kw_a", "per kW of contracted capacity (= grid connection of the site), EUR per kW and year"),
    ("monthly_peak_eur_per_kw_month", "per kW of each month's highest 15-minute peak, EUR per kW and month"),
    ("energy_ct_per_kwh", "per kWh drawn from the grid, ct"),
    ("source", "price sheet URL or document"),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    readme = pd.DataFrame([(g, "") for g in GENERAL]
                          + [(f"{sheet}.{c}", d) for sheet, cols in (("sites", SITES), ("demand", DEMAND), ("arrival_profile", ARRIVAL))
                             for c, d, _ in cols], columns=["field", "description"])
    sheets = {"sites": pd.DataFrame([{c: v for c, _, v in SITES}]),
              "demand": pd.DataFrame([{c: v for c, _, v in DEMAND}]),
              "arrival_profile": pd.DataFrame([{c: v for c, _, v in ARRIVAL}]),
              "readme": readme}
    with pd.ExcelWriter(OUT / "site_workbook.xlsx", engine="xlsxwriter") as xw:
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            for i, c in enumerate(df.columns):
                ws.set_column(i, i, 60 if (name, c) == ("readme", "description") else max(12, len(str(c)) + 2))
            ws.freeze_panes(1, 0)
    head = "".join(f"# {c}: {d}\n" for c, d in TARIFF_COLS)
    (OUT / "grid_tariffs.csv").write_text(
        "# Grid tariff per grid operator (grid_fees.model: components). One row per operator and year.\n"
        "# Leave a component empty or 0 if the tariff does not have it. Lines starting with # are ignored.\n"
        + head + ",".join(c for c, _ in TARIFF_COLS) + "\n"
        + "Example DSO,2025,1200,45.0,0,0,2.10,https://example.org/tariffs-2025.pdf\n", encoding="utf-8")
    (OUT / "site_use_case.csv").write_text(
        "site_id,use_case,reason\n"
        "EXAMPLE,highway,motorway service area (highway | urban | destination; this row is ignored)\n", encoding="utf-8")
    print(f"wrote site_workbook.xlsx, grid_tariffs.csv and site_use_case.csv in {OUT}")


if __name__ == "__main__":
    main()
