"""Battery level at departure by operator, from plug-in times, for comparison with the published study.

    python scripts/departure_soc.py        (about 5 min; writes data/sites/departure_soc.csv)

Cases (2 Monte Carlo runs per site, reference run used):
  today            base case: one arrival SOC, stop at 80 %
  derived          base arrival SOC, no stop (target 100 %): what the plug-in time would allow
  derived_published published arrival SOC per use case, no stop
  mixed_target     option C: published arrival SOC, share of drivers continuing past 80 %
Derived values are an upper limit (plug-in time includes idle time) and follow from the assumed arrival SOC.
"""
import copy
import tempfile
from pathlib import Path

import pandas as pd

from chargepark.batch import run_sites
from chargepark.config import load_config

ROOT = Path(__file__).resolve().parents[1]
CPO = {"ENBW": "EnBW", "ARAL": "Aral Pulse", "EWEGO": "EWE Go", "IONITY": "Ionity", "ALDI": "Aldi"}


def case(cfg, name):
    c = copy.deepcopy(cfg)
    v = c["vehicles"]
    if name == "derived":
        v["target_soc"] = 1.0
    elif name == "derived_published":
        v["soc_profile"] = "published"
        for p in v["soc_profiles"]["published"].values():
            p["target_soc"] = 1.0
    elif name == "mixed_target":
        v["soc_profile"] = "mixed_target"
    return c


def main():
    cfg = load_config(ROOT / "config.yaml")
    use = pd.read_csv(cfg["sites"]["use_case_file"]).set_index("site_id")["use_case"]
    ev, cache, rows = cfg["vehicles"]["soc_evidence"], {}, []
    above = ev["above_pct"] / 100 + 1e-3
    for name in ("today", "derived", "derived_published", "mixed_target"):
        with tempfile.TemporaryDirectory() as tmp:
            b = run_sites(case(cfg, name), runs=2, root_dir=Path(tmp) / "b", cache=cache, log=lambda *a: None)
            d = pd.concat([pd.read_parquet(f, columns=["soc_arrival", "soc_end", "energy_kwh"]).assign(site=f.parent.name)
                           for f in sorted(b.glob("*/sessions.parquet"))])
        d["use"] = d["site"].map(use)
        d["cpo"] = d["site"].str.split("_").str[0].map(CPO)
        groups = [("ALL", d)] + list(d.groupby("cpo")) + [(u, g) for u, g in d.groupby("use")]
        for g, x in groups:
            hw = (x["use"] == "highway").mean()
            rows.append({"case": name, "group": g, "n": len(x), "arrival_mean": 100 * x["soc_arrival"].mean(),
                         "end_mean": 100 * x["soc_end"].mean(), "end_above": 100 * (x["soc_end"] > above).mean(),
                         "kwh": x["energy_kwh"].mean(),
                         "published_end_mean": hw * ev["highway"]["end_mean"] + (1 - hw) * ev["urban"]["end_mean"],
                         "published_end_above": hw * ev["highway"]["end_above"] + (1 - hw) * ev["urban"]["end_above"]})
    df = pd.DataFrame(rows).round(2)
    df.to_csv(ROOT / "data/sites/departure_soc.csv", index=False)
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
