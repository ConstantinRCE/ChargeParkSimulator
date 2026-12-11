"""Sensitivity plots (written by chargepark.sensitivity into its output dir)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .style import BLACK, GREEN, LEVIES, SERIES, div_cmap, figure, finish, save

from ..metered import sessions_note


def note(cfg: dict) -> str:
    return (f"{sessions_note(cfg)}; 2025 {(cfg.get('country') or {}).get('day_ahead_source_short', '')} DA prices. PLACEHOLDERS: grid cap, arrival profile, "
            "SOC, vehicle mix, forward prices, supplier service fee, sell-back spread, summer hedge ratio, sensitivity ranges.")


def _fmt(v) -> str:
    if v is None:
        return "workbook (else 0)"
    try:
        f = float(v)
        return f"{f:g}"
    except (TypeError, ValueError):
        return str(v)


def _variants(cfg: dict) -> set[str]:
    """Parameters that are variants of another (load management rules): kept out of the
    one-at-a-time charts, shown in the dashboard's grid connection card."""
    return {p["name"] for p in cfg["sensitivity"]["parameters"] if p.get("variant_of")}


def tornado(df: pd.DataFrame, cfg: dict):
    bs = cfg["sourcing"]["baseline"]
    d = df[(df["cpo"] == "ALL") & (df["strategy"] == bs) & (df["scenario"] != "base")
           & ~df["parameter"].isin(_variants(cfg))]
    base = df[(df["cpo"] == "ALL") & (df["strategy"] == bs) & (df["scenario"] == "base")]["eur_mwh_total"].iloc[0]
    params = list(dict.fromkeys(d["parameter"]))
    rng = {p: d[d["parameter"] == p]["delta_vs_base_eur_mwh"].abs().max() for p in params}
    params.sort(key=lambda p: rng[p])
    fig, ax = figure(size=(10, 0.6 * len(params) + 1.8))
    for i, p in enumerate(params):
        g = d[d["parameter"] == p].sort_values("delta_vs_base_eur_mwh")
        x = g["delta_vs_base_eur_mwh"].to_numpy()
        lo, hi = min(x.min(), 0), max(x.max(), 0)
        ax.barh(i, hi - lo, left=lo, height=0.5, color=GREEN, alpha=0.25)
        ax.plot(x, [i] * len(x), "o", color=GREEN, ms=5)
        for k, (xv, v) in enumerate(zip(x, g["value"])):      # alternate above / below
            ax.annotate(_fmt(v), (xv, i), xytext=(0, 7 if k % 2 == 0 else -13), textcoords="offset points",
                        ha="center", fontsize=7)
    ax.axvline(0, color=BLACK, lw=0.8)
    lo_all = min(d["delta_vs_base_eur_mwh"].min(), 0)
    hi_all = max(d["delta_vs_base_eur_mwh"].max(), 0)
    pad = 0.06 * (hi_all - lo_all or 1)
    ax.set_xlim(lo_all - pad, hi_all + pad)
    ax.set_yticks(range(len(params)))
    labels = {p: d[d["parameter"] == p]["label"].iloc[0] for p in params}
    bv = {s["name"]: s for s in cfg["sensitivity"]["parameters"]}
    from ..sensitivity import get_path
    ax.set_yticklabels([f"{labels[p]}\nbase {_fmt(get_path(cfg, bv[p]['path']))}" if p in bv else labels[p]
                        for p in params])
    ax.set_xlabel(f"Change in total cost vs. base case (EUR/MWh), base {base:.1f} EUR/MWh")
    ax.set_title(f"Sensitivity of the total cost, all sites, strategy {bs} (one parameter at a time)")
    ax.grid(axis="y", visible=False)
    finish(fig, ["Numbers next to the dots: tested value. Total = energy + grid fees + taxes and levies, P50 over runs.",
                 note(cfg)])
    return fig


def strategies(df: pd.DataFrame, cfg: dict):
    bs = cfg["sourcing"]["baseline"]
    b = df[df["scenario"] == "base"]
    cpos = list(dict.fromkeys(b["cpo"]))
    fig, (a1, a2) = figure(2, 1, size=(10, 7.5), sharex=False)
    y = np.arange(len(cpos))[::-1]
    r = b[b["strategy"] == bs].set_index("cpo").loc[cpos]
    service = r["share_service_pct"] / 100 * r["eur_mwh_total"]
    parts = [("Commodity", r["eur_mwh_energy"] - service), ("Supplier service fee", service),
             ("Grid fees", r["eur_mwh_grid"]), ("Taxes and levies", r["eur_mwh_levies"])]
    left = np.zeros(len(cpos))
    for (lab, v), col in zip(parts, SERIES[:3] + [LEVIES]):
        a1.barh(y, v.to_numpy(), left=left, height=0.6, color=col, label=lab)
        left += v.to_numpy()
    for yi, tot in zip(y, left):
        a1.text(tot + 2, yi, f"{tot:.0f}", va="center", fontsize=8)
    a1.set_yticks(y)
    a1.set_yticklabels(cpos)
    a1.set_xlabel("Total cost (EUR/MWh)")
    a1.set_title(f"Base case, strategy {bs}: cost components per CPO")
    a1.legend(ncol=4, loc="lower center", bbox_to_anchor=(0.5, 1.08))
    a1.grid(axis="y", visible=False)
    others = [s for s in cfg["sourcing"]["strategies"] if s != bs]
    off = np.linspace(-0.2, 0.2, max(len(others), 1))
    for k, (s, col) in enumerate(zip(others, SERIES[1:])):
        g = b[b["strategy"] == s].set_index("cpo").loc[cpos]
        a2.plot(g["delta_vs_baseline_strategy_eur_mwh"], y + off[k], "o", color=col, ms=6, label=s)
    a2.axvline(0, color=BLACK, lw=0.8)
    a2.set_yticks(y)
    a2.set_yticklabels(cpos)
    a2.set_xlabel(f"Total cost minus strategy {bs} (EUR/MWh)")
    a2.set_title("Sourcing strategies vs. baseline (base case)")
    if len(others) > 1:
        a2.legend(loc="best")
    a2.grid(axis="y", visible=False)
    st = cfg["sourcing"]["strategies"]
    desc = "; ".join(f"{s}: hedge {'/'.join(f'{100 * x:.0f}' for x in v['hedge_ratio'])} %"
                     + (f" + PPA {100 * v['ppa_share']:.0f} %" if v.get("ppa_share") else "") for s, v in st.items())
    finish(fig, [f"Hedge ratio per quarter Q1/Q2/Q3/Q4: {desc}. Hedges are flat baseload blocks.", note(cfg)])
    return fig


def strategy_by_scenario(df: pd.DataFrame, cfg: dict):
    bs = cfg["sourcing"]["baseline"]
    others = [s for s in cfg["sourcing"]["strategies"] if s != bs]
    a = df[(df["cpo"] == "ALL") & ~df["parameter"].isin(_variants(cfg))]
    scen = list(dict.fromkeys(a["scenario"]))
    m = (a[a["strategy"].isin(others)].pivot(index="scenario", columns="strategy",
                                             values="delta_vs_baseline_strategy_eur_mwh").loc[scen, others])
    fig, ax = figure(size=(2.2 * len(others) + 4, 0.35 * len(scen) + 1.8))
    lim = max(float(np.nanmax(np.abs(m.to_numpy()))), 0.5)
    im = ax.imshow(m.to_numpy(), cmap=div_cmap(), vmin=-lim, vmax=lim, aspect="auto")
    for (i, j), v in np.ndenumerate(m.to_numpy()):
        ax.text(j, i, f"{v:+.1f}", ha="center", va="center", fontsize=8,
                color="white" if abs(v) > 0.55 * lim else BLACK)
    ax.set_xticks(range(len(others)))
    ax.set_xticklabels(others)
    ax.set_yticks(range(len(scen)))
    ax.set_yticklabels(scen)
    ax.grid(False)
    ax.set_title(f"Strategy minus {bs}, all sites (EUR/MWh, negative = cheaper than {bs})")
    fig.colorbar(im, ax=ax, label="EUR/MWh")
    finish(fig, ["P50 over runs. Forward prices stay fixed when the DA price level changes.", note(cfg)])
    return fig


def cost_shares(df: pd.DataFrame, cfg: dict):
    from ..sensitivity import reported_shares
    rep = reported_shares(cfg)
    bs = cfg["sourcing"]["baseline"]
    r = df[(df["scenario"] == "base") & (df["cpo"] == "ALL") & (df["strategy"] == bs)].iloc[0]
    rows = {"Model, all sites (2025 prices)": [r["share_commodity_pct"], r["share_grid_pct"],
                                               r["share_levies_pct"], r["share_service_pct"]],
            rep.get("label", "Reported split"): [rep["shares"][k] for k in ("commodity", "grid", "levies", "service")]}
    labels = ["Commodity", "Grid fees", "Taxes and levies", "Service, green electricity, metering"]
    fig, ax = figure(size=(10, 2.8))
    names = list(rows)[::-1]
    left = np.zeros(len(names))
    for k, (lab, col) in enumerate(zip(labels, [SERIES[0], SERIES[2], LEVIES, SERIES[1]])):
        v = np.array([rows[n][k] for n in names])
        ax.barh(range(len(names)), v, left=left, color=col, height=0.55, label=lab)
        for i, (l0, vv) in enumerate(zip(left, v)):
            if vv > 4:
                ax.text(l0 + vv / 2, i, f"{vv:.1f} %", ha="center", va="center", color="white", fontsize=8)
        left += v
    ax.set_yticks(range(len(names)))
    ax.set_yticklabels(names)
    ax.set_xlim(0, 100)
    ax.set_xlabel("Share of total cost (%)")
    ax.set_title(f"Cost split: model (strategy {bs}) vs. reported actual")
    ax.legend(ncol=4, loc="lower center", bbox_to_anchor=(0.5, 1.12))
    ax.grid(axis="y", visible=False)
    finish(fig, ["Reported split from the kick-off mail (portfolio, 2026). Model grid share depends on the PLACEHOLDER "
                 "grid cap (capacity price x peak).", note(cfg)])
    return fig


def plot_all(df: pd.DataFrame, cfg: dict, out: Path) -> list[Path]:
    import matplotlib.pyplot as plt
    from ..sensitivity import reported_shares
    paths = []
    for name, f in (("tornado", tornado), ("strategies", strategies),
                    ("strategy_by_scenario", strategy_by_scenario), ("cost_shares", cost_shares)):
        one_at_a_time = (df["scenario"] != "base") & ~df["parameter"].isin(_variants(cfg))
        if name == "tornado" and not one_at_a_time.any():
            continue
        if name == "cost_shares" and reported_shares(cfg) is None:
            continue
        fig = f(df, cfg)
        paths += save(fig, name, out)
        plt.close(fig)
    return paths
