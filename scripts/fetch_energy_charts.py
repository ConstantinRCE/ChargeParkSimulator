"""Download day-ahead prices (DE-LU) and public net solar generation (DE) of one
year from the public Energy-Charts API (Fraunhofer ISE; prices CC BY 4.0 from
Bundesnetzagentur | SMARD.de) and write them in the model's input formats:

  data/prices/DA_<year>_15min_Germany_SMARD.nc   variable "EUR per MWh", coordinate time,
                                                 naive German local time (as the 2025 file)
  data/prices/pv_profile_<year>_15min.csv        timestamp, pv_share (sums to 1.0)

Alignment as the DA loader and scripts/export_pv_profile.py: local wall clock, the
repeated October hour averaged, the spring gap left out (the loader fills it).
With --check-workbook the overlap with sheet TS_<year> of the sourcing workbook is
compared (the workbook's 2026 block ends 19.11.2026).

    python scripts/fetch_energy_charts.py --year 2026 --end 2026-12-01 --check-workbook
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
WB = ROOT / "data/sensitivities/Sourcing_Sensitivities_Model_Inputs_v2.1.xlsx"
API = "https://api.energy-charts.info"
TZ = "Europe/Berlin"


def _get(url: str, tries: int = 6) -> dict:
    """GET with backoff on HTTP 429 (the API limits request rates)."""
    req = urllib.request.Request(url, headers={"User-Agent": "chargepark-model"})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 or i == tries - 1:
                raise
            time.sleep(30 * (i + 1))


def _local(unix) -> pd.DatetimeIndex:
    return pd.to_datetime(np.asarray(unix), unit="s", utc=True).tz_convert(TZ).tz_localize(None)


def fetch(year: int, end: str) -> tuple[pd.Series, pd.Series]:
    """15-min DA EUR/MWh and solar MW on naive local time, start of year to `end` (exclusive)."""
    a = pd.Timestamp(f"{year}-01-01").tz_localize(TZ).isoformat().replace("+", "%2B")
    b = pd.Timestamp(end).tz_localize(TZ).isoformat().replace("+", "%2B")
    p = _get(f"{API}/price?bzn=DE-LU&start={a}&end={b}")      # one request per series (rate limit)
    w = _get(f"{API}/public_power?country=de&start={a}&end={b}")
    sol = next(t for t in w["production_types"] if t["name"] == "Solar")
    print(f"  {len(p['price'])} prices, {len(sol['data'])} solar values")
    # repeated October hour averaged
    da_s = pd.Series(p["price"], index=_local(p["unix_seconds"]), dtype=float).groupby(level=0).mean()
    pv_s = pd.Series(sol["data"], index=_local(w["unix_seconds"]), dtype=float).groupby(level=0).mean()
    end_ts = pd.Timestamp(end)
    return da_s[da_s.index < end_ts], pv_s[pv_s.index < end_ts]


def check_workbook(year: int, da: pd.Series, pv: pd.Series, workbook: Path) -> None:
    ts = pd.read_excel(workbook, sheet_name=f"TS_{year}", header=3, engine="calamine")
    t = pd.to_datetime(ts["Start (local)"])
    for name, col, s in (("DA", "DA EUR/MWh", da), ("solar", "Solar DE MW", pv)):
        w = pd.Series(pd.to_numeric(ts[col], errors="coerce").to_numpy(), index=t).groupby(level=0).mean()
        both = pd.concat([w, s], axis=1, keys=["wb", "api"]).dropna()
        d = (both["api"] - both["wb"]).abs()
        print(f"  check {name} vs TS_{year}: {len(both)} common quarter hours, mean |diff| {d.mean():.4f}, "
              f"max {d.max():.4f}, means {both['wb'].mean():.3f} / {both['api'].mean():.3f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--end", required=True, help="exclusive end date, e.g. 2026-12-01")
    ap.add_argument("--check-workbook", action="store_true")
    ap.add_argument("--workbook", default=str(WB))
    a = ap.parse_args()
    da, pv = fetch(a.year, a.end)
    if a.check_workbook:
        check_workbook(a.year, da, pv, Path(a.workbook))

    import xarray as xr
    ds = xr.Dataset({"EUR per MWh": ("time", da.to_numpy())}, coords={"time": da.index.to_numpy()},
                    attrs={"title": f"DA price {a.year}", "data_source": "SMARD via Energy-Charts API (CC BY 4.0)",
                           "time_used_in_timeseries": "German time", "time_resolution": "15min",
                           "unit_of_values": "EUR per MWh", "year": a.year,
                           "coverage": f"{da.index.min()} to {da.index.max()}"})
    nc = ROOT / f"data/prices/DA_{a.year}_15min_Germany_SMARD.nc"
    ds.to_netcdf(nc, engine="h5netcdf")
    grid = pd.date_range(f"{a.year}-01-01", pd.Timestamp(a.end) - pd.Timedelta(minutes=15), freq="15min")
    mw = pv.reindex(grid).interpolate(limit=8).fillna(0.0).clip(lower=0.0)
    out = pd.DataFrame({"timestamp": grid.strftime("%Y-%m-%d %H:%M"), "pv_share": mw / mw.sum()})
    csv = ROOT / f"data/prices/pv_profile_{a.year}_15min.csv"
    out.to_csv(csv, index=False, float_format="%.10g")
    peak = (grid.day_of_week < 5) & (grid.hour >= 8) & (grid.hour < 20)
    print(f"{nc.relative_to(ROOT)}: {len(da)} values, {da.index.min()} to {da.index.max()}, mean {da.mean():.2f} EUR/MWh")
    print(f"{csv.relative_to(ROOT)}: {len(out)} rows, peak-hour share {out.pv_share[peak].sum():.3f}")


if __name__ == "__main__":
    main()
