"""Monte Carlo loop: sample fleets, simulate with and without the cap, price."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import gridfees, levies, sourcing
from .io import year_index_15
from .procurement import price_energy, to_quarter_hours
from .simulate import SessionArrays, SimResult, simulate
from .vehicles import Catalog, Fleet, sample_fleet, session_targets


@dataclass
class ReferenceRun:
    """Full detail of the reference run: the run whose total cost per MWh is closest
    to the median over runs (ties: lowest run number; see reference_run)."""
    run: int
    capped: SimResult
    uncapped: SimResult
    fleet: Fleet
    index_15: pd.DatetimeIndex


@dataclass
class MCResult:
    runs: pd.DataFrame         # one row per run
    reference: ReferenceRun
    fleets: list[Fleet]        # sampled fleet per run
    profiles_kw: np.ndarray    # (runs, quarter hours) float32, mean grid kW per 15 min (capped)

    @property
    def first(self) -> ReferenceRun:          # backwards compatible name
        return self.reference


def reference_run(runs: pd.DataFrame, baseline: str | None = None) -> int:
    """Run whose total cost per MWh is closest to the median (lowest run on ties).

    Total = baseline sourcing strategy plus grid fees and levies (same rule as the dashboard
    for operators and the portfolio), else energy plus grid fees and levies, else energy only."""
    col = next(c for c in (f"src_{baseline}_total_eur", "total_cost_eur", "cost_eur") if c in runs)
    e = runs["energy_mwh"].to_numpy(float)
    c = runs[col].to_numpy(float)
    if (e > 0).all():
        c = c / e
    dev = np.abs(c - np.median(c))
    return int(runs["run"].to_numpy()[np.flatnonzero(dev == dev.min())[0]])


def run_montecarlo(sessions: pd.DataFrame, year: int, prices: pd.DataFrame, cfg: dict,
                   catalog: Catalog, runs: int | None = None) -> MCResult:
    runs = int(runs or cfg["montecarlo"]["runs"])
    sa = SessionArrays.from_frame(sessions, year)
    idx15 = year_index_15(year)
    if not prices.index.equals(idx15):
        raise ValueError("prices must be on the 15-min grid of the modeled year")
    rng = np.random.default_rng(cfg["montecarlo"]["seed"])
    tol = cfg["montecarlo"]["curtailed_tol_kwh"]

    gf_on, tl_on = gridfees.enabled(cfg), levies.enabled(cfg)
    if tl_on:
        levies.rates_for_year(cfg, year)            # fail early on a missing year
    rows, fleets = [], []
    profiles = np.empty((runs, len(idx15)), np.float32)
    for r in range(runs):
        fleet = sample_fleet(len(sa), catalog, cfg, rng)
        fleets.append(fleet)
        cap = simulate(sa, fleet, catalog.power_kw, cfg)
        free = simulate(sa, fleet, catalog.power_kw, cfg, grid_cap_kw=np.inf)
        e_qh = to_quarter_hours(cap.load_kw, idx15)
        profiles[r] = e_qh.to_numpy() * 4
        cost = price_energy(e_qh, prices, cfg)
        e_mwh = cap.energy_kwh.sum() / 1000
        e_free_mwh = free.energy_kwh.sum() / 1000
        e_free_qh = to_quarter_hours(free.load_kw, idx15)
        extra = {}
        if gf_on or tl_on:
            # with cap (the modeled case) and the no-cap scenario on the same fleet
            cost_free = price_energy(e_free_qh, prices, cfg)["cost_eur"]
            tot, tot_free = cost["cost_eur"], cost_free
            extra["cost_nocap_eur"] = cost_free
            if gf_on:
                g_cfg = cfg["grid_fees"]
                comp = gridfees.model(g_cfg) == "components"     # monthly peaks only where billed
                mp = gridfees.monthly_peaks(e_qh.to_numpy() * 4, idx15) if comp else None
                mp_free = gridfees.monthly_peaks(e_free_qh.to_numpy() * 4, idx15) if comp else None
                ck = g_cfg.get("contract_kw")
                gf = gridfees.grid_fee(e_mwh * 1000, float(e_qh.max() * 4), g_cfg, mp, ck)
                gf_free = gridfees.grid_fee(e_free_mwh * 1000, float(e_free_qh.max() * 4), g_cfg, mp_free, ck)
                tot, tot_free = tot + gf["grid_fee_eur"], tot_free + gf_free["grid_fee_eur"]
                extra.update(gf)
                extra.update({
                    "full_load_hours_nocap": gf_free["full_load_hours"],
                    "tariff_above_threshold_nocap": gf_free["tariff_above_threshold"],
                    "grid_fee_nocap_eur": gf_free["grid_fee_eur"],
                })
            if tl_on:
                tl = levies.levies(e_mwh * 1000, cfg, year)
                tl_free = levies.levies(e_free_mwh * 1000, cfg, year)["levies_eur"]
                tot, tot_free = tot + tl["levies_eur"], tot_free + tl_free
                extra.update(tl)
                extra["levies_nocap_eur"] = tl_free
            extra.update({
                "total_cost_eur": tot,
                "total_eur_mwh": tot / e_mwh if e_mwh > 0 else np.nan,
                "total_cost_nocap_eur": tot_free,
                "total_eur_mwh_nocap": tot_free / e_free_mwh if e_free_mwh > 0 else np.nan,
            })
        rows.append({
            "run": r,
            "energy_mwh": e_mwh,
            "energy_unconstrained_mwh": e_free_mwh,
            "energy_lost_mwh": e_free_mwh - e_mwh,
            "energy_lost_pct": 100 * (1 - e_mwh / e_free_mwh) if e_free_mwh > 0 else 0.0,
            "sessions_curtailed_pct": 100 * np.mean(cap.energy_kwh < free.energy_kwh - tol),
            "cap_binding_hours": cap.binding_minutes / 60,
            "peak_15min_kw": float(e_qh.max() * 4),
            "peak_15min_unconstrained_kw": float(e_free_qh.max() * 4),
            "soc_target_reached_pct": 100 * np.mean(cap.soc_end >= session_targets(fleet, cfg) - 1e-6),
            "mean_session_kwh": float(cap.energy_kwh.mean()),
            "avg_cost_eur_mwh": cost["cost_eur"] / e_mwh if e_mwh > 0 else np.nan,
            **cost,
            **extra,
        })
    df = pd.DataFrame(rows)
    if sourcing.enabled(cfg):
        df = sourcing.add_totals(pd.concat([df, sourcing.evaluate(profiles, prices, cfg)], axis=1), cfg)
    ref = reference_run(df, (cfg.get("sourcing") or {}).get("baseline"))
    f = fleets[ref]
    ref_run = ReferenceRun(ref, simulate(sa, f, catalog.power_kw, cfg),
                           simulate(sa, f, catalog.power_kw, cfg, grid_cap_kw=np.inf), f, idx15)
    return MCResult(df, ref_run, fleets, profiles)


def compare_k(sessions: pd.DataFrame, year: int, prices: pd.DataFrame, cfg: dict, ks,
              runs: int | None = None) -> pd.DataFrame:
    """Run the Monte Carlo for several k (same sessions, prices and seed) and
    compare P50 results with the k = "all" reference (added if missing)."""
    from .curves import load_curves
    from .representatives import build_representatives, overall_errors
    from .vehicles import Catalog

    ks = list(ks)
    if "all" not in ks:
        ks = ["all"] + ks
    cs = load_curves(cfg)
    rows = []
    for k in ks:
        rep = build_representatives(cs, cfg, k)
        r = run_montecarlo(sessions, year, prices, cfg, Catalog.from_representatives(rep), runs).runs
        p = lambda c, q=50: float(np.percentile(r[c], q))
        err = overall_errors(rep)
        rows.append({
            "k": rep.k_label, "n_types": rep.k,
            "curve_mae_kw": err["mae_kw"], "t10_80_mad_min": err["t10_80_mad_min"],
            "energy_mwh": p("energy_mwh"), "energy_mwh_p10": p("energy_mwh", 10),
            "energy_mwh_p90": p("energy_mwh", 90),
            "energy_lost_mwh": p("energy_lost_mwh"), "energy_lost_pct": p("energy_lost_pct"),
            "cap_binding_hours": p("cap_binding_hours"),
            "eur_mwh": p("avg_cost_eur_mwh"), "eur_mwh_p10": p("avg_cost_eur_mwh", 10),
            "eur_mwh_p90": p("avg_cost_eur_mwh", 90),
        })
    df = pd.DataFrame(rows)
    ref = df[df["k"] == "all"].iloc[0]
    df["energy_dev_pct"] = 100 * (df["energy_mwh"] / ref["energy_mwh"] - 1)
    df["energy_lost_dev_mwh"] = df["energy_lost_mwh"] - ref["energy_lost_mwh"]
    df["eur_mwh_dev"] = df["eur_mwh"] - ref["eur_mwh"]
    return df
