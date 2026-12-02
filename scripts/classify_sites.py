"""Use case per site (highway / urban), written to data/sites/site_use_case.csv.

    python scripts/classify_sites.py

highway = motorway junction or service area within max_km (straight line) AND weekend index of at
least min_weekend_index (config sites.use_case_rule); everything else is urban (incl. retail and destination sites, the same split as
in Silber et al. 2024). Both tests use data that does not depend on the model results. The weekend
index is sessions per weekend day relative to the average day, from recorded months only (no filled
months). `override` in the csv (highway / urban, kept on rerun) wins over the rule.
Motorway data: OpenStreetMap contributors (ODbL), data/geo/osm_motorway_access_de.csv
(highway=motorway_junction and highway=services in Germany, downloaded 2026-12-02).
"""
from pathlib import Path

import numpy as np
import pandas as pd

from chargepark.config import load_config
from chargepark.io import year_start
from chargepark.metered import fill_months, load_session_data

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/sites/site_use_case.csv"


def km(lat, lon, la, lo):
    lat, lon, la, lo = map(np.radians, (lat, lon, la, lo))
    return 12742 * np.arcsin(np.sqrt(np.sin((la - lat) / 2) ** 2
                                     + np.cos(lat) * np.cos(la) * np.sin((lo - lon) / 2) ** 2))


def weekend_index(raw: pd.DataFrame, sid: str, year: int, cfg: dict) -> tuple[float, int]:
    s = ((pd.DatetimeIndex(raw["start"]) - year_start(year)) // pd.Timedelta(minutes=1)).to_numpy(np.int64)
    _, _, info = fill_months(s, np.ones_like(s), year, cfg["sites"], sid)
    ok = set(info.loc[info["status"] == "ok", "month"])
    st = raw["start"][raw["start"].dt.month.isin(ok)]
    days = pd.date_range(st.min().normalize(), st.max().normalize(), freq="D")
    days = days[days.month.isin(list(ok))]
    per_day = len(st) / len(days)
    per_we = (st.dt.dayofweek >= 5).sum() / (days.dayofweek >= 5).sum()
    return per_we / per_day, len(ok)


def reason(d: float, we: float, max_km: float, min_we: float, ov: str) -> str:
    if ov:
        return f"set by hand: {ov}"
    near, pattern = d <= max_km, we >= min_we
    if near and pattern:
        return "both criteria met"
    if near:
        return "close to a motorway, but no weekend pattern"
    if pattern:
        return "weekend pattern, but not close to a motorway"
    return "neither criterion met"


def main():
    cfg = load_config(ROOT / "config.yaml")
    rule_cfg = cfg["sites"]["use_case_rule"]
    max_km, min_we = rule_cfg["max_km"], rule_cfg["min_weekend_index"]
    osm = pd.read_csv(ROOT / "data/geo/osm_motorway_access_de.csv", sep="|")
    osm.columns = ["type", "id", "lat", "lon", "highway", "name"]
    co = pd.read_csv(ROOT / "data/sites/site_coordinates.csv")
    old = pd.read_csv(OUT, dtype=str).set_index("site_id")["override"].dropna() if OUT.exists() else {}
    data = load_session_data(cfg)
    rows = []
    for _, c in co.iterrows():
        near = {}
        for kind in ("motorway_junction", "services"):
            q = osm[osm["highway"] == kind]
            near[kind] = float(km(c["lat"], c["lon"], q["lat"].to_numpy(), q["lon"].to_numpy()).min())
        we, n = weekend_index(data[c["site_id"]][0], c["site_id"], 2025, cfg)
        d = min(near.values())
        rule = "highway" if d <= max_km and we >= min_we else "urban"
        ov = old[c["site_id"]] if c["site_id"] in old else ""
        rows.append({"site_id": c["site_id"], "use_case": ov or rule, "override": ov, "rule": rule,
                     "km_motorway_junction": round(near["motorway_junction"], 2),
                     "km_service_area": round(near["services"], 2), "weekend_index": round(we, 2),
                     "recorded_months": n, "near_motorway": d <= max_km,
                     "weekend_pattern": we >= min_we, "reason": reason(d, we, max_km, min_we, ov)})
    df = pd.DataFrame(rows)
    df.to_csv(OUT, index=False)
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
