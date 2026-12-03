"""Export the German solar profile of one year from the sourcing workbook to
data/prices/pv_profile_<year>_15min.csv (column pv_share, sums to 1.0).

Source: sheet TS_<year> of data/sensitivities/Sourcing_Sensitivities_Model_Inputs_v2.1.xlsx,
column "Solar DE MW" (public net solar generation DE, Energy-Charts / SMARD).
Aligned like the DA loader: local wall clock, duplicated autumn hour averaged,
spring gap filled by interpolation, then renormalised to 1.0 (workbook Test 4).

    python scripts/export_pv_profile.py --year 2025
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
WB = ROOT / "data/sensitivities/Sourcing_Sensitivities_Model_Inputs_v2.1.xlsx"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2025)
    ap.add_argument("--workbook", default=str(WB))
    a = ap.parse_args()
    ts = pd.read_excel(a.workbook, sheet_name=f"TS_{a.year}", header=3, engine="calamine")
    t = pd.to_datetime(ts["Start (local)"])
    mw = pd.Series(pd.to_numeric(ts["Solar DE MW"], errors="coerce").to_numpy(), index=t)
    mw = mw.groupby(level=0).mean()                      # duplicated local hour in October
    grid = pd.date_range(f"{a.year}-01-01", mw.index.max(), freq="15min")  # 2026: data end 19.11.
    mw = mw.reindex(grid).interpolate(limit=8).fillna(0.0).clip(lower=0.0)
    out = pd.DataFrame({"timestamp": grid.strftime("%Y-%m-%d %H:%M"), "pv_share": mw / mw.sum()})
    dst = ROOT / f"data/prices/pv_profile_{a.year}_15min.csv"
    out.to_csv(dst, index=False, float_format="%.10g")
    print(f"{dst.relative_to(ROOT)}: {len(out)} rows, sum {out.pv_share.sum():.6f}, "
          f"peak-hour share {out.pv_share[(grid.day_of_week < 5) & (grid.hour >= 8) & (grid.hour < 20)].sum():.3f}")


if __name__ == "__main__":
    main()
