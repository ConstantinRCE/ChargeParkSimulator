import copy

import numpy as np
import pandas as pd
import pytest

from chargepark.dashboard import SRC, SUM
from chargepark.sensitivity import bucket_table, scenarios


def fake_runs(scale_grid: float, lost: float, n_runs=5) -> pd.DataFrame:
    """mc_runs_all.csv of a 2-site batch, one strategy 'spot'."""
    rows = []
    for sid, cpo, e in (("A1", "A", 100.0), ("B1", "B", 50.0)):
        for run in range(n_runs):
            en = e * (1 + 0.01 * run) * (1 - lost)
            r = {"run": run, "site_id": sid, "cpo": cpo, "energy_mwh": en, "energy_unconstrained_mwh": en / (1 - lost),
                 "grid_fee_capacity_eur": 3000 * scale_grid, "grid_fee_energy_eur": 20 * en, "grid_fee_metering_eur": 500,
                 "levies_eur": 45 * en, "peak_15min_kw": 400 * scale_grid}
            r["grid_fee_eur"] = r["grid_fee_capacity_eur"] + r["grid_fee_energy_eur"] + r["grid_fee_metering_eur"]
            src = {m: 0.0 for m in SRC}
            src.update(spot_eur=90 * en, handling_eur=2.5 * en, spot_mwh=en)
            src["energy_eur"] = src["spot_eur"] + src["handling_eur"]
            src["total_eur"] = src["energy_eur"] + r["grid_fee_eur"] + r["levies_eur"]
            r.update({f"src_spot_{m}": v for m, v in src.items()})
            rows.append(r)
    df = pd.DataFrame(rows)
    assert set(SUM) <= set(df.columns)
    return df


def test_bucket_table(cfg, tmp_path):
    c = copy.deepcopy(cfg)
    c["sourcing"]["strategies"] = {"spot": c["sourcing"]["strategies"][c["sourcing"]["baseline"]]}
    c["sourcing"]["baseline"] = "spot"
    c["sites"]["grid_cap_fraction_of_installed"] = 0.75
    c["sensitivity"]["parameters"] = [{"name": "grid_cap", "label": "cap", "path": "sites.grid_cap_fraction_of_installed",
                                       "values": [1.0, 0.4]}]
    scs = scenarios(c)
    for sc, (g, lost) in zip(scs, [(1.0, 0.0), (1.2, 0.0), (0.6, 0.02)]):
        d = tmp_path / "batches" / sc["scenario"].replace("=", "_")
        d.mkdir(parents=True)
        fake_runs(g, lost).to_csv(d / "mc_runs_all.csv", index=False)
    b = bucket_table(c, tmp_path, scs)
    a = b[b["level"] == "ALL"]
    assert list(a["value"]) == [0.4, 0.75, 1.0]                  # sorted, base at its config value
    assert list(a["base_case"]) == [False, True, False]
    assert set(b["level"]) == {"ALL", "CPO", "site"} and len(b) == 3 * (1 + 2 + 2)
    parts = b[["commodity_eur", "service_fee_eur", "grid_fees_eur", "levies_eur"]].sum(axis=1)
    assert np.allclose(parts, b["total_eur"])
    assert np.allclose(b["total_eur_mwh"], b["total_eur"] / b["grid_energy_mwh"])
    base = a[a["base_case"]].iloc[0]
    assert base["delta_vs_base_eur_mwh"] == 0 and base["energy_not_delivered_pct"] == pytest.approx(0)
    low = a[a["value"] == 0.4].iloc[0]
    assert low["energy_not_delivered_pct"] == pytest.approx(2.0)
    assert low["grid_capacity_charge_eur"] < base["grid_capacity_charge_eur"]
    s = b[(b["level"] == "site") & (b["id"] == "B1")]
    assert (s["cpo"] == "B").all()


def test_variant_scenarios_and_cfg():
    """A variant parameter sets its `also` paths with every value and keeps its metadata."""
    from chargepark.sensitivity import scenario_cfg
    cfg = {"site": {"lm_mode": "equal_share"}, "sites": {"grid_cap_fraction_all": None},
           "sensitivity": {"parameters": [
               {"name": "grid_cap", "label": "L", "path": "sites.grid_cap_fraction_all", "values": [0.2]},
               {"name": "lm_mode", "label": "R", "path": "site.lm_mode", "values": ["fifo"], "variant_of": "grid_cap"},
               {"name": "grid_cap_fifo", "label": "LF", "path": "sites.grid_cap_fraction_all", "values": [0.2],
                "also": {"site.lm_mode": "fifo"}, "variant_of": "grid_cap", "base_scenario": "lm_mode=fifo"}]}}
    scs = {s["scenario"]: s for s in scenarios(cfg)}
    assert list(scs) == ["base", "grid_cap=0.2", "lm_mode=fifo", "grid_cap_fifo=0.2"]
    c = scenario_cfg(cfg, scs["grid_cap_fifo=0.2"])
    assert c["sites"]["grid_cap_fraction_all"] == 0.2 and c["site"]["lm_mode"] == "fifo"
    assert cfg["site"]["lm_mode"] == "equal_share"                      # the base config is not changed
    assert scenario_cfg(cfg, scs["grid_cap=0.2"])["site"]["lm_mode"] == "equal_share"
    assert scs["grid_cap_fifo=0.2"]["base_scenario"] == "lm_mode=fifo" and scs["lm_mode=fifo"]["variant_of"] == "grid_cap"
    assert scenario_cfg(cfg, scs["base"]) is cfg
