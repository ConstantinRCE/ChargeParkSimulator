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
  DC outlets). SUPERSEDED, see below.

Decisions of 2026-11-26 (user):
- ENBW_001: Mar to May 2025 CR shows 25 DC outlets (20x300) and about twice
  the sessions; June is nearly empty (outage). Mar to Jun are replaced by the
  mean of Feb and Jul 2025 (sessions, duration, utilization), i.e. the site as
  it stands with 16 chargers. SUPERSEDED, see below.
- ENBW_002 (opened Mar 2025), EWEGO_004 (Apr 2025), EWEGO_005 (May 2025): a
  full operating year instead of the part year, as for Aldi: the last 12 CR
  months complete for all three, Oct 2025 to Sep 2026 (EWEGO_004 has no Oct
  2026), mapped to calendar months and priced as 2025. A month missing in the
  window (EWEGO_005 Jul 2026) = mean of its neighbours.

Decision of 2026-11-30 (user):
- EWEGO_001: Jan 2025 is a data gap in CR (11.5 sessions/day, site median about
  41). The workbook holds 2025 only, so the model filled it from Feb alone.
  Replaced by the mean of CR Dec 2024 and Feb 2025 (the real months before and
  after; sessions, duration, utilization).

Superseded demand corrections (since 2026-11-27): the demand rows of ENBW_001
(Mar to Jun), ARAL_001 (Jan, Feb) and ENBW_002 (window) written here no longer
drive the results; these sites use metered session lists (config sites.session_data). The rows only
remain as the Charging Radar reference (sessions_in in demand_resolved.csv) and
for `sites --synthetic-sessions`. The ENBW_001 charger_mix correction, the DSO
notes and the EWEGO_001, EWEGO_004 and EWEGO_005 corrections are still in use.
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


# site_id: (CR file, location ids, month to replace, (year, month) of the CR months whose mean replaces it)
NEIGHBOURS = {
    "EWEGO_001": ("data/sites/ewe_go/20261119_ewe GO_CR.xlsx", ["290776491, 745200343"], 1,
                  [(2024, 12), (2025, 2)]),
}
REPLACE = {  # site_id: (months to replace, months whose mean replaces them)
    "ENBW_001": ([3, 4, 5, 6], [2, 7]),
}
WINDOW = {  # site_id: (CR file, location ids, first month, last month)
    "ENBW_002": ("data/sites/enbw/20261118_EnBW_CR.xlsx", ["1384372227"], "2025-10", "2026-09"),
    "EWEGO_004": ("data/sites/ewe_go/20261119_ewe GO_CR.xlsx", ["1591409245"], "2025-10", "2026-09"),
    "EWEGO_005": ("data/sites/ewe_go/20261119_ewe GO_CR.xlsx", ["86263084"], "2025-10", "2026-09"),
}
DEM = ("sessions_per_day", "avg_duration_min", "utilization_pct")
# DSO check of 2026-11-26 (public sources; the tariffs were already those of the named DSO)
DSO_NOTES = {
    "ARAL_001": "DSO check 2026-11-26: E.DIS Netz confirmed for Glasin (E.DIS named as grid operator in a 2026 outage report for Glasin; WEMAG is only the default supplier there).",
    "ARAL_004": "DSO check 2026-11-26: Netze BW confirmed (Boetzingen council minutes 26.04.2022 name the concession contract with Netze BW; concession re-tender announced, 2025 unaffected).",
    "ENBW_003": "DSO check 2026-11-26: EWE NETZ confirmed (grid owned by Stromnetz Delmenhorst GmbH & Co. KG, EWE NETZ 50.05 %, and leased to EWE NETZ, which operates it; EWE NETZ tariffs apply).",
    "ALDI_004": "DSO check 2026-11-26: Westnetz confirmed for the town of Schweich (concession of Schweich and its Ortsgemeinden with RWE/Westnetz until 2032; Westnetz named as operator of the grid in Schweich).",
    "ALDI_005": "DSO check 2026-11-26: Syna confirmed (all 29 registered plants in Oberhonnefeld-Gierend list Syna GmbH as grid operator, EnergyMap).",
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

    for sid, note in DSO_NOTES.items():
        i = s.index[s["site_id"] == sid]
        s.loc[i, "notes"] = s.loc[i, "notes"].fillna("").str.replace("DSO NOT CONFIRMED: ", "DSO assigned from directories: ") + " " + note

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

    for sid, (months, ref) in REPLACE.items():
        g = d[(d["site_id"] == sid)].set_index("period")
        new = g.loc[ref, list(DEM)].mean().round(2)
        for m in months:
            i = d.index[(d["site_id"] == sid) & (d["period"] == m)]
            old = d.loc[i, "sessions_per_day"].iloc[0]
            d.loc[i, list(DEM)] = new.to_numpy()
            d.loc[i, "notes"] = d.loc[i, "notes"].fillna("") + (
                f" CR check 2026-11-26: replaced by the mean of months {ref} (CR {old} sessions/day, unusual month).")
        print(f"{sid} months {months}: -> {new['sessions_per_day']} sessions/day, {new['avg_duration_min']} min")

    crs = {}
    for sid, (path, ids, month, ref) in NEIGHBOURS.items():
        cr = crs.setdefault(path, load_cr(ROOT / path))
        vals = [merged_month(cr, ids, y, m) for y, m in ref]
        new = {c: round(sum(v[c] for v in vals) / len(vals), 2) for c in DEM}
        i = d.index[(d["site_id"] == sid) & (d["period"] == month)]
        old = d.loc[i, "sessions_per_day"].iloc[0]
        for c in DEM:
            d.loc[i, c] = new[c]
        src = " and ".join(f"{y}-{m:02d}" for y, m in ref)
        d.loc[i, "notes"] = d.loc[i, "notes"].fillna("") + (
            f" CR check 2026-11-30: data gap (CR {old} sessions/day), replaced by the mean of CR {src}.")
        print(f"{sid} month {month}: sessions/day {old} -> {new['sessions_per_day']} (mean of CR {src})")

    for sid, (path, ids, first, last) in WINDOW.items():
        cr = crs.setdefault(path, load_cr(ROOT / path))
        x = cr[cr["Locationn_id"].isin(ids)].copy()
        x["ym"] = pd.PeriodIndex.from_fields(year=x["Year of Full Date"].astype(int),
                                             month=x["Month of Full Date"].astype(str).str.strip().map(MONTHS), freq="M")
        win = pd.period_range(first, last, freq="M")
        rows = {}
        for p in win:
            y = x[x["ym"] == p]
            if len(y):
                rows[p] = merged_month(cr, ids, p.year, p.month) | {"how": "CR"}
        for k, p in enumerate(win):  # missing month in the window: mean of the neighbours
            if p not in rows:
                nb = [rows[q] for q in (win[k - 1] if k else None, win[k + 1] if k + 1 < len(win) else None) if q in rows]
                rows[p] = {c: round(sum(r[c] for r in nb) / len(nb), 2) for c in DEM} | {"how": "mean of neighbours"}
        base = d[d["site_id"] == sid].iloc[0]
        keep = d["site_id"] != sid
        new = pd.DataFrame([{**base.to_dict(), "period": p.month, **{c: v[c] for c in DEM},
                             "notes": (f"DC only. CR month {p} (window {first} to {last}, priced as 2025; "
                                       f"{v['how']}). CR check 2026-11-26: full operating year instead of the 2025 part year.")}
                            for p, v in rows.items()]).sort_values("period")
        d = pd.concat([d[keep], new], ignore_index=True)
        i = s.index[s["site_id"] == sid]
        s.loc[i, "notes"] = s.loc[i, "notes"].fillna("") + (
            f" CR check 2026-11-26: demand = CR {first} to {last} mapped to calendar months (opened during 2025).")
        print(f"{sid}: window {first} to {last}, sessions/day " +
              " ".join(f"{p.month}:{v['sessions_per_day']}" for p, v in sorted(rows.items(), key=lambda t: t[0].month)))
    order = {k: i for i, k in enumerate(s["site_id"])}
    wb["demand"] = d.sort_values(["site_id", "period"], key=lambda c: c.map(order) if c.name == "site_id" else c)

    with pd.ExcelWriter(a.out, engine="xlsxwriter") as xw:
        for name, df in wb.items():
            df.to_excel(xw, sheet_name=name, index=False)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
