import numpy as np
import pandas as pd

from chargepark import portfolio, sourcing
from test_sourcing import IDX, SEASONAL, charging_load, peak_cfg, prices


def test_portfolio_prices_the_sum_of_site_profiles():
    c = peak_cfg({"spot": {"hedge_ratio": [0, 0, 0, 0]}, "c1": SEASONAL})
    c["sourcing"]["portfolio"] = {"enabled": True, "robustness_exclude": ["B"]}
    p = prices()
    a, b, d = charging_load(seed=1), charging_load(seed=2), charging_load(seed=3)
    acc = portfolio.Accumulator(c)
    runs = np.arange(len(a))
    acc.add("A", "X", 2025, p, a, runs)
    acc.add("B", "X", 2025, p, b, runs)
    acc.add("C", "Y", 2025, p, d, runs)
    ann, q = acc.evaluate(c)
    assert set(ann["portfolio"]) == {"X", "Y", "ALL", "ALL excl. B"}
    direct = sourcing.evaluate(a + b + d, p, c)
    got = ann[ann["portfolio"] == "ALL"].reset_index(drop=True)
    np.testing.assert_allclose(got["src_c1_energy_eur"], direct["src_c1_energy_eur"])
    np.testing.assert_allclose(ann[ann["portfolio"] == "ALL excl. B"]["src_c1_energy_eur"],
                               sourcing.evaluate(a + d, p, c)["src_c1_energy_eur"])
    # pooling: the portfolio sells back less than the sites priced alone
    alone = sum(sourcing.evaluate(x, p, c)["src_c1_sold_mwh"] for x in (a, b, d))
    assert (got["src_c1_sold_mwh"] <= alone + 1e-9).all()


def test_override_replaces_sourcing_and_recomputes_total():
    g = pd.DataFrame({"run": [0, 1], "grid_fee_eur": [10.0, 20.0], "levies_eur": [1.0, 2.0],
                      "src_s_energy_eur": [100.0, 200.0], "src_s_total_eur": [111.0, 222.0]})
    pf = pd.DataFrame({"portfolio": ["ALL", "ALL"], "run": [1, 0], "src_s_energy_eur": [150.0, 50.0]})
    o = portfolio.override(g, pf, "ALL")
    assert o["src_s_energy_eur"].tolist() == [50.0, 150.0]
    assert o["src_s_total_eur"].tolist() == [61.0, 172.0]
    assert portfolio.override(g, pf, "Z").equals(g)
