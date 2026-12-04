"""Build data/grid_fees/dso_tariffs_2026.csv: RLM medium-voltage (MS) network fees
2026 per DSO of the site workbook (Jahresleistungspreissystem, both pairs).

Two sources, marked per row in column `method`:
  price_sheet       read from the DSO's 2026 price sheet (URL in `source`), checked:
                    both pairs give the same cost at 2,500 h (rounding only).
  bnetza_derived    ASSUMPTION (dashboard F-tag): the 2026 sheet could not be read
                    (host refuses automated downloads or is unreachable, 2026-12-04:
                    Stuttgart Netze, Westnetz, E.DIS, Syna, Bayernwerk, TraveNetz). The
                    >= 2,500 h pair is the BNetzA Energiemonitoring list 2026
                    (data/grid_fees/nne-liste-..., DSO-reported, not audited; it equals the
                    price sheet for 15 of the 16 DSOs read here, SWK repeated 2025).
                    The < 2,500 h pair is the DSO's 2025 pair scaled by the change of
                    the cost at 2,500 h (LP + 25 x AP), which keeps the 2025 split
                    between capacity and energy price (checked on the 16 read sheets:
                    mostly within a few percent, up to -17 % at Regionetz).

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
    # read 2026-12-04 (second round; net values where the sheet also shows gross)
    "Netz Leipzig GmbH": (12.16, 5.19, 101.62, 1.62,
        "https://files.l.de/lde-typo3/Netz/Downloads/Netznutzung/Strom/Netz_Leipzig_Preisblatt_NNE_Strom_2026_final.pdf"),
    "EWE NETZ GmbH": (11.49, 3.10, 67.24, 0.87,
        "https://www.ewe-netz.de/-/media/hip/ewe-netz/dokumente-cms/strom/strom-geschaeftskunden/preise-und-entgelte/nn_s_100_001_2026_02_24_ewe_netz_nne_strom_2026_web.pdf"),
    "Regionetz GmbH": (17.23, 5.34, 112.67, 1.52,
        "https://www.regionetz.de/de/Service/Downloads/20251212-Preisblaetter-Strom-Regionetz-2026.pdf"),
    "Stadtwerke Fröndenberg Wickede GmbH": (29.99, 7.81, 195.24, 1.20,
        "https://sfw-ruhr.de/wp-content/uploads/2025/12/Preisblatt-Strom-ab-01.01.2026.pdf"),
    "Osterholzer Stadtwerke GmbH & Co. KG": (19.71, 5.08, 126.69, 0.80,
        "https://osterholzer-stadtwerke.de/wp-content/uploads/2025/12/Preisblatt-NNE-Strom-2026-Osterholzer-SW.pdf"),
    "Stadtwerke Sangerhausen GmbH": (34.14, 4.57, 139.63, 0.35,
        "https://www.stadtwerke-sangerhausen.de/files/pdf_netz/stromnetz/netzzugang/strompbnetz26.pdf"),
    "Stadtwerke Neu-Isenburg GmbH": (27.27, 7.39, 175.56, 1.46,
        "https://www.swni.de/de/Fussnavigation/Netzinformationen/Stromnetz/Netzzugang-Entgelte/Endgueltige-NNE-Strom-2026-Neu-Isenburg.pdf"),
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
