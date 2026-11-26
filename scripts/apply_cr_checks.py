"""Corrections from the Charging Radar (CR) cross-check (writes a NEW workbook).

  python scripts/apply_cr_checks.py [--base data/sites/EV_charging_park_cost_model_populated_aldi.xlsx]
      [--out data/sites/EV_charging_park_cost_model_checked.xlsx]

Check of 2026-11-26 against the CR exports in data/sites/<cpo>/: every demand
row of the base workbook equals one CR location (DC sessions / calendar days,
CR average session duration), and every charger_mix equals the CR DC outlets of
Dec 2025 (Aldi: Oct 2026), except:

- ENBW_001: charger_mix was the kick-off example (10x300;4x400); CR Dec 2025
  also lists 2x50 kW DC. Set to the CR year-end config like all other sites.
- ARAL_001 (Fuchsberg): in Jan and Feb 2025 CR splits the site into two
  records ("Am Fuchsberg 1", 9 DC, and "A20 Fuchsberg", 9 DC); from March it
  is one record with all 18 DC outlets. The base workbook used only the first
  record for Jan and Feb (about half the sessions). Both records are summed
  here (sessions added, duration weighted by sessions, utilization weighted by
  DC outlets).
"""

from __future__ import annotations

import argparse
import calendar
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
MONTHS = {m: i for i, m in enumerate(calendar.month_name) if m}

CHARGERS = {  # site_id: (charger_mix, note)
    "ENBW_001": ("10x300;4x400;2x50", "Charger mix = CR DC outlets Dec 2025 (was the kick-off example 10x300;4x400)."),
}
# site_id: (CR file, location ids of all records that form the site, months to rebuild)
MERGE = {
    "ARAL_001": ("data/sites/aral_pulse/20261118_Aral Pulse_CR.xlsx",
                 ["578400236, 578400311, 578400625", "578400386, 578400461, 578400536"], [1, 2]),
}


def load_cr(path: Path) -> pd.DataFrame:
    d = pd.read_excel(path, engine="calamine")
    d.columns = [str(c).strip() for c in d.columns]
    d["Locationn_id"] = d["Locationn_id"].astype(str)
    return d[d["Session Power Type"] == "DC"]


def merged_month(cr: pd.DataFrame, ids: list[str], year: int, month: int) -> dict:
    x = cr[cr["Locationn_id"].isin(ids) & (cr["Year of Full Date"] == year)
           & (cr["Month of Full Date"].astype(str).str.strip().map(MONTHS) == month)]
    n = x["Count of Sessions"].sum()
    days = calendar.monthrange(year, month)[1]
    return {"sessions_per_day": round(n / days, 2),
            "avg_duration_min": round((x["Count of Sessions"] * x["Avg. Session Duration"]).sum() / n, 2),
            "utilization_pct": round((x["Avg. Percentage Utilization"] * x["DC Outlets"]).sum() / x["DC Outlets"].sum(), 2),
            "n_records": len(x)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=ROOT / "data/sites/EV_charging_park_cost_model_populated_aldi.xlsx", type=Path)
    ap.add_argument("--out", default=ROOT / "data/sites/EV_charging_park_cost_model_checked.xlsx", type=Path)
    a = ap.parse_args()
    wb = pd.read_excel(a.base, sheet_name=None, engine="calamine")
    s, d = wb["sites"], wb["demand"]

    for sid, (mix, note) in CHARGERS.items():
        i = s.index[s["site_id"] == sid]
        kws = [float(k) for part in mix.split(";") for k in [part.split("x")[1]] * int(part.split("x")[0])]
        s.loc[i, ["charger_mix", "n_chargers", "charger_kw"]] = [mix, len(kws), max(kws)]
        s.loc[i, "notes"] = s.loc[i, "notes"].fillna("") + " CR check 2026-11-26: " + note
        print(f"{sid}: charger_mix -> {mix}")

    for sid, (path, ids, months) in MERGE.items():
        cr = load_cr(ROOT / path)
        year = int(s.loc[s["site_id"] == sid, "data_year"].iloc[0])
        for m in months:
            v = merged_month(cr, ids, year, m)
            i = d.index[(d["site_id"] == sid) & (d["period"] == m)]
            old = d.loc[i, "sessions_per_day"].iloc[0]
            for k in ("sessions_per_day", "avg_duration_min", "utilization_pct"):
                d.loc[i, k] = v[k]
            d.loc[i, "notes"] = d.loc[i, "notes"].fillna("") + (
                f" CR check 2026-11-26: sum of {v['n_records']} CR records ({'; '.join(ids)}), site split in CR this month.")
            print(f"{sid} {year}-{m:02d}: sessions/day {old} -> {v['sessions_per_day']}, "
                  f"duration {v['avg_duration_min']} min, utilization {v['utilization_pct']} %")

    with pd.ExcelWriter(a.out, engine="xlsxwriter") as xw:
        for name, df in wb.items():
            df.to_excel(xw, sheet_name=name, index=False)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
