"""Sourcing strategies: spot baseline and forward hedges (client setup).

Client setup (kick-off mail from the client's DE team, received 2026-11-25):
dual supplier. Fixed-quantity hedges come from a hedge supplier; the rest sits
with an end-to-end (E2E) supplier, who carries the imbalance risk and prices it
into a handling fee. The hedge ratio is set per quarter: higher in winter,
lower in summer (PV makes it more likely that hedged volume has to be sold back).
No PPA in 2026 (planned for 2027).

Model, per strategy, Monte Carlo run and quarter hour t (energy in kWh):
  expected_q = mean over the site's Monte Carlo runs of the energy in quarter q
               (hedges are bought before delivery, so volume risk is real)
  block_t    = hedge_ratio[q] x expected_q / quarter hours in q   (flat baseload)
  ppa_t      = ppa_share x load_t                (pay-as-consumed, fixed price)
  resid_t    = load_t - ppa_t - block_t
               > 0: bought at DA x da_price_factor
               < 0: sold back at DA x da_price_factor - sell_back_spread
  energy cost = block x forward_q + ppa x ppa_price + spot purchases
              - sell-back revenue + handling_fee x load

Forward price per quarter: `sourcing.forward.prices_eur_mwh` when given, else
PLACEHOLDER = the quarter's baseload average of the 2025 DA prices (before
da_price_factor) + premium. With da_price_factor = 1 a hedge then costs only
the premium plus the shape and volume mismatch; a hedge has value only against
a different price level, which da_price_factor tests (forward stays fixed).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

QUARTERS = ("Q1", "Q2", "Q3", "Q4")
METRICS = ("energy_eur", "hedge_eur", "ppa_eur", "spot_eur", "sold_eur", "handling_eur",
           "hedge_mwh", "ppa_mwh", "spot_mwh", "sold_mwh", "sold_neg_price_mwh")


def enabled(cfg: dict) -> bool:
    return bool(cfg.get("sourcing", {}).get("enabled", False))


def strategy_names(cfg: dict) -> list[str]:
    return list(cfg["sourcing"]["strategies"])


def forward_prices(da: np.ndarray, quarter: np.ndarray, sc: dict) -> np.ndarray:
    """EUR/MWh per quarter (index 0..3)."""
    given = (sc.get("forward") or {}).get("prices_eur_mwh")
    if given:
        return np.array([float(given[q]) for q in QUARTERS])
    prem = float(sc["forward"]["premium_eur_mwh"])
    return np.array([da[quarter == q].mean() + prem for q in range(4)])


QMETRICS = ("load_mwh", "hedge_mwh", "hedge_eur", "ppa_mwh", "ppa_eur", "spot_mwh", "spot_eur",
            "sold_mwh", "sold_eur", "sold_neg_price_mwh", "handling_eur", "energy_eur")


def _by_quarter(profiles_kw: np.ndarray, prices: pd.DataFrame, cfg: dict):
    """Core pricing. Yields (strategy, info, m) per strategy, where m maps each
    QMETRICS name to an array (runs, 4 quarters) and info holds the per-quarter
    inputs (hedge ratio, expected energy, forward price, quarter hours)."""
    sc = cfg["sourcing"]
    e = profiles_kw.astype(np.float64) / 4.0                   # kWh per quarter hour
    da0 = prices["da"].to_numpy(float)
    da = da0 * float(sc.get("da_price_factor", 1.0))
    quarter = (prices.index.quarter.to_numpy() - 1)
    onehot = np.eye(4)[quarter]                                # (qh, 4): sums per quarter as a matrix product
    n_qh = onehot.sum(axis=0)
    fwd = forward_prices(da0, quarter, sc)
    load_q = e @ onehot                                        # (runs, 4) kWh
    exp_q = load_q.mean(axis=0)                                # kWh, expected energy per quarter
    fee, spread = float(sc["handling_fee_eur_mwh"]), float(sc["sell_back_spread_eur_mwh"])
    runs = len(e)
    for name, st in sc["strategies"].items():
        ratio = np.asarray(st["hedge_ratio"], float)
        block_q = np.where(n_qh > 0, ratio * exp_q / np.maximum(n_qh, 1), 0.0)
        block = block_q[quarter]                                # kWh per qh, same for every run
        s_ppa = float(st.get("ppa_share", 0.0))
        ppa_price = float(st.get("ppa_price_eur_mwh", 0.0))
        resid = e * (1 - s_ppa) - block
        buy, sell = np.clip(resid, 0, None), np.clip(-resid, 0, None)
        one = np.ones((runs, 1))
        m = {
            "load_mwh": load_q / 1000,
            "hedge_mwh": one * (block_q * n_qh) / 1000,
            "hedge_eur": one * (block_q * n_qh * fwd) / 1000,
            "ppa_mwh": s_ppa * load_q / 1000,
            "ppa_eur": s_ppa * load_q / 1000 * ppa_price,
            "spot_mwh": buy @ onehot / 1000,
            "spot_eur": (buy * da) @ onehot / 1000,
            "sold_mwh": sell @ onehot / 1000,
            "sold_eur": (sell * (da - spread)) @ onehot / 1000,  # revenue (EUR, positive = earned)
            "sold_neg_price_mwh": (sell * (da < 0)) @ onehot / 1000,
            "handling_eur": fee * load_q / 1000,
        }
        m["energy_eur"] = m["hedge_eur"] + m["ppa_eur"] + m["spot_eur"] - m["sold_eur"] + m["handling_eur"]
        info = {"hedge_ratio": ratio, "expected_mwh": exp_q / 1000, "forward_eur_mwh": fwd,
                "ppa_share": s_ppa, "ppa_price_eur_mwh": ppa_price, "n_qh": n_qh}
        yield name, info, m


def evaluate(profiles_kw: np.ndarray, prices: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Energy cost of every strategy for every run (annual sums of _by_quarter).

    profiles_kw: (runs, quarter hours) mean grid kW per 15 min (capped load).
    Returns one row per run, columns src_<strategy>_<metric> (EUR, MWh)."""
    out = {}
    for name, _, m in _by_quarter(profiles_kw, prices, cfg):
        for k in METRICS:
            out[f"src_{name}_{k}"] = m[k].sum(axis=1)
    return pd.DataFrame(out)


def quarterly(profiles_kw: np.ndarray, prices: pd.DataFrame, cfg: dict, run_ids=None) -> pd.DataFrame:
    """Per-quarter breakdown, long format: one row per run x strategy x quarter
    with the inputs (hedge ratio, expected energy, forward price) and every
    QMETRICS value. Summed over quarters it equals evaluate()."""
    run_ids = np.arange(len(profiles_kw)) if run_ids is None else np.asarray(run_ids)
    frames = []
    for name, info, m in _by_quarter(profiles_kw, prices, cfg):
        for q in range(4):
            frames.append(pd.DataFrame({
                "run": run_ids, "strategy": name, "quarter": QUARTERS[q],
                "hedge_ratio": info["hedge_ratio"][q], "expected_mwh": info["expected_mwh"][q],
                "forward_eur_mwh": info["forward_eur_mwh"][q],
                **{k: m[k][:, q] for k in QMETRICS}}))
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
    if not sc.get("da_price_factor", 1.0) > 0:
        errs.append("sourcing.da_price_factor must be > 0")
    fp = (sc.get("forward") or {}).get("prices_eur_mwh")
    if fp and set(fp) != set(QUARTERS):
        errs.append(f"sourcing.forward.prices_eur_mwh needs keys {QUARTERS}")
    for name, st in (sc.get("strategies") or {}).items():
        hr = st.get("hedge_ratio")
        if not (isinstance(hr, list) and len(hr) == 4 and all(0 <= float(x) <= 1.5 for x in hr)):
            errs.append(f"sourcing.strategies.{name}.hedge_ratio needs 4 values in [0, 1.5]")
        if not 0 <= float(st.get("ppa_share", 0.0)) <= 1:
            errs.append(f"sourcing.strategies.{name}.ppa_share must be in [0, 1]")
        elif float(st.get("ppa_share", 0.0)) > 0 and "ppa_price_eur_mwh" not in st:
            errs.append(f"sourcing.strategies.{name}: ppa_share needs ppa_price_eur_mwh")
    return errs
