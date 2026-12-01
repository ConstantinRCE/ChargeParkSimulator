"""Site coordinates for the dashboard map, from the Charging Radar exports.

  python scripts/site_coordinates.py [--workbook data/sites/EV_charging_park_cost_model_checked.xlsx]
      [--out data/sites/site_coordinates.csv]

Each workbook site is matched to its Charging Radar location(s) by postcode and
the start of the street name (the same rule as the CR cross-check); a site made
of several CR records (e.g. ARAL_001) gets the mean of their coordinates. The
output lists the matched CR address and location ids so every match can be
checked. Sites of an operator without a CR file are skipped (reported).
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
FILES = {"enbw": "enbw/20261118_EnBW_CR.xlsx", "aral": "aral_pulse/20261118_Aral Pulse_CR.xlsx",
         "ionity": "ionity/20261119_Ionity_CR.xlsx", "ewe": "ewe_go/20261119_ewe GO_CR.xlsx",
         "aldi": "aldi/20261125_Aldi_CR.xlsx"}


def norm(x) -> str:
    x = str(x).lower().replace("ß", "ss").replace("straße", "str").replace("strasse", "str")
    return re.sub(r"[^a-z0-9]", "", x)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workbook", type=Path, default=ROOT / "data/sites/EV_charging_park_cost_model_checked.xlsx")
    ap.add_argument("--out", type=Path, default=ROOT / "data/sites/site_coordinates.csv")
    a = ap.parse_args()
    sites = pd.read_excel(a.workbook, sheet_name="sites", engine="calamine")
    crs, rows = {}, []
    for _, s in sites.iterrows():
        key = next((k for k in FILES if k in str(s["cpo"]).lower().replace(" ", "")), None)
        if key is None:
            print(f"{s['site_id']}: no Charging Radar file for {s['cpo']}, skipped")
            continue
        if key not in crs:
            c = pd.read_excel(ROOT / "data/sites" / FILES[key], engine="calamine")
            c.columns = [str(x).strip() for x in c.columns]
            c["pc"] = c["Postal Code"].astype(str).str.replace(r"\.0$", "", regex=True).str.zfill(5)
            crs[key] = c.drop_duplicates("Locationn_id")
        c = crs[key]
        pc = str(s["postcode"]).replace(".0", "").zfill(5)
        m = c[c["pc"] == pc]
        st = norm(s["street"])[:6]
        m2 = m[m["Address"].map(norm).str.contains(st, regex=False)] if len(m) and st else m
        m = m2 if len(m2) else m
        if not len(m):
            print(f"{s['site_id']}: no CR location with postcode {pc}")
            continue
        rows.append({"site_id": s["site_id"], "lat": round(float(m["Latitude"].mean()), 5), "lon": round(float(m["Longitude"].mean()), 5),
                     "cr_location_ids": "; ".join(m["Locationn_id"].astype(str)), "cr_address": "; ".join(m["Address"].astype(str).str.strip().unique()),
                     "cr_city": str(m["City"].iloc[0]).strip(), "postcode": pc})
    out = pd.DataFrame(rows)
    out.to_csv(a.out, index=False, encoding="utf-8")
    print(f"{len(out)} sites -> {a.out}")


if __name__ == "__main__":
    main()
