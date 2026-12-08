"""Sourcing strategies: spot reference, quarterly forward hedges and a PV-PPA.

Set-up: sourcing workbook data/sensitivities/Sourcing_Sensitivities_Model_Inputs_v2.1.xlsx
(sheets Scenarios, Model_config, Model_changes G1 to G11, Overlays). Dual supplier:
fixed-quantity hedges bought one year ahead (Y-1); the residual with an end-to-end
(E2E) supplier at day-ahead plus a supplier service fee (config: handling fee). Supplier allocation order:
PPA first, then the forward hedges, then spot.

Model, per strategy, Monte Carlo run and quarter hour t (energy in kWh):
  product hours  peak = Mon-Fri 08:00-20:00 local, weekday public holidays included
                 (EEX peak, sourcing.peak_hours); base = every quarter hour
  ppa_t        = ppa_share x expected annual energy x pv_t   (ppa_profile: pv, pay-as-produced;
                 pv_t = national solar profile, sums to 1 over the year)
               = ppa_share x load_t                          (ppa_profile: load, pay-as-consumed)
  basis_q      = expected energy of quarter q, mean over the Monte Carlo runs (hedges are
                 bought before delivery, so volume risk is real), after the PPA:
                 hedge_basis peak_energy: sum over peak quarter hours of max(load - ppa, 0)
                 hedge_basis total_energy: the same over all quarter hours
  hedge H_q    = hedge_ratio[q] x basis_q, spread evenly over the product hours of q
  resid_t      = load_t - ppa_t - block_t
                 > 0 bought at DA x da_price_factor, < 0 sold back at DA - sell_back_spread
  energy cost  = H x (forward_q + transaction cost) + ppa x ppa_price + spot purchases
               - sell-back revenue + handling_fee x load

Price ranges (workbook Overlays O1 to O7) are recalculated on every run instead of
separate scenarios. They are exact because volumes come from load, not prices, and
surplus settles at DA (exact for O6 / O7 as long as the central spread is 0):
  O1 forward level low / high  sum_q H_q x (P_q,case - P_q,central)
  O2 neutral quarterly shape   sum_q H_q x (P_q,neutral - P_q,central)
  O3 PPA price low / high      ppa_mwh x (P_case - P_central)
  O4 supplier service fee      (fee_case - fee_central) x load
  O5 transaction cost          (tc_case - tc_central) x sum_q H_q
  O6 sell-back discount d      (d - spread_central) x sold_mwh
  O7 PPA clause B              sum_{DA<0} ppa_t x DA_t - ppa_neg_mwh x P_PPA
                               (no delivery or settlement when DA < 0)
  price band = central + O1 + O3, both low or both high.
Without forward.product / hedge_basis the hedge is a flat base block on total energy.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

QUARTERS = ("Q1", "Q2", "Q3", "Q4")
OVERLAYS = ("o1_low_eur", "o1_high_eur", "o2_neutral_eur", "o3_low_eur", "o3_high_eur",
            "o4_low_eur", "o4_high_eur", "o5_low_eur", "o5_high_eur", "o7_eur")
QMETRICS = ("load_mwh", "peak_load_mwh", "hedge_mwh", "hedge_eur", "ppa_mwh", "ppa_eur",
            "spot_mwh", "spot_eur", "sold_mwh", "sold_eur", "sold_neg_price_mwh",
            "ppa_neg_mwh", "ppa_neg_da_eur", "handling_eur", "energy_eur") + OVERLAYS
METRICS = ("energy_eur", "hedge_eur", "ppa_eur", "spot_eur", "sold_eur", "handling_eur",
           "hedge_mwh", "ppa_mwh", "spot_mwh", "sold_mwh", "sold_neg_price_mwh", "peak_load_mwh",
           "ppa_neg_mwh", "ppa_neg_da_eur", "band_low_eur", "band_high_eur") + OVERLAYS


def enabled(cfg: dict) -> bool:
    return bool(cfg.get("sourcing", {}).get("enabled", False))


def strategy_names(cfg: dict) -> list[str]:
    return list(cfg["sourcing"]["strategies"])


def sell_back_cases(sc: dict) -> list[float]:
    """Sell-back discounts d (EUR/MWh) of overlay O6; one column o6_<d>_eur each."""
    return [float(d) for d in ((sc.get("ranges") or {}).get("sell_back_spread_eur_mwh") or [])]


def o6_name(d: float) -> str:
    return f"o6_{d:g}_eur".replace(".", "p")


def peak_mask(index: pd.DatetimeIndex, sc: dict) -> np.ndarray:
    """Peak quarter hours (EEX peak: Mon-Fri, start_hour to end_hour local, holidays included)."""
    ph = sc.get("peak_hours") or {}
    days = ph.get("weekdays", [0, 1, 2, 3, 4])
    h0, h1 = int(ph.get("start_hour", 8)), int(ph.get("end_hour", 20))
    return np.isin(index.day_of_week, days) & (index.hour >= h0) & (index.hour < h1)


def _q_prices(d: dict | None) -> np.ndarray | None:
    return None if not d else np.array([float(d[q]) for q in QUARTERS])


def forward_prices(da: np.ndarray, quarter: np.ndarray, sc: dict, peak: np.ndarray | None = None) -> np.ndarray:
    """EUR/MWh per quarter (index 0..3), without transaction cost. Given prices, else the
    quarter's DA average over the product hours + premium (placeholder)."""
    given = _q_prices((sc.get("forward") or {}).get("prices_eur_mwh"))
    if given is not None:
        return given
    prem = float(sc["forward"].get("premium_eur_mwh", 0.0))
    use = peak if (peak is not None and product(sc) == "peak") else np.ones(len(da), bool)
    return np.array([da[(quarter == q) & use].mean() + prem for q in range(4)])


def product(sc: dict) -> str:
    return (sc.get("forward") or {}).get("product", "base")


@lru_cache(maxsize=8)
def _read_pv(path: str) -> pd.Series:
    d = pd.read_csv(path)
    return pd.Series(d["pv_share"].to_numpy(float), index=pd.to_datetime(d["timestamp"]))


def pv_profile(sc: dict, index: pd.DatetimeIndex) -> np.ndarray:
    """National solar profile on the model grid, renormalised to sum 1 over the grid."""
    path = sc.get("pv_profile")
    if not path:
        raise ValueError("a strategy with ppa_profile: pv needs sourcing.pv_profile")
    path = str(path).format(year=index[0].year)
    if not Path(path).exists():
        raise FileNotFoundError(f"PV profile not found: {path} (scripts/export_pv_profile.py)")
    pv = _read_pv(path).reindex(index).fillna(0.0).to_numpy()
    if pv.sum() <= 0:
        raise ValueError(f"PV profile {path} has no energy on the model grid")
    return pv / pv.sum()


def _by_quarter(profiles_kw: np.ndarray, prices: pd.DataFrame, cfg: dict):
    """Core pricing. Yields (strategy, info, m) per strategy, where m maps each
    QMETRICS name (and o6_<d>_eur) to an array (runs, 4 quarters) and info holds the
    per-quarter inputs."""
    sc = cfg["sourcing"]
    e = profiles_kw.astype(np.float64) / 4.0                   # kWh per quarter hour
    da0 = prices["da"].to_numpy(float)
    da = da0 * float(sc.get("da_price_factor", 1.0))
    quarter = (prices.index.quarter.to_numpy() - 1)
    onehot = np.eye(4)[quarter]                                # (qh, 4): sums per quarter as a matrix product
    peak = peak_mask(prices.index, sc)
    prod_hours = peak if product(sc) == "peak" else np.ones(len(da), bool)
    n_prod = (onehot * prod_hours[:, None]).sum(axis=0)        # product quarter hours per quarter
    fwd = forward_prices(da0, quarter, sc, peak)
    rg = sc.get("ranges") or {}
    fr = rg.get("forward_prices_eur_mwh") or {}
    f_low, f_high, f_neu = (_q_prices(fr.get(k)) for k in ("low", "high", "neutral"))
    tc = float(sc.get("transaction_cost_eur_mwh", 0.0))
    fee, spread = float(sc["handling_fee_eur_mwh"]), float(sc["sell_back_spread_eur_mwh"])
    load_q = e @ onehot                                        # (runs, 4) kWh
    peak_q = (e * peak) @ onehot
    runs = len(e)
    one = np.ones((runs, 1))
    neg = da < 0
    pv = None
    for name, st in sc["strategies"].items():
        ratio = np.asarray(st["hedge_ratio"], float)
        s_ppa = float(st.get("ppa_share", 0.0))
        ppa_price = float(st.get("ppa_price_eur_mwh", 0.0))
        if s_ppa > 0 and st.get("ppa_profile", "load") == "pv":
            if pv is None:
                pv = pv_profile(sc, prices.index)
            ppa = np.broadcast_to(s_ppa * e.sum(axis=1).mean() * pv, e.shape)   # same in every run
        else:
            ppa = s_ppa * e
        net = np.clip(e - ppa, 0, None)
        basis = st.get("hedge_basis", sc.get("hedge_basis", "total_energy"))
        basis_q = ((net * peak) @ onehot if basis == "peak_energy" else net @ onehot).mean(axis=0)
        h_q = ratio * basis_q                                  # kWh hedged per quarter
        block = np.where(prod_hours, (h_q / np.maximum(n_prod, 1))[quarter], 0.0)
        resid = e - ppa - block
        buy, sell = np.clip(resid, 0, None), np.clip(-resid, 0, None)
        hq = one * h_q / 1000                                  # MWh, every run
        ppa_q = ppa @ onehot / 1000
        m = {
            "load_mwh": load_q / 1000,
            "peak_load_mwh": peak_q / 1000,
            "hedge_mwh": hq,
            "hedge_eur": hq * (fwd + tc),
            "ppa_mwh": ppa_q,
            "ppa_eur": ppa_q * ppa_price,
            "spot_mwh": buy @ onehot / 1000,
            "spot_eur": (buy * da) @ onehot / 1000,
            "sold_mwh": sell @ onehot / 1000,
            "sold_eur": (sell * (da - spread)) @ onehot / 1000,  # revenue (EUR, positive = earned)
            "sold_neg_price_mwh": (sell * neg) @ onehot / 1000,
            "ppa_neg_mwh": (ppa * neg) @ onehot / 1000,
            "ppa_neg_da_eur": (ppa * neg * da) @ onehot / 1000,
            "handling_eur": fee * load_q / 1000,
        }
        m["energy_eur"] = m["hedge_eur"] + m["ppa_eur"] + m["spot_eur"] - m["sold_eur"] + m["handling_eur"]
        zero = np.zeros_like(hq)
        lever = lambda r, k: float(r[k]) if (r or {}).get(k) is not None else None
        ppa_r, fee_r, tc_r = (rg.get(k) or {} for k in ("ppa_price_eur_mwh", "handling_fee_eur_mwh",
                                                        "transaction_cost_eur_mwh"))
        m["o1_low_eur"] = hq * (f_low - fwd) if f_low is not None else zero
        m["o1_high_eur"] = hq * (f_high - fwd) if f_high is not None else zero
        m["o2_neutral_eur"] = hq * (f_neu - fwd) if f_neu is not None else zero
        for side in ("low", "high"):
            v = lever(ppa_r, side)
            m[f"o3_{side}_eur"] = ppa_q * (v - ppa_price) if (v is not None and s_ppa > 0) else zero
            v = lever(fee_r, side)
            m[f"o4_{side}_eur"] = (v - fee) * load_q / 1000 if v is not None else zero
            v = lever(tc_r, side)
            m[f"o5_{side}_eur"] = hq * (v - tc) if v is not None else zero
        for d in sell_back_cases(sc):
            m[o6_name(d)] = (d - spread) * m["sold_mwh"]
        m["o7_eur"] = m["ppa_neg_da_eur"] - m["ppa_neg_mwh"] * ppa_price
        info = {"hedge_ratio": ratio, "hedge_basis": basis, "product": product(sc),
                "expected_mwh": basis_q / 1000, "forward_eur_mwh": fwd, "transaction_cost_eur_mwh": tc,
                "ppa_share": s_ppa, "ppa_price_eur_mwh": ppa_price, "n_qh": n_prod}
        yield name, info, m


def _annual_names(sc: dict) -> list[str]:
    return list(METRICS) + [o6_name(d) for d in sell_back_cases(sc)]


def evaluate(profiles_kw: np.ndarray, prices: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Energy cost of every strategy for every run (annual sums of _by_quarter).

    profiles_kw: (runs, quarter hours) mean grid kW per 15 min (capped load).
    Returns one row per run, columns src_<strategy>_<metric> (EUR, MWh)."""
    out = {}
    for name, _, m in _by_quarter(profiles_kw, prices, cfg):
        ann = {k: v.sum(axis=1) for k, v in m.items()}
        ann["band_low_eur"] = ann["energy_eur"] + ann["o1_low_eur"] + ann["o3_low_eur"]
        ann["band_high_eur"] = ann["energy_eur"] + ann["o1_high_eur"] + ann["o3_high_eur"]
        for k in _annual_names(cfg["sourcing"]):
            out[f"src_{name}_{k}"] = ann[k]
    return pd.DataFrame(out)


def quarterly(profiles_kw: np.ndarray, prices: pd.DataFrame, cfg: dict, run_ids=None) -> pd.DataFrame:
    """Per-quarter breakdown, long format: one row per run x strategy x quarter
    with the inputs (hedge ratio, expected energy, forward price) and every
    QMETRICS value. Summed over quarters it equals evaluate()."""
    run_ids = np.arange(len(profiles_kw)) if run_ids is None else np.asarray(run_ids)
    o6 = [o6_name(d) for d in sell_back_cases(cfg["sourcing"])]
    frames = []
    for name, info, m in _by_quarter(profiles_kw, prices, cfg):
        for q in range(4):
            frames.append(pd.DataFrame({
                "run": run_ids, "strategy": name, "quarter": QUARTERS[q],
                "hedge_ratio": info["hedge_ratio"][q], "hedge_basis": info["hedge_basis"],
                "product": info["product"], "expected_mwh": info["expected_mwh"][q],
                "forward_eur_mwh": info["forward_eur_mwh"][q],
                "transaction_cost_eur_mwh": info["transaction_cost_eur_mwh"],
                **{k: m[k][:, q] for k in list(QMETRICS) + o6}}))
    return pd.concat(frames, ignore_index=True)


def add_totals(runs: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """src_<s>_total_eur = strategy energy cost + grid fees + taxes and levies,
    and the EUR/MWh figures. Grid fees and levies do not depend on sourcing."""
    r = runs.copy()
    other = r.get("grid_fee_eur", 0.0) + r.get("levies_eur", 0.0)
    e = r["energy_mwh"].where(r["energy_mwh"] > 0)
    for s in strategy_names(cfg):
        p = f"src_{s}_"
        r[p + "total_eur"] = r[p + "energy_eur"] + other
        r[p + "eur_mwh_energy"] = r[p + "energy_eur"] / e
        r[p + "eur_mwh_total"] = r[p + "total_eur"] / e
    return r


def validate(cfg: dict) -> list[str]:
    sc = cfg.get("sourcing")
    if not sc or not sc.get("enabled"):
        return []
    errs = []
    if not sc.get("strategies"):
        errs.append("sourcing.strategies is empty")
    if sc.get("baseline") not in (sc.get("strategies") or {}):
        errs.append(f"sourcing.baseline {sc.get('baseline')!r} is not a strategy")
    for k in ("handling_fee_eur_mwh", "sell_back_spread_eur_mwh"):
        if not isinstance(sc.get(k), (int, float)):
            errs.append(f"sourcing.{k} must be a number")
    if not isinstance(sc.get("transaction_cost_eur_mwh", 0.0), (int, float)):
        errs.append("sourcing.transaction_cost_eur_mwh must be a number")
    if not sc.get("da_price_factor", 1.0) > 0:
        errs.append("sourcing.da_price_factor must be > 0")
    if product(sc) not in ("base", "peak"):
        errs.append("sourcing.forward.product must be base or peak")
    fp = (sc.get("forward") or {}).get("prices_eur_mwh")
    if fp and set(fp) != set(QUARTERS):
        errs.append(f"sourcing.forward.prices_eur_mwh needs keys {QUARTERS}")
    for k, v in ((sc.get("ranges") or {}).get("forward_prices_eur_mwh") or {}).items():
        if k not in ("low", "high", "neutral") or set(v or {}) != set(QUARTERS):
            errs.append(f"sourcing.ranges.forward_prices_eur_mwh.{k}: low / high / neutral with keys {QUARTERS}")
    for name, st in (sc.get("strategies") or {}).items():
        hr = st.get("hedge_ratio")
        if not (isinstance(hr, list) and len(hr) == 4 and all(0 <= float(x) <= 1.5 for x in hr)):
            errs.append(f"sourcing.strategies.{name}.hedge_ratio needs 4 values in [0, 1.5]")
        if st.get("hedge_basis", sc.get("hedge_basis", "total_energy")) not in ("peak_energy", "total_energy"):
            errs.append(f"sourcing.strategies.{name}.hedge_basis must be peak_energy or total_energy")
        if st.get("ppa_profile", "load") not in ("load", "pv"):
            errs.append(f"sourcing.strategies.{name}.ppa_profile must be load or pv")
        if st.get("ppa_profile") == "pv" and not sc.get("pv_profile"):
            errs.append(f"sourcing.strategies.{name}: ppa_profile pv needs sourcing.pv_profile")
        if not 0 <= float(st.get("ppa_share", 0.0)) <= 1:
            errs.append(f"sourcing.strategies.{name}.ppa_share must be in [0, 1]")
        elif float(st.get("ppa_share", 0.0)) > 0 and "ppa_price_eur_mwh" not in st:
            errs.append(f"sourcing.strategies.{name}: ppa_share needs ppa_price_eur_mwh")
    return errs
