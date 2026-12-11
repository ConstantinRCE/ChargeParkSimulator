"""Country layer: project configs (extends), grid fee model `components`, banded and fixed
taxes, the tariff file and the input check."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from chargepark import gridfees, levies
from chargepark.check import run_check
from chargepark.config import DEFAULT_CONFIG_PATH, deep_merge, load_config

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "projects" / "_template"


def _project(tmp_path: Path, extra: str = "") -> Path:
    """Template copy in tmp_path whose `extends` points at the base config."""
    d = tmp_path / "proj"
    d.mkdir()
    for f in TEMPLATE.iterdir():
        (d / f.name).write_bytes(f.read_bytes())
    txt = (d / "config.yaml").read_text(encoding="utf-8")
    txt = txt.replace("extends: ../../config.yaml", f"extends: {DEFAULT_CONFIG_PATH.as_posix()}")
    (d / "config.yaml").write_text(txt + extra, encoding="utf-8")
    return d / "config.yaml"


def test_deep_merge_replace_marker():
    base = {"a": {"x": 1, "y": 2}, "b": {"x": 1}}
    out = deep_merge(base, {"a": {"y": 3}, "b": {"_replace": True, "z": 9}})
    assert out == {"a": {"x": 1, "y": 3}, "b": {"z": 9}}


def test_template_extends_base_and_resolves_paths(tmp_path):
    cfg = load_config(_project(tmp_path))
    proj = tmp_path / "proj"
    # project paths against the project folder, base paths against the repository
    assert Path(cfg["sites"]["workbook"]) == proj / "site_workbook.xlsx"
    assert Path(cfg["grid_fees"]["tariffs_file"]) == proj / "grid_tariffs.csv"
    assert Path(cfg["vehicles"]["departure_file"]).is_relative_to(ROOT)
    # German entries replaced, not merged
    assert set(cfg["taxes_levies"]["rates"]) == {2025}
    assert "stromnev19" not in cfg["taxes_levies"]["labels"]
    assert cfg["sites"]["use_case_rule"]["destination_hosts"] == {}
    assert not any(s.get("ppa_share") for s in cfg["sourcing"]["strategies"].values())
    assert cfg["country"]["code"] == "XX" and "holidays" in cfg["country"]
    # untouched sections come from the base
    assert cfg["montecarlo"] == load_config()["montecarlo"]


def test_components_grid_fee():
    gf = {"model": "components", "fixed_eur_a": 1000.0, "peak_eur_per_kw_a": 30.0,
          "contract_eur_per_kw_a": 10.0, "monthly_peak_eur_per_kw_month": 2.0, "energy_ct_per_kwh": 1.5}
    mp = np.full(12, 400.0)
    r = gridfees.grid_fee(500_000.0, 500.0, gf, monthly_peaks_kw=mp, contract_kw=600.0)
    assert r["grid_fee_capacity_eur"] == pytest.approx(30 * 500 + 10 * 600 + 2 * 4800)
    assert r["grid_fee_energy_eur"] == pytest.approx(7500.0)
    assert r["grid_fee_metering_eur"] == pytest.approx(1000.0)
    assert r["grid_fee_eur"] == pytest.approx(15000 + 6000 + 9600 + 7500 + 1000)


def test_threshold_pair_unchanged():
    gf = {"threshold_h": 2500, "lp_below_eur_per_kw_a": 20.0, "ap_below_ct_per_kwh": 5.0,
          "lp_above_eur_per_kw_a": 100.0, "ap_above_ct_per_kwh": 1.8, "metering_fee_eur_a": 300.0}
    lo = gridfees.grid_fee(1_000_000.0, 1000.0, gf)            # 1,000 h
    hi = gridfees.grid_fee(3_000_000.0, 1000.0, gf)            # 3,000 h
    assert not lo["tariff_above_threshold"] and hi["tariff_above_threshold"]
    assert lo["grid_fee_eur"] == pytest.approx(20_000 + 50_000 + 300)
    assert hi["grid_fee_eur"] == pytest.approx(100_000 + 54_000 + 300)


def test_monthly_peaks():
    idx = pd.date_range("2025-01-01", "2025-12-31 23:45", freq="15min")
    kw = np.where(idx.month == 3, 500.0, 100.0)
    mp = gridfees.monthly_peaks(kw, idx)
    assert len(mp) == 12 and mp.max() == 500.0 and mp.sum() == 500 + 11 * 100


def test_component_tariff_lookup(tmp_path):
    f = tmp_path / "t.csv"
    f.write_text("# comment\ndso_name,year,fixed_eur_a,peak_eur_per_kw_a,contract_eur_per_kw_a,"
                 "monthly_peak_eur_per_kw_month,energy_ct_per_kwh,source\n"
                 "A,2025,100,10,,,1.0,sheet 2025\nA,,200,20,,,2.0,\nB,2026,1,1,1,1,1,x\n", encoding="utf-8")
    gf = {"model": "components", "tariffs_file": str(f)}
    t25, t26 = gridfees.component_tariff(gf, "A", 2025), gridfees.component_tariff(gf, "A", 2026)
    assert (t25["fixed_eur_a"], t25["contract_eur_per_kw_a"], t25["tariff_source"]) == (100.0, 0.0, "sheet 2025")
    assert (t26["fixed_eur_a"], t26["tariff_source"]) == (200.0, "")
    with pytest.raises(ValueError, match="no tariff row"):
        gridfees.component_tariff(gf, "C", 2025)
    with pytest.raises(ValueError, match="2025"):
        gridfees.component_tariff(gf, "B", 2025)


def test_banded_and_fixed_levies():
    bands = {"bands": [[10_000, 10.0], [50_000, 5.0], [None, 1.0]]}
    assert levies.component_eur(bands, 100_000, 1e6) == pytest.approx(1000 + 2000 + 500)
    assert levies.component_eur(bands, 5_000, 1e6) == pytest.approx(500)
    assert levies.component_eur(bands, 100_000, 1e6, metering_points=2) == pytest.approx(2000 + 4000)  # limits x 2
    assert levies.component_eur({"fixed_eur_a": -600}, 123.0, 1e6) == pytest.approx(-600)
    assert levies.component_eur({"up_to": 2.0, "above": 1.0}, 3e6, 1e6) == pytest.approx(20_000 + 20_000)
    assert levies.component_eur(0.5, 1e6, 1e6) == pytest.approx(5000)


def test_check_reports_missing_inputs(tmp_path):
    cfg = load_config(_project(tmp_path))
    lines = []
    assert run_check(cfg, log=lines.append) == 1          # template has no sites and no prices yet
    text = "\n".join(lines)
    assert "no sites yet" in text and "Ready to run" not in text


def test_check_passes_on_base_config():
    cfg = load_config()
    if not Path(cfg["sites"]["workbook"]).exists():
        pytest.skip("site workbook not present")
    lines = []
    assert run_check(cfg, log=lines.append) == 0, "\n".join(lines)
