"""Use case per site (highway / destination / urban), written to sites.use_case_file.

    python scripts/classify_sites.py [--config projects/<name>/config.yaml]

Inputs from the config: sites.use_case_file (output), dashboard.coordinates (site_id, lat, lon),
sites.motorway_access_file (OpenStreetMap motorway junctions and service areas, see below) and the
session lists (sites.session_data). Sites without a session list are skipped: write their use
case by hand in the csv (columns site_id, use_case, reason).

Rule (config sites.use_case_rule, applied in order; user, 2026-12-03):
1 highway = motorway junction or service area within max_km (straight line) AND weekend index of at
  least min_weekend_index.
2 destination = a known retail / leisure host (destination_hosts: charging is incidental to a visit)
  OR a shop-hours pattern: Sunday share of sessions below destination_max_sunday_share AND share of
  sessions starting 22:00 to 06:00 below destination_max_night_share (shops in Germany close on Sundays
  and at night).
3 urban = everything else (in-town fuel stations and hubs, open around the clock).
All tests use data that does not depend on the model results. Weekend index, Sunday and night shares
come from recorded months only (no filled months). The published study (Silber et al. 2024) splits only
highway vs. the rest, so destination sites use its non-highway ("urban") values.
`override` in the csv (highway / destination / urban, kept on rerun) wins over the rule.
Motorway data: OpenStreetMap contributors (ODbL), e.g. data/geo/osm_motorway_access_de.csv
(highway=motorway_junction and highway=services in Germany, downloaded 2026-12-02). Columns
type|id|lat|lon|highway|name, '|'-separated; for another country the Overpass query in
docs/new_country.md gives the same file.
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from chargepark.config import load_config
from chargepark.io import year_start
from chargepark.metered import fill_months, load_session_data

ROOT = Path(__file__).resolve().parents[1]


def km(lat, lon, la, lo):
    lat, lon, la, lo = map(np.radians, (lat, lon, la, lo))
    return 12742 * np.arcsin(np.sqrt(np.sin((la - lat) / 2) ** 2
                                     + np.cos(lat) * np.cos(la) * np.sin((lo - lon) / 2) ** 2))


def patterns(raw: pd.DataFrame, sid: str, year: int, cfg: dict) -> tuple[float, int, float, float]:
    """Weekend index, recorded months, Sunday share and night share (22:00 to 06:00)."""
    s = ((pd.DatetimeIndex(raw["start"]) - year_start(year)) // pd.Timedelta(minutes=1)).to_numpy(np.int64)
    _, _, info = fill_months(s, np.ones_like(s), year, cfg["sites"], sid)
    ok = set(info.loc[info["status"] == "ok", "month"])
    st = raw["start"][raw["start"].dt.month.isin(ok)]
    days = pd.date_range(st.min().normalize(), st.max().normalize(), freq="D")
    days = days[days.month.isin(list(ok))]
    per_day = len(st) / len(days)
    per_we = (st.dt.day_of_week >= 5).sum() / (days.day_of_week >= 5).sum()
    h = st.dt.hour
    return per_we / per_day, len(ok), float((st.dt.day_of_week == 6).mean()), float(((h >= 22) | (h < 6)).mean())


def reason(near: bool, pattern: bool, host: str, shop: bool, ov: str) -> str:
    if ov:
        return f"set by hand: {ov}"
    if near and pattern:
        return "highway: close to a motorway and weekend pattern"
    hw = ("close to a motorway, but no weekend pattern" if near else
          "weekend pattern, but not close to a motorway" if pattern else "not close to a motorway, no weekend pattern")
    if host and shop:
        return f"destination: {host}, shop-hours pattern; {hw}"
    if host:
        return f"destination: {host}; {hw}"
    if shop:
        return f"destination: shop-hours pattern; {hw}"
    return f"urban: no destination host or shop-hours pattern; {hw}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    cfg = load_config(ap.parse_args().config)
    OUT = Path(cfg["sites"]["use_case_file"])
    rule_cfg = cfg["sites"]["use_case_rule"]
    max_km, min_we = rule_cfg["max_km"], rule_cfg["min_weekend_index"]
    max_sun, max_night = rule_cfg["destination_max_sunday_share"], rule_cfg["destination_max_night_share"]
    hosts = rule_cfg.get("destination_hosts") or {}
    osm = pd.read_csv(cfg["sites"]["motorway_access_file"], sep="|")
    osm.columns = ["type", "id", "lat", "lon", "highway", "name"]
    co = pd.read_csv(cfg["dashboard"]["coordinates"])
    old = pd.read_csv(OUT, dtype=str).set_index("site_id")["override"].dropna() if OUT.exists() else {}
    data = load_session_data(cfg)
    rows = []
    for _, c in co.iterrows():
        near = {}
        for kind in ("motorway_junction", "services"):
            q = osm[osm["highway"] == kind]
            near[kind] = float(km(c["lat"], c["lon"], q["lat"].to_numpy(), q["lon"].to_numpy()).min())
        sid = c["site_id"]
        if sid not in data:
            print(f"{sid}: no session list, skipped (set its use case by hand: override column)")
            continue
        we, n, sun, night = patterns(data[sid][0], sid, int(cfg["year_compare"]["base_year"]), cfg)
        d = min(near.values())
        nm, wp, host = d <= max_km, we >= min_we, str(hosts.get(sid, ""))
        shop = sun < max_sun and night < max_night
        rule = "highway" if nm and wp else "destination" if host or shop else "urban"
        ov = old[sid] if sid in old else ""
        rows.append({"site_id": sid, "use_case": ov or rule, "override": ov, "rule": rule,
                     "km_motorway_junction": round(near["motorway_junction"], 2),
                     "km_service_area": round(near["services"], 2), "weekend_index": round(we, 2),
                     "recorded_months": n, "near_motorway": nm, "weekend_pattern": wp,
                     "sunday_share": round(sun, 3), "night_share": round(night, 3), "host": host,
                     "shop_pattern": shop, "reason": reason(nm, wp, host, shop, ov)})
    df = pd.DataFrame(rows)
    df.to_csv(OUT, index=False)
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
