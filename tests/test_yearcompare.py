"""Year comparison (yearcompare.py): window, pro rata fees, profile shift, compare-year
sourcing inputs, and the full-year identity with a real batch (skips without one)."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from chargepark import gridfees, levies, yearcompare as yc
from chargepark.config import deep_merge

GF = {"threshold_h": 2500, "lp_below_eur_per_kw_a": 20.0, "ap_below_ct_per_kwh": 7.0,
      "lp_above_eur_per_kw_a": 150.0, "ap_above_ct_per_kwh": 1.8, "metering_fee_eur_a": 600.0}


def test_window_and_year_factor(cfg):
    idx = yc.window(cfg, 2026)
    assert idx[0] == pd.Timestamp("2026-01-01") and idx[-1] == pd.Timestamp("2026-11-30 23:45")
    assert len(idx) == 334 * 96
    assert yc.year_factor(idx) == pytest.approx(365 / 334)
    full = yc.window(deep_merge(cfg, {"year_compare": {"window": {"start": "01-01", "end": "12-31"}}}), 2025)
    assert yc.year_factor(full) == 1.0


def test_compare_year_sourcing_inputs(cfg):
    c26 = yc.year_cfg(cfg, 2026)
    assert yc.year_cfg(cfg, 2025) is cfg
    fwd = cfg["year_compare"]["sourcing"]["forward"]["prices_eur_mwh"]
    assert c26["sourcing"]["forward"]["prices_eur_mwh"] == fwd
    for name, st in c26["sourcing"]["strategies"].items():
        if st.get("ppa_share", 0) > 0:
            assert st["ppa_price_eur_mwh"] == cfg["year_compare"]["sourcing"]["ppa_price_eur_mwh"]
            assert cfg["sourcing"]["strategies"][name]["ppa_price_eur_mwh"] != st["ppa_price_eur_mwh"]
    assert "ppa_price_eur_mwh" not in c26["sourcing"]          # consumed, not a sourcing key


def test_profile_shift_keeps_weekdays():
    t = pd.date_range("2025-01-01", "2026-01-01", freq="15min", inclusive="left")
    prof = pd.DataFrame({"timestamp": t, "run_000": np.arange(len(t), dtype=float)})
    idx = pd.date_range("2026-01-01", "2026-12-01", freq="15min", inclusive="left")
    w = yc.window_profiles(prof, idx, 364)
    assert w.shape == (1, len(idx))
    assert w[0, 0] == t.get_loc(pd.Timestamp("2025-01-02"))  # 2026-01-01 (Thu) <- 2025-01-02 (Thu)
    with pytest.raises(ValueError):
        yc.window_profiles(prof, pd.date_range("2026-12-01", periods=96 * 31, freq="15min"), 364)


def test_fees_and_levies_pro_rata(cfg):
    """Window fees = annual fees on the annualised energy, divided by the year factor."""
    idx = yc.window(cfg, 2026)
    rng = np.random.default_rng(0)
    prof = rng.uniform(0, 300, (3, len(idx)))
    prices = pd.DataFrame({"da": rng.uniform(20, 200, len(idx))}, index=idx)
    site_cfg = {"taxes_levies": {"threshold_kwh": 1_000_000}}
    r = yc.site_year(prof, prices, yc.year_cfg(cfg, 2026), site_cfg, GF, 2026)
    f = 365 / 334
    for i in range(3):
        e = prof[i].sum() / 4
        g = gridfees.grid_fee(e * f, prof[i].max(), GF)
        assert r.loc[i, "grid_fee_eur"] == pytest.approx(g["grid_fee_eur"] / f)
        lp = GF["lp_above_eur_per_kw_a"] if g["tariff_above_threshold"] else GF["lp_below_eur_per_kw_a"]
        assert r.loc[i, "grid_fee_capacity_eur"] == pytest.approx(lp * prof[i].max() / f)
        assert r.loc[i, "levies_eur"] == pytest.approx(levies.levies(e * f, cfg, 2026)["levies_eur"] / f)
        assert r.loc[i, "src_spot_spot_eur"] == pytest.approx((prof[i] / 4 * prices["da"]).sum() / 1000)


def _batch(cfg) -> Path | None:
    from chargepark.dashboard import latest_batch
    try:
        b = latest_batch(Path(cfg["output"]["dir"]) / cfg["sites"]["output_subdir"])
    except SystemExit:
        return None
    sid = pd.read_csv(b / "mc_runs_all.csv", nrows=1)["site_id"].iloc[0]
    return b if (b / sid / "mc_profiles_15min.parquet").exists() else None


def test_full_year_reproduces_the_batch(cfg):
    """Priced on the full base year, the repricing equals the batch's own run costs."""
    b = _batch(cfg)
    if b is None:
        pytest.skip("no site batch with per-site profiles")
    c = deep_merge(cfg, {"year_compare": {"window": {"start": "01-01", "end": "12-31"}}})
    mc = pd.read_csv(b / "mc_runs_all.csv")
    sid = mc["site_id"].iloc[0]
    scfg = yaml.safe_load((b / sid / "config_snapshot.yaml").read_text(encoding="utf-8"))
    year = int(scfg["sessions"]["year"])
    idx = yc.window(c, year)
    pw = yc.window_profiles(pd.read_parquet(b / sid / "mc_profiles_15min.parquet"), idx, 0)
    r = yc.site_year(pw, yc.load_prices(c, idx), c, scfg, dict(scfg["grid_fees"]), year)
    m = mc[mc["site_id"] == sid].reset_index(drop=True)
    for col in ("energy_mwh", "grid_fee_eur", "levies_eur", "src_spot_energy_eur", "src_hedge_seasonal_energy_eur"):
        np.testing.assert_allclose(r[col], m[col], rtol=1e-4)      # profiles are stored as float32
