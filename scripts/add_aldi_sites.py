"""Add the client's 5 selected Aldi sites to the site workbook (writes a NEW file).

  python scripts/add_aldi_sites.py [--cr data/sites/aldi/20261125_Aldi_CR.xlsx]
      [--base data/sites/EV_charging_park_cost_model_populated.xlsx]
      [--out data/sites/EV_charging_park_cost_model_populated_aldi.xlsx]

Charging Radar (CR) export -> rows in the sheets `sites` and `demand`, same
conventions as the other CPOs: DC sessions only, sessions_per_day = CR Count of
Sessions / days, avg_duration_min = CR Avg. Session Duration, utilization_pct =
CR Avg. Percentage Utilization (time occupied).

Demand window: none of the five sites has a full 2025 in CR (two opened in
Nov 2025, one in Sep 2025, two have data only from May / Sep 2025). We use the
LAST 12 MONTHS with data (Nov 2025 to Oct 2026) per calendar month and keep
data_year 2025, i.e. a full operating year of demand priced with 2025 prices,
grid fees and levies. In the opening month, days = days open since the CR
creation date (else the partial month looks like a demand dip).

Grid fees: 2025 DSO price sheets, MS, Jahresleistungspreissystem (see GRID).
"""

from __future__ import annotations

import argparse
import calendar
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
MONTHS = {m: i for i, m in enumerate(calendar.month_name) if m}
WINDOW = pd.period_range("2025-11", "2026-10", freq="M")

# (CR location id, site_id, street, postcode, city)
SITES = [
    ("2033444713", "ALDI_001", "Otto-Hahn-Straße 19", "50997", "Köln"),
    ("1684190890, 1684190956, 734041143", "ALDI_002", "Rathenaustraße 9-13", "63263", "Neu-Isenburg"),
    ("1927410579", "ALDI_003", "Alte Landstraße 17", "78112", "Sankt Georgen im Schwarzwald"),
    ("1929622206, 1929622320, 661633255", "ALDI_004", "In den Schlimmfuhren 10", "54338", "Schweich"),
    ("2054207942, 2054207996, 2054208050", "ALDI_005", "Über dem Stellweg 5", "56587", "Oberhonnefeld-Gierend"),
]

STD = ("Standard 2025 RLM annual demand-charge tariff at MS; net prices excluding taxes, levies and VAT. "
       "Confirm actual connection/metering and any private or areal network.")
# site_id: dso, lp<2500, ap<2500, lp>=2500, ap>=2500, metering EUR/a (None = unknown), source, note
GRID = {
    "ALDI_001": ("RheinNetz GmbH", 25.20, 5.36, 122.21, 1.48, 221.28,
                 "https://web.cdn.rheinnetz.de/cms/dokumente/netzentgelte-strom/netzentgelte-strom-ab-dem-01.01.2025.pdf",
                 "RheinNetz (formerly Rheinische NETZGesellschaft) Preisblatt 4 MS; metering = Preisblatt 9 "
                 "Lastgangzaehler incl. Messung."),
    "ALDI_002": ("Stadtwerke Neu-Isenburg GmbH", 28.58, 7.65, 180.96, 1.56, 414.36,
                 "https://www.swni.de/de/Fussnavigation/Netzinformationen/Stromnetz/Preisblatt-NEV-Strom-2025-01-01.pdf",
                 "Price sheet valid from 01.01.2025; BNetzA list shows 170.62/1.47 (differs, price sheet used); "
                 "metering = MS-Lastprofilzaehler incl. monthly reading."),
    "ALDI_003": ("EGT Energie GmbH", 23.94, 9.34, 240.59, 0.67, None,
                 "https://www.egt-energie.de/fileadmin/egt/EGT_Energie/Veroeffentlichungspflichten/Strom/2025_NNE_EGT_Strom.pdf",
                 "EGT Preisblatt 1 MS (Stand Oktober 2024); EGT names St. Georgen as part of its grid area "
                 "(postcode not confirmed)."),
    "ALDI_004": ("Westnetz GmbH", 21.03, 7.10, 166.03, 1.30, None,
                 "https://www.westnetz.de/content/dam/revu-global/westnetz/documents/ueber-westnetz/unser-netz/netzentgelte-strom/preisblaetter-westnetz-strom-01-01-2025.pdf",
                 "DSO NOT CONFIRMED: Westnetz is the operator in Schweich per address directories; tariff as ENBW_005."),
    "ALDI_005": ("Syna GmbH", 17.55, 9.30, 209.74, 1.61, None,
                 "https://www.syna.de/content/dam/syna-de/dokumente/netz/netzentgelte-strom/preisblaetter-strom-2025-syna-gmbh.pdf",
                 "DSO NOT CONFIRMED: Syna network map 2023 and VG Puderbach newsletter list Syna for electricity; "
                 "tariff as ARAL_005."),
}


def dc_mix(outlets: str) -> list[tuple[int, float]]:
    out = []
    for part in str(outlets).split(","):
        part = part.strip()
        if "xDC-" in part:
            n, kw = part.split("xDC-")
            out.append((int(n), float(kw.lower().replace("kw", ""))))
    return out


def load_cr(path: Path) -> pd.DataFrame:
    df = pd.read_excel(path, engine="calamine")
    df.columns = [c.strip() for c in df.columns]
    df = df.dropna(subset=["Year of Full Date", "Month of Full Date"])
    df["lid"] = df["Locationn_id"].astype(str).str.replace(r"\.0$", "", regex=True)
    df["period"] = pd.PeriodIndex.from_fields(year=df["Year of Full Date"].astype(int),
                                              month=df["Month of Full Date"].map(MONTHS), freq="M")
    df["created"] = pd.to_datetime(df["Creation Date"].astype(str).str.replace(" ", " ").str.strip(),
                                   format="mixed", errors="coerce")
    return df


def build(cr: pd.DataFrame, cols_sites, cols_demand, source_name: str):
    site_rows, dem_rows = [], []
    for lid, sid, street, plz, city in SITES:
        d = cr[(cr["lid"] == lid) & (cr["Session Power Type"] == "DC")].sort_values("period")
        if d.empty:
            raise SystemExit(f"{sid}: location {lid} not found in the CR export")
        last = d.iloc[-1]
        mix = dc_mix(last["Outlets"])
        n = sum(k for k, _ in mix)
        kw_dom = max(mix, key=lambda t: (t[0], t[1]))[1]
        created = d["created"].dropna().min()
        w = d[d["period"].isin(WINDOW)]
        dso, lpb, apb, lpa, apa, met, src, note = GRID[sid]
        site_rows.append({
            "site_id": sid, "site_name": f"ALDI SUED, {street}, {city}", "cpo": "Aldi", "street": street,
            "postcode": plz, "city": city, "data_year": 2025, "n_chargers": n, "charger_kw": kw_dom,
            "charger_mix": ";".join(f"{k}x{kw:g}" for k, kw in mix), "grid_connection_kw": np.nan,
            "dso_name": dso, "voltage_level": "MS", "lp_below_2500h_eur_per_kw_a": lpb,
            "ap_below_2500h_ct_per_kwh": apb, "lp_above_2500h_eur_per_kw_a": lpa, "ap_above_2500h_ct_per_kwh": apa,
            "metering_fee_eur_a": np.nan if met is None else met, "grid_fee_year": 2025, "grid_fee_source": src,
            "ppa_share": np.nan, "ppa_price_eur_per_mwh": np.nan,
            "notes": (f"CR location id(s) {lid}; DC configuration of the latest CR month ({last['period']}); "
                      f"CR creation date {created:%Y-%m-%d}. Demand = last 12 months Nov 2025 to Oct 2026 "
                      f"mapped to calendar months, priced as 2025. {STD} {note}"),
        })
        for _, r in w.iterrows():
            p = r["period"]
            days = p.days_in_month
            opening = pd.notna(created) and created.to_period("M") == p
            if opening:
                days = max(1, (p.end_time.normalize() - created.normalize()).days + 1)
            dem_rows.append({
                "site_id": sid, "period": int(p.month), "day_type": "all",
                "sessions_per_day": round(float(r["Count of Sessions"]) / days, 2),
                "avg_duration_min": round(float(r["Avg. Session Duration"]), 2),
                "utilization_pct": round(float(r["Avg. Percentage Utilization"]), 2),
                "utilization_definition": "time_occupied", "avg_energy_kwh": np.nan, "source": source_name,
                "notes": (f"DC only. CR month {p} (last-12-month window, priced as 2025). sessions_per_day = "
                          f"CR Count of Sessions / {'days open since CR creation date (opening month)' if opening else 'calendar days'}; "
                          f"CR config {r['Outlets']}."),
            })
    return (pd.DataFrame(site_rows).reindex(columns=cols_sites),
            pd.DataFrame(dem_rows).reindex(columns=cols_demand))


def write_workbook(sheets: dict[str, pd.DataFrame], out: Path) -> None:
    with pd.ExcelWriter(out, engine="xlsxwriter") as xw:
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            ws.freeze_panes(1, 0)
            ws.autofilter(0, 0, len(df), max(len(df.columns) - 1, 0))
            bold = xw.book.add_format({"bold": True})
            for j, c in enumerate(df.columns):
                ws.write(0, j, c, bold)
                ws.set_column(j, j, min(max(12, len(str(c)) + 2), 40))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cr", default=ROOT / "data/sites/aldi/20261125_Aldi_CR.xlsx", type=Path)
    ap.add_argument("--base", default=ROOT / "data/sites/EV_charging_park_cost_model_populated.xlsx", type=Path)
    ap.add_argument("--out", default=ROOT / "data/sites/EV_charging_park_cost_model_populated_aldi.xlsx", type=Path)
    a = ap.parse_args()
    base = pd.read_excel(a.base, sheet_name=None, engine="calamine")
    sites, dem = build(load_cr(a.cr), base["sites"].columns, base["demand"].columns, a.cr.name)
    keep_s = base["sites"][~base["sites"]["site_id"].astype(str).str.startswith("ALDI_")]
    keep_d = base["demand"][~base["demand"]["site_id"].astype(str).str.startswith("ALDI_")]
    base["sites"] = pd.concat([keep_s, sites], ignore_index=True)
    base["demand"] = pd.concat([keep_d, dem], ignore_index=True)
    write_workbook(base, a.out)
    print(sites[["site_id", "city", "n_chargers", "charger_mix", "dso_name"]].to_string(index=False))
    print(dem.pivot(index="period", columns="site_id", values="sessions_per_day").to_string())
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
