import numpy as np
import pandas as pd
import pytest

from chargepark.sourcing import QMETRICS, add_totals, evaluate, quarterly, validate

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
    assert r["src_x_hedge_mwh"] == pytest.approx(0.5 * load)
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
