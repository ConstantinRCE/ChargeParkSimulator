import numpy as np
import pandas as pd
import pytest

from chargepark.sourcing import QMETRICS, _by_quarter, add_totals, evaluate, peak_mask, quarterly, validate

IDX = pd.date_range("2025-01-01", "2025-12-31 23:45", freq="15min")


def cfg(strategies, factor=1.0, fwd=None, premium=0.0, fee=0.0, spread=0.0):
    return {"sourcing": {"enabled": True, "baseline": list(strategies)[0], "da_price_factor": factor,
                         "forward": {"prices_eur_mwh": fwd, "premium_eur_mwh": premium},
                         "handling_fee_eur_mwh": fee, "sell_back_spread_eur_mwh": spread,
                         "strategies": strategies}}


def prices(seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({"da": rng.normal(80, 40, len(IDX))}, index=IDX)


def test_spot_is_da_cost_plus_fee():
    p = prices()
    prof = np.random.default_rng(1).uniform(0, 200, (3, len(IDX)))            # kW
    c = cfg({"spot": {"hedge_ratio": [0, 0, 0, 0]}}, fee=2.0)
    r = evaluate(prof, p, c)
    e = prof / 4
    expect = (e * p["da"].to_numpy()).sum(axis=1) / 1000 + 2.0 * e.sum(axis=1) / 1000
    np.testing.assert_allclose(r["src_spot_energy_eur"], expect)
    assert (r["src_spot_sold_mwh"] == 0).all() and (r["src_spot_hedge_mwh"] == 0).all()


def test_full_hedge_of_flat_load_costs_forward():
    p = prices()
    prof = np.full((2, len(IDX)), 100.0)
    c = cfg({"h": {"hedge_ratio": [1, 1, 1, 1]}}, premium=5.0)
    r = evaluate(prof, p, c)
    q = IDX.quarter.to_numpy() - 1
    fwd = np.array([p["da"].to_numpy()[q == k].mean() + 5 for k in range(4)])
    expect = (25.0 * fwd[q]).sum() / 1000
    np.testing.assert_allclose(r["src_h_energy_eur"], expect)
    np.testing.assert_allclose(r["src_h_spot_mwh"], 0, atol=1e-9)
    np.testing.assert_allclose(r["src_h_sold_mwh"], 0, atol=1e-9)


def test_surplus_is_sold_back_and_price_factor_hits_spot_only():
    p = pd.DataFrame({"da": np.full(len(IDX), 100.0)}, index=IDX)
    prof = np.zeros((1, len(IDX)))
    prof[0, ::2] = 200.0                       # 50 kWh every other quarter hour, mean 25 kWh
    c = cfg({"h": {"hedge_ratio": [1, 1, 1, 1]}}, factor=2.0, fwd={"Q1": 50, "Q2": 50, "Q3": 50, "Q4": 50},
            spread=1.0)
    r = evaluate(prof, p, c).iloc[0]
    n = len(IDX)
    assert r["src_h_hedge_mwh"] == pytest.approx(n * 25 / 1000)
    assert r["src_h_sold_mwh"] == pytest.approx(n / 2 * 25 / 1000)
    assert r["src_h_spot_mwh"] == pytest.approx(n / 2 * 25 / 1000)
    # hedge at 50 fixed, spot at 200, sold back at 199
    expect = n * 25 * 50 / 1000 + n / 2 * 25 * 200 / 1000 - n / 2 * 25 * 199 / 1000
    assert r["src_h_energy_eur"] == pytest.approx(expect)


def test_no_hedge_in_quarter_without_load_and_ppa():
    p = prices()
    prof = np.full((2, len(IDX)), 40.0)
    prof[:, IDX.quarter == 1] = 0.0            # site not open in Q1
    c = cfg({"x": {"hedge_ratio": [0.5, 0.5, 0.5, 0.5], "ppa_share": 0.2, "ppa_price_eur_mwh": 70}})
    r = evaluate(prof, p, c).iloc[0]
    load = prof[0].sum() / 4 / 1000
    assert r["src_x_hedge_mwh"] == pytest.approx(0.5 * 0.8 * load)    # hedge on the residual after the PPA (G3)
    assert r["src_x_ppa_mwh"] == pytest.approx(0.2 * load)
    assert r["src_x_sold_mwh"] == pytest.approx(0, abs=1e-9)


def test_add_totals_and_validate():
    runs = pd.DataFrame({"energy_mwh": [10.0], "grid_fee_eur": [500.0], "levies_eur": [300.0],
                         "src_s_energy_eur": [1000.0]})
    c = cfg({"s": {"hedge_ratio": [0, 0, 0, 0]}})
    t = add_totals(runs, c)
    assert t["src_s_total_eur"].iloc[0] == 1800 and t["src_s_eur_mwh_total"].iloc[0] == 180
    assert validate(c) == []
    bad = cfg({"s": {"hedge_ratio": [0, 0, 0]}})
    assert validate(bad)


def test_quarterly_sums_to_annual():
    p = prices(3)
    prof = np.random.default_rng(4).uniform(0, 300, (5, len(IDX)))
    c = cfg({"spot": {"hedge_ratio": [0, 0, 0, 0]},
             "seasonal": {"hedge_ratio": [0.5, 0.2, 0.2, 0.5], "ppa_share": 0.2, "ppa_price_eur_mwh": 70.0}},
            premium=3.0, fee=2.5, spread=1.0)
    ann, q = evaluate(prof, p, c), quarterly(prof, p, c, run_ids=np.arange(10, 15))
    assert len(q) == 5 * 2 * 4 and set(q["run"]) == set(range(10, 15))
    tot = q.groupby(["strategy", "run"])[list(QMETRICS)].sum()
    for s in ("spot", "seasonal"):
        for k in QMETRICS:
            if f"src_{s}_{k}" in ann:
                np.testing.assert_allclose(tot.loc[s][k].to_numpy(), ann[f"src_{s}_{k}"].to_numpy(), rtol=1e-9)
    cq = q[(q.strategy == "seasonal") & (q.run == 10)].set_index("quarter")
    np.testing.assert_allclose(cq["hedge_mwh"], cq["hedge_ratio"] * cq["expected_mwh"])
    np.testing.assert_allclose(cq["hedge_eur"], cq["hedge_mwh"] * cq["forward_eur_mwh"])


# ---- workbook acceptance tests (sheet Tests) -------------------------------------------

FWD = {"Q1": 119.29, "Q2": 71.34, "Q3": 78.45, "Q4": 125.13}
LOW = {"Q1": 104.36, "Q2": 62.41, "Q3": 68.63, "Q4": 109.47}
HIGH = {"Q1": 135.34, "Q2": 80.94, "Q3": 89.01, "Q4": 141.97}


@pytest.fixture
def pv_file(tmp_path):
    h = np.asarray(IDX.hour + IDX.minute / 60)
    pv = np.clip(np.sin((h - 6) / 12 * np.pi), 0, None) * (1 + 0.5 * np.sin(np.asarray(IDX.day_of_year) / 365 * np.pi))
    f = tmp_path / "pv_{year}.csv"
    pd.DataFrame({"timestamp": IDX.strftime("%Y-%m-%d %H:%M"), "pv_share": pv / pv.sum()}).to_csv(
        str(f).format(year=2025), index=False)
    return str(f)


def peak_cfg(strategies, pv_file=None, **kw):
    c = cfg(strategies, fwd=FWD, fee=kw.get("fee", 2.0), spread=kw.get("spread", 0.0))
    c["sourcing"].update({"hedge_basis": "peak_energy", "transaction_cost_eur_mwh": 0.5, "pv_profile": pv_file,
                          "ranges": {"forward_prices_eur_mwh": {"low": LOW, "high": HIGH},
                                     "ppa_price_eur_mwh": {"low": 46.7, "high": 57.7},
                                     "handling_fee_eur_mwh": {"low": -2.0, "high": 5.0},
                                     "transaction_cost_eur_mwh": {"low": 0.0, "high": 1.5},
                                     "sell_back_spread_eur_mwh": [5.0, 10.0]}})
    c["sourcing"]["forward"]["product"] = "peak"
    return c


def charging_load(runs=4, seed=7):
    rng = np.random.default_rng(seed)
    day = np.clip(np.sin(np.asarray(IDX.hour - 6) / 16 * np.pi), 0.05, None)
    return rng.gamma(2.0, 1.0, (runs, len(IDX))) * 60 * day


SEASONAL = {"hedge_ratio": [0.5, 0.2, 0.2, 0.5]}
PPA = {"hedge_ratio": [0.5, 0.2, 0.2, 0.5], "ppa_share": 0.2, "ppa_profile": "pv", "ppa_price_eur_mwh": 52.51}


def test_wb1_reproduction_zero_shares_equals_spot():
    p, prof = prices(), charging_load()
    new = evaluate(prof, p, peak_cfg({"spot": {"hedge_ratio": [0, 0, 0, 0]},
                                       "zero": {"hedge_ratio": [0, 0, 0, 0], "ppa_share": 0.0}}))
    old = evaluate(prof, p, cfg({"spot": {"hedge_ratio": [0, 0, 0, 0]}}, fee=2.0))
    np.testing.assert_allclose(new["src_zero_energy_eur"], old["src_spot_energy_eur"], rtol=1e-12)
    np.testing.assert_allclose(new["src_spot_energy_eur"], old["src_spot_energy_eur"], rtol=1e-12)


def test_wb2_volume_balance(pv_file):
    p, prof = prices(), charging_load()
    c = peak_cfg({"c2": PPA}, pv_file)
    _, _, m = next(_by_quarter(prof, p, c))
    lhs = m["load_mwh"]
    rhs = m["ppa_mwh"] + m["hedge_mwh"] + m["spot_mwh"] - m["sold_mwh"]
    np.testing.assert_allclose(lhs, rhs, atol=1e-6)


def test_wb3_overlay_proof(pv_file):
    p, prof = prices(), charging_load()
    base = evaluate(prof, p, peak_cfg({"c1": SEASONAL, "c2": PPA}, pv_file))
    lowc = peak_cfg({"c1": SEASONAL, "c2": dict(PPA, ppa_price_eur_mwh=46.7)}, pv_file)
    lowc["sourcing"]["forward"]["prices_eur_mwh"] = LOW
    low = evaluate(prof, p, lowc)
    np.testing.assert_allclose(low["src_c1_energy_eur"], base["src_c1_energy_eur"] + base["src_c1_o1_low_eur"], atol=1e-6)
    np.testing.assert_allclose(low["src_c2_energy_eur"], base["src_c2_band_low_eur"], atol=1e-6)
    feec = peak_cfg({"c1": SEASONAL}, pv_file, fee=5.0, spread=10.0)
    feec["sourcing"]["transaction_cost_eur_mwh"] = 1.5
    hi = evaluate(prof, p, feec)
    expect = (base["src_c1_energy_eur"] + base["src_c1_o4_high_eur"] + base["src_c1_o5_high_eur"]
              + base["src_c1_o6_10_eur"])
    np.testing.assert_allclose(hi["src_c1_energy_eur"], expect, atol=1e-6)


def test_wb3_o7_clause_b_matches_no_delivery_at_negative_prices(pv_file):
    p, prof = prices(), charging_load()
    c = peak_cfg({"c2": PPA}, pv_file)
    _, info, m = next(_by_quarter(prof, p, c))
    # clause B by hand: PPA volume in negative hours is neither delivered nor paid, load buys at DA
    from chargepark.sourcing import pv_profile
    e = prof / 4
    pv = 0.2 * e.sum(axis=1).mean() * pv_profile(c["sourcing"], p.index)
    da = p["da"].to_numpy()
    neg = da < 0
    delta = (pv[neg] * da[neg]).sum() / 1000 - pv[neg].sum() / 1000 * 52.51
    np.testing.assert_allclose(m["o7_eur"].sum(axis=1), delta, rtol=1e-9)
    assert delta < 0


def test_wb6_hedge_share_of_peak_energy():
    p, prof = prices(), charging_load(runs=6)
    q = quarterly(prof, p, peak_cfg({"c1": SEASONAL}))
    g = q.groupby("quarter")[["hedge_mwh", "peak_load_mwh"]].mean()
    np.testing.assert_allclose(g["hedge_mwh"] / g["peak_load_mwh"], [0.5, 0.2, 0.2, 0.5], rtol=1e-9)
    # block only in peak quarter hours: off-peak load is bought in full
    _, _, m = next(_by_quarter(prof, p, peak_cfg({"c1": SEASONAL})))
    off = ~peak_mask(p.index, {})
    assert ((prof / 4)[:, off].sum() / 1000) <= m["spot_mwh"].sum() + 1e-6


def test_ppa_hedge_sized_on_peak_residual(pv_file):
    p, prof = prices(), charging_load()
    c = peak_cfg({"c2": PPA}, pv_file)
    _, info, m = next(_by_quarter(prof, p, c))
    from chargepark.sourcing import pv_profile
    e = prof / 4
    pv = 0.2 * e.sum(axis=1).mean() * pv_profile(c["sourcing"], p.index)
    net = np.clip(e - pv, 0, None) * peak_mask(p.index, {})
    q = p.index.quarter.to_numpy() - 1
    exp = np.array([net[:, q == k].sum(axis=1).mean() for k in range(4)]) / 1000
    np.testing.assert_allclose(m["hedge_mwh"][0], np.array([0.5, 0.2, 0.2, 0.5]) * exp, rtol=1e-9)
    np.testing.assert_allclose(m["ppa_mwh"].sum(axis=1), 0.2 * e.sum(axis=1).mean() / 1000, rtol=1e-9)
