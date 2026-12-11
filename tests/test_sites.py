import copy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from chargepark.gridfees import grid_fee
from chargepark.sites import (arrival_profile, assign_chargers, parse_mix, resolve_demand,
                              site_config, site_rng, synth_sessions, workbook_from_frames)

WORKBOOK = Path(__file__).resolve().parents[1] / "data" / "sites" / "EV_charging_park_cost_model_populated.xlsx"

GF = {"threshold_h": 2500, "lp_below_eur_per_kw_a": 20.0, "ap_below_ct_per_kwh": 7.0,
      "lp_above_eur_per_kw_a": 150.0, "ap_above_ct_per_kwh": 1.5, "metering_fee_eur_a": 300.0}


def site_frames(months=None, sessions=None, mix="2x150;2x300"):
    months = months or list(range(1, 13))
    sessions = sessions or [20.0] * len(months)
    sites = pd.DataFrame([{
        "site_id": "S1", "cpo": "Test", "postcode": 4356, "city": "X", "data_year": 2025,
        "n_chargers": 4, "charger_kw": 300, "charger_mix": mix, "grid_connection_kw": np.nan,
        "dso_name": "DSO", "lp_below_2500h_eur_per_kw_a": 20.0, "ap_below_2500h_ct_per_kwh": 7.0,
        "lp_above_2500h_eur_per_kw_a": 150.0, "ap_above_2500h_ct_per_kwh": 1.5,
        "metering_fee_eur_a": np.nan, "grid_fee_year": 2025, "ppa_share": np.nan,
        "ppa_price_eur_per_mwh": np.nan}])
    demand = pd.DataFrame({"site_id": "S1", "period": months, "day_type": "all",
                           "sessions_per_day": sessions, "avg_duration_min": 35.0,
                           "utilization_pct": np.nan})
    return {"sites": sites, "demand": demand}


def test_grid_fee_tariff_switch():
    low = grid_fee(100_000, 100, GF)          # 1000 h -> below
    assert not low["tariff_above_threshold"]
    assert low["grid_fee_eur"] == pytest.approx(20 * 100 + 0.07 * 100_000 + 300)
    high = grid_fee(300_000, 100, GF)         # 3000 h -> above
    assert high["tariff_above_threshold"]
    assert high["grid_fee_eur"] == pytest.approx(150 * 100 + 0.015 * 300_000 + 300)
    assert grid_fee(0, 0, GF)["full_load_hours"] == 0


def test_parse_mix():
    assert parse_mix("10x300;4x400") == [300.0] * 10 + [400.0] * 4
    assert parse_mix(None, 3, 150) == [150.0] * 3
    with pytest.raises(ValueError):
        parse_mix(None, None, None)


def test_workbook_cleaning():
    wb = workbook_from_frames(site_frames())
    s = wb.sites.loc["S1"]
    assert s["postcode"] == "04356"
    assert s["outlet_kw"] == 900
    assert len(wb.demand) == 12


def test_gap_fill_and_not_open(cfg):
    months = list(range(3, 13))                       # Jan, Feb missing
    sess = [10.0] * 10
    sess[3] = 1.0                                      # June: 10 % of median -> gap
    sess[5] = 30.0                                     # August: 3x median -> high, kept
    wb = workbook_from_frames(site_frames(months, sess))
    sd = resolve_demand("S1", wb.demand, 2025, cfg)
    st = dict(zip(sd.monthly["month"], sd.monthly["status"]))
    assert st[1] == st[2] == "not_open" and st[6] == "gap_filled" and st[8] == "high"
    used = dict(zip(sd.monthly["month"], sd.monthly["sessions_used"]))
    assert used[1] == 0 and used[6] == pytest.approx(10.0) and used[8] == 30.0
    assert len(sd.daily) == 365
    assert sd.daily.loc["2025-01-15", "sessions_per_day"] == 0


def test_synthetic_sessions_match_inputs(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["sites"]["duration"]["max_min"] = 240     # wide cap: the mean must match the input
    wb = workbook_from_frames(site_frames(sessions=[20.0] * 12))
    sd = resolve_demand("S1", wb.demand, 2025, cfg)
    prof, src = arrival_profile("S1", "Test", wb, cfg)
    assert "PLACEHOLDER" in src
    s, rep = synth_sessions(wb.sites.loc["S1"], sd, prof, 2025, cfg, site_rng(cfg, "S1"))
    assert abs(rep.generated / rep.expected - 1) < 0.03
    assert abs(s["duration_min"].mean() / 35 - 1) < 0.05
    assert (s["start"].diff().dropna() >= pd.Timedelta(0)).all()
    assert set(s["charger_kw"]) <= {150.0, 300.0}
    # no charger is used by two sessions at once
    for _, g in s.groupby("charger_id"):
        assert (g["start"].iloc[1:].to_numpy() >= g["end"].iloc[:-1].to_numpy()).all()
    assert rep.kept + rep.lost + rep.beyond_year == rep.generated


def test_synthetic_sessions_capped_for_hpc(cfg):
    """Default cap (60 min, HPC): no session is longer; long sessions are cut, so the mean
    plug-in time falls below the Charging Radar average."""
    wb = workbook_from_frames(site_frames(sessions=[20.0] * 12))
    sd = resolve_demand("S1", wb.demand, 2025, cfg)
    prof, _ = arrival_profile("S1", "Test", wb, cfg)
    s, _ = synth_sessions(wb.sites.loc["S1"], sd, prof, 2025, cfg, site_rng(cfg, "S1"))
    cap = cfg["sites"]["duration"]["max_min"]
    assert cap == 60 and s["duration_min"].max() <= cap and s["duration_min"].mean() < 35


def test_assign_chargers_wait_and_loss():
    rng = np.random.default_rng(0)
    arr = np.array([0, 0, 5, 100])
    dur = np.array([30, 30, 10, 10])
    pick, start = assign_chargers(arr, dur, np.array([300.0]), "fastest_free", 15, rng)
    # 2nd arrival would wait 30 min > 15 -> lost; 3rd waits too long as well
    assert pick.tolist() == [0, -1, -1, 0]
    pick, start = assign_chargers(arr, dur, np.array([300.0]), "fastest_free", 30, rng)
    assert pick.tolist() == [0, 0, -1, 0] and start[1] == 30


def test_site_config_placeholders(cfg):
    wb = workbook_from_frames(site_frames())
    c, info = site_config(cfg, "S1", wb.sites.loc["S1"])
    # 2 x 150 + 2 x 300 kW outlets -> 2 cabinets, P = 450 kW, cap = MIN(450; MAX(0.75 x 450; 300)) = 337.5
    assert c["site"]["grid_cap_kw"] == pytest.approx(337.5)
    assert info["installed_kw"] == 450 and info["n_cabinets"] == 2 and info["outlet_kw"] == 900
    assert "ASSUMPTION" in info["grid_cap_source"]
    assert c["site"]["charger_kw"] == 300
    assert c["grid_fees"]["enabled"] and c["grid_fees"]["metering_fee_eur_a"] == 0


def test_site_config_sensitivity_knobs(cfg):
    from chargepark.sensitivity import set_path
    wb = workbook_from_frames(site_frames())
    k = set_path(set_path(set_path(cfg, "sites.grid_cap_scale", 2.0), "sites.metering_points", 2),
                 "sites.metering_fee_eur_a", 1000)
    c, info = site_config(k, "S1", wb.sites.loc["S1"])
    assert c["site"]["grid_cap_kw"] == pytest.approx(2 * 337.5)
    assert c["grid_fees"]["metering_fee_eur_a"] == 2000 and info["metering_points"] == 2
    assert c["taxes_levies"]["threshold_kwh"] == 2 * cfg["taxes_levies"]["threshold_kwh"]
    assert cfg["sites"]["metering_points"] == 1                 # set_path does not mutate


def test_demand_scale_raises_sessions(cfg):
    from chargepark.sensitivity import set_path
    wb = workbook_from_frames(site_frames(sessions=[10.0] * 12))
    n = []
    for f in (1.0, 2.0):
        c, _ = site_config(set_path(cfg, "sites.demand_scale", f), "S1", wb.sites.loc["S1"])
        sd = resolve_demand("S1", wb.demand, 2025, c)
        prof, _ = arrival_profile("S1", "Test", wb, c)
        _, rep = synth_sessions(wb.sites.loc["S1"], sd, prof, 2025, c, site_rng(c, "S1"))
        n.append(rep.expected)
    assert n[1] == pytest.approx(2 * n[0])


@pytest.mark.skipif(not WORKBOOK.exists(), reason="site workbook not present")
def test_real_workbook_loads(cfg):
    from chargepark.sites import load_workbook
    wb = load_workbook(WORKBOOK)
    assert len(wb.sites) >= 1
    for sid in wb.sites.index:
        resolve_demand(sid, wb.demand, int(wb.sites.loc[sid, "data_year"]), cfg)


def test_montecarlo_with_grid_fees(cfg):
    from chargepark.io import synthetic_prices
    from chargepark.montecarlo import run_montecarlo
    from chargepark.vehicles import Catalog
    wb = workbook_from_frames(site_frames(sessions=[15.0] * 12))
    c, _ = site_config(cfg, "S1", wb.sites.loc["S1"])
    sd = resolve_demand("S1", wb.demand, 2025, c)
    prof, _ = arrival_profile("S1", "Test", wb, c)
    s, _ = synth_sessions(wb.sites.loc["S1"], sd, prof, 2025, c, site_rng(c, "S1"))
    prices, _ = synthetic_prices(2025, c)
    r = run_montecarlo(s, 2025, prices, c, Catalog.flat([60, 150, 250], [50, 75, 95]), runs=3).runs
    assert np.allclose(r["total_cost_eur"], r["cost_eur"] + r["grid_fee_eur"] + r["levies_eur"])
    # spot strategy = da_only procurement (no PPA) + handling fee
    if c["procurement"]["share_ppa"] == 0 and "src_spot_energy_eur" in r:
        fee = c["sourcing"]["handling_fee_eur_mwh"] * r["energy_mwh"]
        assert np.allclose(r["src_spot_energy_eur"], r["cost_eur"] + fee, rtol=1e-4)
    assert (r["peak_15min_kw"] <= c["site"]["grid_cap_kw"] + 1e-6).all()
    assert (r["full_load_hours"] == r["energy_mwh"] * 1000 / r["peak_15min_kw"]).all()
    assert (r["total_cost_nocap_eur"] > 0).all()


def test_levies_threshold(cfg):
    from chargepark.levies import levies
    small = levies(500_000, cfg, 2025)                 # 0.5 GWh: all at up_to rates
    assert small["levies_eur"] == pytest.approx(0.04811 * 500_000)
    big = levies(3_000_000, cfg, 2025)                 # 1 GWh at 4.811 + 2 GWh at 3.303 ct
    assert big["levies_eur"] == pytest.approx(0.04811 * 1e6 + 0.03303 * 2e6)
    assert big["levy_stromnev19_eur"] == pytest.approx(0.01558 * 1e6 + 0.0005 * 2e6)
    with pytest.raises(ValueError, match="2031"):
        levies(1.0, cfg, 2031)


def test_montecarlo_total_includes_levies(cfg):
    from chargepark.io import synthetic_prices
    from chargepark.montecarlo import run_montecarlo
    from chargepark.vehicles import Catalog
    wb = workbook_from_frames(site_frames(sessions=[15.0] * 12))
    c, _ = site_config(cfg, "S1", wb.sites.loc["S1"])
    sd = resolve_demand("S1", wb.demand, 2025, c)
    prof, _ = arrival_profile("S1", "Test", wb, c)
    s, _ = synth_sessions(wb.sites.loc["S1"], sd, prof, 2025, c, site_rng(c, "S1"))
    prices, _ = synthetic_prices(2025, c)
    r = run_montecarlo(s, 2025, prices, c, Catalog.flat([60, 150, 250], [50, 75, 95]), runs=2).runs
    assert np.allclose(r["total_cost_eur"], r["cost_eur"] + r["grid_fee_eur"] + r["levies_eur"])
    assert np.allclose(r["levies_eur"], r["energy_mwh"] * 1000 * 0.04811)   # < 1 GWh


def test_soc_profile_by_use_case(cfg, tmp_path):
    import copy
    f = tmp_path / "use.csv"
    pd.DataFrame({"site_id": ["S1"], "use_case": ["highway"]}).to_csv(f, index=False)
    c = copy.deepcopy(cfg)
    c["sites"]["use_case_file"] = str(f)
    site = workbook_from_frames(site_frames()).sites.loc["S1"]
    base, info = site_config(c, "S1", site)                         # single: nothing changes
    assert info["use_case"] == "highway"
    assert base["vehicles"]["arrival_soc_beta"] == cfg["vehicles"]["arrival_soc_beta"]
    c["vehicles"]["soc_profile"] = "published"
    s, _ = site_config(c, "S1", site)
    p = cfg["vehicles"]["soc_profiles"]["published"]["highway"]
    assert s["vehicles"]["arrival_soc_beta"] == p["arrival_soc_beta"] and s["vehicles"]["target_soc"] == p["target_soc"]
    c["sites"]["use_case_file"] = str(tmp_path / "missing.csv")
    with pytest.raises(ValueError, match="use case"):
        site_config(c, "S1", site)


def test_cabinets_and_grid_connection():
    from chargepark.sites import cabinets, grid_connection
    g = {"outlets_per_cabinet": 2, "factors": [{"min_cabinets": 1, "factor": 1.0},
                                               {"min_cabinets": 2, "factor": 0.75},
                                               {"min_cabinets": 3, "factor": 0.65}]}
    sc = {"grid_connection": g, "grid_connection_factor_all": None}
    assert cabinets([50.0] * 3 + [300.0] * 2) == [50.0, 50.0, 300.0]      # classes never paired
    assert grid_connection(sc, [150.0] * 2)[:2] == (150.0, 150.0)          # 1 cabinet: factor 1
    assert grid_connection(sc, [150.0] * 4)[0] == pytest.approx(225.0)     # 2 cabinets: 0.75 x 300
    assert grid_connection(sc, [350.0] * 6)[0] == pytest.approx(682.5)     # 3 cabinets: 0.65 x 1050
    # floor at the largest cabinet: 2 x 50 kW + 1 x 400 kW -> P 500, 0.65 x 500 = 325 < 400
    assert grid_connection(sc, [50.0] * 4 + [400.0])[0] == pytest.approx(400.0)
    cap, p, cab, _ = grid_connection(dict(sc, grid_connection_factor_all=0.9), [350.0] * 6)
    assert p == 1050 and cap == pytest.approx(945.0)                       # sensitivity: one factor for every site
    assert grid_connection(dict(sc, grid_connection_factor_all=0.9), [150.0] * 2)[0] == 150.0   # floor kept


def test_dlm_limit_is_share_of_the_connection(cfg):
    """Load management limit = share x grid connection, never above it (team feedback 2026-12-11)."""
    from chargepark.sensitivity import set_path
    wb = workbook_from_frames(site_frames())
    _, base = site_config(cfg, "S1", wb.sites.loc["S1"])
    c, half = site_config(set_path(cfg, "sites.dlm_fraction", 0.5), "S1", wb.sites.loc["S1"])
    assert base["grid_cap_kw"] == base["grid_connection_kw"] == pytest.approx(337.5)
    assert half["grid_connection_kw"] == pytest.approx(337.5)
    assert c["site"]["grid_cap_kw"] == pytest.approx(168.75)
    # grid connection 100 % of installed power for every site, limit 50 % of it
    k = set_path(set_path(cfg, "sites.grid_connection_factor_all", 1.0), "sites.dlm_fraction", 0.5)
    c, info = site_config(k, "S1", wb.sites.loc["S1"])
    assert info["grid_connection_kw"] == pytest.approx(450) and c["site"]["grid_cap_kw"] == pytest.approx(225)
