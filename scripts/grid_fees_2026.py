"""Build data/grid_fees/dso_tariffs_2026.csv: RLM medium-voltage (MS) network fees
2026 per DSO of the site workbook (Jahresleistungspreissystem, both pairs).

Two sources, marked per row in column `method`:
  price_sheet       read from the DSO's 2026 price sheet (URL in `source`), checked:
                    both pairs give the same cost at 2,500 h (rounding only).
  bnetza_derived    ASSUMPTION (dashboard F-tag): the 2026 sheet could not be read
                    (download refused or not found, 2026-12-04). The >= 2,500 h pair is
                    the BNetzA Energiemonitoring list 2026 (data/grid_fees/nne-liste-...,
                    DSO-reported, not audited; it equals the price sheet for 8 of the 9
                    DSOs read here). The < 2,500 h pair is the DSO's 2025 pair scaled by
                    the change of the cost at 2,500 h (LP + 25 x AP), which keeps the
                    2025 split between capacity and energy price (checked on the 9 read
                    sheets: below-pair cost within a few percent).

    python scripts/grid_fees_2026.py
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
WB = ROOT / "data/sites/EV_charging_park_cost_model_checked.xlsx"
BNETZA = ROOT / "data/grid_fees/nne-liste-fuer-smard-2020-2026-data-data.xlsb"
OUT = ROOT / "data/grid_fees/dso_tariffs_2026.csv"

# Read on 2026-12-04 from the 2026 price sheets (MS withdrawal, RLM, Jahresleistungspreissystem):
# LP below (EUR/kW/a), AP below (ct/kWh), LP above, AP above, URL
SHEETS = {
    "Braunschweiger Netz GmbH (BS|NETZ)": (39.29, 5.48, 148.67, 1.11,
        "https://www.bs-netz.de/fileadmin/BSNetz/Main_Menu/Partner/Stromlieferanten/Download___Links/Preisblatt-Strom-2026-Stand-19.12.2025-BSNETZ.pdf"),
    "Energie- und Wasserversorgung Hamm GmbH": (15.77, 4.48, 115.77, 0.48,
        "https://www.ewv-hamm-netz.de/fileadmin/04-Partnerfirmen/Downloads/Preisblatt_Netznutzungsentgelte_Strom_2026.pdf"),
    "Netze BW GmbH": (16.61, 6.32, 148.05, 1.06,
        "https://assets.cdn.netze-bw.de/xytfb1vrn7of/7eQvxehZzn3ECbR9rALmyD/ecc795b9dcd666ce1f53d9d04362a321/netzentgelte-strom-netze-bw-gmbh-2026.pdf"),
    "Energieversorgung Halle Netz GmbH": (21.62, 7.35, 169.18, 1.45,
        "https://netzhalle.de/sixcms/media.php/233/Netzentgelte_Strom_2026_Preisblatt_1.pdf"),
    "Albwerk GmbH & Co. KG": (14.96, 6.39, 144.71, 1.20,
        "https://www.albwerk.de/de/Metanavigation/Stromnetz/Albwerk-Netze/Stromnetz/Preisblatt-Netzentgelte-ab-2026-V2-N045.pdf"),
    "SWK Stadtwerke Kaiserslautern Versorgungs-AG": (17.84, 5.56, 130.34, 1.06,
        "https://www.swk-kl.de/_Resources/Persistent/2/4/c/5/24c5f8b74cea036c0173e9b36f76b091f1a7d7ea/SWKVersorgung_Preisblatt_Netznutzung_Strom-01-01-2026.pdf"),
    "LSW Netz GmbH & Co. KG": (18.46, 5.42, 117.00, 1.47,
        "https://www.lsw-netz.de/fileadmin/user_upload/lsw-netz/strom/netznutzung/Preisblatt_f%C3%BCr_Netznutzung_Strom_01.01.-31.12.2026_endg_20251219.pdf"),
    "RheinNetz GmbH": (21.41, 4.56, 103.84, 1.26,
        "https://web.cdn.rheinnetz.de/cms/dokumente/netzentgelte-strom/netzentgelte-strom-ab-dem-01.01.2026.pdf"),
    "EGT Energie GmbH": (13.63, 8.00, 208.12, 0.22,
        "https://www.egt-energie.de/fileadmin/egt/EGT_Energie/Veroeffentlichungspflichten/Strom/2026_NNE_EGT_Strom.pdf"),
}
# Name in the BNetzA list when it differs from a plain substring of the workbook name
BNETZA_NAME = {"Braunschweiger Netz GmbH (BS|NETZ)": "Braunschweiger Netz GmbH"}
COLS = ["lp_below_2500h_eur_per_kw_a", "ap_below_2500h_ct_per_kwh",
        "lp_above_2500h_eur_per_kw_a", "ap_above_2500h_ct_per_kwh"]


def bnetza_2026() -> pd.DataFrame:
    x = pd.read_excel(BNETZA, sheet_name="Netzentgelte Strom 2026", engine="calamine", header=None)
    d = x.iloc[2:, :3].copy()
    d.columns = ["dso", "lp", "ap"]
    return d


def main() -> None:
    s = pd.read_excel(WB, sheet_name="sites", engine="calamine")
    dsos = s.drop_duplicates("dso_name").set_index("dso_name")
    bn = bnetza_2026()
    rows = []
    for dso, r in dsos.iterrows():
        c25 = r["lp_above_2500h_eur_per_kw_a"] + 25 * r["ap_above_2500h_ct_per_kwh"]
        if dso in SHEETS:
            *v, url = SHEETS[dso]
            gap = (v[0] + 25 * v[1]) - (v[2] + 25 * v[3])
            assert abs(gap) < 0.5, f"{dso}: pairs differ by {gap:.2f} EUR/kW at 2,500 h"
            rows.append({"dso_name": dso, **dict(zip(COLS, v)), "method": "price_sheet", "source": url})
            continue
        key = BNETZA_NAME.get(dso, dso)
        m = bn[bn["dso"].astype(str).str.strip() == key]
        if len(m) != 1:
            raise SystemExit(f"{dso}: {len(m)} rows in the BNetzA 2026 list")
        lp_a, ap_a = float(m["lp"].iloc[0]), float(m["ap"].iloc[0])
        k = (lp_a + 25 * ap_a) / c25
        rows.append({"dso_name": dso, COLS[0]: round(r["lp_below_2500h_eur_per_kw_a"] * k, 2),
                     COLS[1]: round(r["ap_below_2500h_ct_per_kwh"] * k, 2), COLS[2]: lp_a, COLS[3]: ap_a,
                     "method": "bnetza_derived",
                     "source": f"BNetzA Energiemonitoring 2026 (>= 2,500 h pair); < 2,500 h = 2025 pair x {k:.3f}"})
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False, float_format="%.4g")
    print(out[["dso_name", *COLS, "method"]].to_string(index=False))
    print(f"{OUT.relative_to(ROOT)}: {len(out)} DSOs, {int((out.method == 'price_sheet').sum())} from price sheets")


if __name__ == "__main__":
    main()
