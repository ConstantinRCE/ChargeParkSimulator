"""Sourcing at portfolio level (sourcing workbook, model change G7).

Hedges and the PPA are bought for a portfolio, not per site: per-site blocks
overstate sell-back, because the load of one site is far more volatile than the
sum of many. The batch therefore adds up the 15-min grid profiles of all sites of
a portfolio run by run (run i of every site, as the CPO totals do: sites are
independent samples) and prices every strategy once on that sum.

Portfolios: each CPO, ALL (every site of the batch) and, for robustness only,
ALL without the sites in sourcing.portfolio.robustness_exclude (workbook V2-08:
ENBW_001, largest site, open charger-count question). Grid fees and taxes and
levies do not depend on sourcing and stay summed per site.

Outputs of a batch: portfolio_sourcing.csv (portfolio x run, src_<strategy>_<metric>
annual sums) and portfolio_quarters.csv (portfolio x run x strategy x quarter).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import sourcing

FILE = "portfolio_sourcing.csv"
QFILE = "portfolio_quarters.csv"


def enabled(cfg: dict) -> bool:
    return sourcing.enabled(cfg) and bool((cfg["sourcing"].get("portfolio") or {}).get("enabled", True))


def robustness_label(cfg: dict) -> str | None:
    ex = (cfg["sourcing"].get("portfolio") or {}).get("robustness_exclude") or []
    return f"ALL excl. {', '.join(ex)}" if ex else None


class Accumulator:
    """Sums the per-run 15-min profiles of the sites of every portfolio."""

    def __init__(self, cfg: dict):
        self.exclude = set((cfg["sourcing"].get("portfolio") or {}).get("robustness_exclude") or [])
        self.robust = robustness_label(cfg)
        self.sum: dict[str, np.ndarray] = {}
        self.sites: dict[str, list[str]] = {}
        self.year: dict[str, set] = {}
        self.prices: dict[int, pd.DataFrame] = {}
        self.runs: np.ndarray | None = None

    def add(self, site_id: str, cpo: str, year: int, prices: pd.DataFrame, profiles_kw: np.ndarray,
            run_ids) -> None:
        run_ids = np.asarray(run_ids)
        if self.runs is None:
            self.runs = run_ids
        elif not np.array_equal(self.runs, run_ids):
            raise ValueError(f"{site_id}: run numbers differ from the other sites; portfolio needs equal runs")
        self.prices[year] = prices
        names = [cpo, "ALL"] + ([self.robust] if self.robust and site_id not in self.exclude else [])
        for n in names:
            p = profiles_kw.astype(np.float64)
            self.sum[n] = p if n not in self.sum else self.sum[n] + p
            self.sites.setdefault(n, []).append(site_id)
            self.year.setdefault(n, set()).add(year)

    def evaluate(self, cfg: dict, log=print) -> tuple[pd.DataFrame, pd.DataFrame]:
        ann, qs = [], []
        for n, prof in self.sum.items():
            if len(self.year[n]) != 1:
                log(f"portfolio {n}: sites of different years {sorted(self.year[n])}, not priced")
                continue
            prices = self.prices[next(iter(self.year[n]))]
            a = sourcing.evaluate(prof, prices, cfg)
            a.insert(0, "run", self.runs)
            a.insert(0, "n_sites", len(self.sites[n]))
            a.insert(0, "portfolio", n)
            ann.append(a)
            q = sourcing.quarterly(prof, prices, cfg, self.runs)
            q.insert(0, "portfolio", n)
            qs.append(q)
        return pd.concat(ann, ignore_index=True), pd.concat(qs, ignore_index=True)


def write(acc: Accumulator, cfg: dict, out: Path, log=print) -> pd.DataFrame:
    ann, q = acc.evaluate(cfg, log)
    ann.to_csv(out / FILE, index=False)
    q.to_csv(out / QFILE, index=False, float_format="%.6g")
    return ann


def read(batch_dir: Path) -> pd.DataFrame | None:
    p = Path(batch_dir) / FILE
    return pd.read_csv(p) if p.exists() else None


def override(g: pd.DataFrame, pf: pd.DataFrame | None, name: str) -> pd.DataFrame:
    """g: one row per run (column run) summed over the sites of portfolio `name`, with
    src_<s>_* columns. Replaces the sourcing columns by the portfolio pricing and
    recomputes src_<s>_total_eur = energy + grid fees + taxes and levies."""
    if pf is None:
        return g
    p = pf[pf["portfolio"] == name]
    if p.empty:
        return g
    p = p.set_index("run")
    idx = g["run"].to_numpy()
    other = (g.get("grid_fee_eur", 0.0) + g.get("levies_eur", 0.0))
    new = {c: p[c].reindex(idx).to_numpy() for c in p.columns if c.startswith("src_")}
    for c in [c for c in new if c.endswith("_energy_eur")]:
        new[c[:-len("energy_eur")] + "total_eur"] = new[c] + np.asarray(other)
    return g.drop(columns=[c for c in new if c in g]).assign(**new)


def kpis(pf: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Workbook Run_KPIs per portfolio and strategy, mean over runs, energy cost only
    (EUR/MWh of load). delta = vs. the baseline strategy of the same portfolio."""
    sc = cfg["sourcing"]
    bs = sc["baseline"]
    rows = []
    for name, g in pf.groupby("portfolio", sort=False):
        m = g.mean(numeric_only=True)
        load = (g[f"src_{bs}_spot_mwh"] + g[f"src_{bs}_hedge_mwh"] + g[f"src_{bs}_ppa_mwh"]
                - g[f"src_{bs}_sold_mwh"]).mean()          # volume balance: load = ppa + hedge + spot - sold
        ref = m[f"src_{bs}_energy_eur"] / load
        for s in sourcing.strategy_names(cfg):
            x = lambda k: m[f"src_{s}_{k}"]
            per = lambda k: x(k) / load
            vol = x("hedge_mwh") + x("ppa_mwh")
            row = {"portfolio": name, "n_sites": int(m["n_sites"]), "strategy": s,
                   "label": sc["strategies"][s].get("label", s), "load_mwh": load,
                   "peak_load_mwh": x("peak_load_mwh"), "hedge_mwh": x("hedge_mwh"), "ppa_mwh": x("ppa_mwh"),
                   "hedge_share_of_peak": x("hedge_mwh") / x("peak_load_mwh") if x("peak_load_mwh") else 0.0,
                   "hedge_share_of_total": x("hedge_mwh") / load, "ppa_share_of_total": x("ppa_mwh") / load,
                   "energy_eur_mwh": per("energy_eur"), "delta_eur_mwh": per("energy_eur") - ref,
                   "band_low_eur_mwh": per("band_low_eur") - ref, "band_high_eur_mwh": per("band_high_eur") - ref,
                   "sold_pct_of_hedge_ppa": 100 * x("sold_mwh") / vol if vol else 0.0,
                   "sold_neg_pct": 100 * x("sold_neg_price_mwh") / vol if vol else 0.0,
                   "ppa_neg_pct": 100 * x("ppa_neg_mwh") / x("ppa_mwh") if x("ppa_mwh") else 0.0,
                   "premium_break_even_eur_mwh": -(per("energy_eur") - ref) * load / vol if vol else np.nan}
            for k in sourcing.OVERLAYS + tuple(sourcing.o6_name(d) for d in sourcing.sell_back_cases(sc)):
                row[k.replace("_eur", "_eur_mwh")] = per(k)
            rows.append(row)
    return pd.DataFrame(rows)


def lines(pf: pd.DataFrame, cfg: dict) -> list[str]:
    """Batch summary block: Run_KPIs per strategy for ALL and the robustness portfolio."""
    k = kpis(pf, cfg)
    sc = cfg["sourcing"]
    o6 = [sourcing.o6_name(d) for d in sourcing.sell_back_cases(sc)]
    L = ["Sourcing per portfolio (sites summed per run, then priced once), energy only, EUR/MWh of load,",
         "mean over runs. delta = vs. day-ahead only; band = forward level and PPA price Low / High (O1 + O3);",
         "O2 neutral quarterly shape, O4 supplier service fee, O5 transaction cost, O6 sell-back discount, O7 PPA",
         "clause B (no delivery at negative DA). Hedge share of peak = hedged / peak-hour MWh."]
    for name in [n for n in ("ALL", robustness_label(cfg)) if n in set(k["portfolio"])]:
        g = k[k["portfolio"] == name]
        L.append(f"  {name} ({int(g['n_sites'].iloc[0])} sites, load {g['load_mwh'].iloc[0]:,.0f} MWh, "
                 f"day-ahead only {g['energy_eur_mwh'].iloc[0]:.2f} EUR/MWh incl. supplier service fee)")
        L.append(f"    {'strategy':<36}{'delta':>7}{'band':>15}{'peak %':>8}{'total %':>8}{'PPA %':>7}{'sold %':>7}"
                 f"{'O2':>7}{'O4 low/high':>13}{'O5 low/high':>13}" + "".join(f"{'O6 d' + n[3:-4].replace('p', '.'):>9}" for n in o6)
                 + f"{'O7':>7}")
        for _, r in g.iloc[1:].iterrows():
            L.append(f"    {r['label']:<36}{r['delta_eur_mwh']:>+7.2f}{r['band_low_eur_mwh']:>+7.2f}..{r['band_high_eur_mwh']:>+6.2f}"
                     f"{100 * r['hedge_share_of_peak']:>8.1f}{100 * r['hedge_share_of_total']:>8.1f}"
                     f"{100 * r['ppa_share_of_total']:>7.1f}{r['sold_pct_of_hedge_ppa']:>7.1f}{r['o2_neutral_eur_mwh']:>+7.2f}"
                     f"{r['o4_low_eur_mwh']:>+7.2f}/{r['o4_high_eur_mwh']:<+5.2f}{r['o5_low_eur_mwh']:>+7.2f}/{r['o5_high_eur_mwh']:<+5.2f}"
                     + "".join(f"{r[n.replace('_eur', '_eur_mwh')]:>+9.2f}" for n in o6) + f"{r['o7_eur_mwh']:>+7.2f}")
    return L
