"""One-at-a-time sensitivity over the multi-site model.

  python -m chargepark sensitivity [--runs 30] [--cpo ..] [--only grid_cap,da_price]

A base batch runs with config.yaml as it is. Then for every value of every
parameter in `sensitivity.parameters` one batch runs with only that dotted
config path changed (same sites, seeds and synthetic sessions where the
parameter does not change them). Every batch prices all sourcing strategies,
so the result is scenario x strategy x CPO.

Output <output.dir>/sensitivity/<id>/:
  sensitivity.csv          long table: scenario, parameter, value, cpo (incl. ALL),
                           strategy, total EUR/MWh P10/P50/P90, components, volumes
  sensitivity_summary.txt  base strategy table, one-at-a-time deltas, cost buckets per
                           parameter, cost shares vs. the reported actual 2026 split
  sensitivity_buckets.csv  compact: per parameter the base case and every value, for ALL,
                           each CPO and each site, baseline strategy: commodity, supplier
                           service fee, grid fees, taxes and levies, total (EUR), EUR/MWh,
                           change vs. base, grid energy, energy not delivered, peak,
                           value of energy not delivered (config, F12) and total incl. it
                           (simulated year closest to the median, as on the dashboard)
  tornado.png/.pdf         ALL sites, baseline strategy: total EUR/MWh vs. base
  strategies.png/.pdf      base case: EUR/MWh per CPO and strategy, cost components
  strategy_by_scenario.png/.pdf  strategy minus baseline strategy in every scenario
  cost_shares.png/.pdf     model cost split vs. the reported actual split
  batches/<scenario>/      the batch outputs (no per-site run directories)
"""

from __future__ import annotations

import copy
import time
from pathlib import Path

import numpy as np
import pandas as pd

from .batch import run_sites
from .results import new_run_dir

def reported_shares(cfg: dict) -> dict | None:
    """Provided actual cost split (config sensitivity.reported_cost_shares: label, note,
    shares commodity / grid / levies / service in %), a plausibility check only; None if absent."""
    r = (cfg.get("sensitivity") or {}).get("reported_cost_shares")
    return r if r and r.get("shares") else None


def get_path(cfg: dict, path: str):
    x = cfg
    for k in path.split("."):
        x = x.get(k) if isinstance(x, dict) else None
    return x


def set_path(cfg: dict, path: str, value) -> dict:
    c = copy.deepcopy(cfg)
    x = c
    keys = path.split(".")
    for k in keys[:-1]:
        x = x.setdefault(k, {})
    x[keys[-1]] = value
    return c


def scenarios(cfg: dict, only=None) -> list[dict]:
    out = [{"scenario": "base", "parameter": "base", "label": "Base case", "path": None, "value": None}]
    for p in cfg["sensitivity"]["parameters"]:
        if only and p["name"] not in only:
            continue
        for v in p["values"]:
            out.append({"scenario": f"{p['name']}={v}", "parameter": p["name"], "label": p["label"],
                        "path": p["path"], "value": v, "base_value": get_path(cfg, p["path"]),
                        "also": p.get("also") or {}, "variant_of": p.get("variant_of"),
                        "base_scenario": p.get("base_scenario")})
    return out


def scenario_cfg(cfg: dict, sc: dict) -> dict:
    """Config of one scenario: the parameter's value plus its fixed `also` overrides."""
    if sc["path"] is None:
        return cfg
    c = set_path(cfg, sc["path"], sc["value"])
    for path, v in (sc.get("also") or {}).items():
        c = set_path(c, path, v)
    return c


def long_rows(sc: dict, cpo_df: pd.DataFrame, strategies: list[str]) -> list[dict]:
    rows = []
    for _, r in cpo_df.iterrows():
        for s in strategies:
            p = f"src_{s}_"
            rows.append({
                "scenario": sc["scenario"], "parameter": sc["parameter"], "label": sc["label"],
                "value": sc["value"], "cpo": r["cpo"], "n_sites": r["n_sites"], "strategy": s,
                "eur_mwh_total_p10": r[p + "eur_mwh_total_p10"], "eur_mwh_total": r[p + "eur_mwh_total"],
                "eur_mwh_total_p90": r[p + "eur_mwh_total_p90"],
                "eur_mwh_energy": r[p + "eur_mwh_energy"], "eur_mwh_grid": r["eur_mwh_grid"],
                "eur_mwh_levies": r["eur_mwh_levies"],
                "total_cost_eur": r[p + "total_eur"], "energy_mwh": r["energy_mwh"],
                "energy_lost_pct": r["energy_lost_pct"], "peak_15min_kw_sum": r["peak_15min_kw"],
                "grid_fee_eur": r["grid_fee_eur"], "levies_eur": r["levies_eur"],
                "hedge_mwh": r[p + "hedge_mwh"], "spot_mwh": r[p + "spot_mwh"],
                "sold_mwh": r[p + "sold_mwh"], "sold_neg_price_mwh": r[p + "sold_neg_price_mwh"],
                "share_commodity_pct": r[p + "share_commodity_pct"],
                "share_grid_pct": r[p + "share_grid_pct"], "share_levies_pct": r[p + "share_levies_pct"],
                "share_service_pct": r[p + "share_service_pct"],
            })
    return rows


def run_sensitivity(cfg: dict, runs=None, cpos=None, only=None, out_root=None, log=print) -> Path:
    if not cfg.get("sourcing", {}).get("enabled"):
        raise SystemExit("sensitivity needs sourcing.enabled = true")
    t0 = time.time()
    sens = cfg["sensitivity"]
    runs = int(runs or sens["runs"])
    scs = scenarios(cfg, only)
    root = Path(out_root or cfg["output"]["dir"]) / sens["output_subdir"]
    out = new_run_dir(root, cfg, {"sensitivity": [s["scenario"] for s in scs], "runs": runs})
    strategies = list(cfg["sourcing"]["strategies"])
    log(f"Sensitivity: {len(scs)} batches x {runs} runs -> {out}")
    cache, rows = {}, []
    quiet = lambda *a, **k: None
    for i, sc in enumerate(scs, 1):
        c = scenario_cfg(cfg, sc)
        t = time.time()
        bdir = run_sites(c, cpos=cpos, runs=runs, log=quiet, write_site_dirs=False,
                         root_dir=out / "batches" / sc["scenario"].replace("=", "_"), cache=cache)
        cpo_df = pd.read_csv(bdir / "cpo_summary.csv")
        rows += long_rows(sc, cpo_df, strategies)
        a = cpo_df[cpo_df["cpo"] == "ALL"].iloc[0]
        log(f"[{i}/{len(scs)}] {sc['scenario']:<24} {time.time() - t:4.0f} s | ALL "
            f"{a['energy_mwh']:,.0f} MWh, " + ", ".join(
                f"{s} {a[f'src_{s}_eur_mwh_total']:.1f}" for s in strategies) + " EUR/MWh")
    df = pd.DataFrame(rows)
    base = df[df["scenario"] == "base"].set_index(["cpo", "strategy"])["eur_mwh_total"]
    df["delta_vs_base_eur_mwh"] = df["eur_mwh_total"] - base.reindex(
        pd.MultiIndex.from_frame(df[["cpo", "strategy"]])).to_numpy()
    bs = cfg["sourcing"]["baseline"]
    ref = df[df["strategy"] == bs].set_index(["scenario", "cpo"])["eur_mwh_total"]
    df["delta_vs_baseline_strategy_eur_mwh"] = df["eur_mwh_total"] - ref.reindex(
        pd.MultiIndex.from_frame(df[["scenario", "cpo"]])).to_numpy()
    df.to_csv(out / "sensitivity.csv", index=False)
    buckets = bucket_table(cfg, out, scs)
    buckets.to_csv(out / "sensitivity_buckets.csv", index=False)

    text = summary_text(cfg, df, scs, runs, time.time() - t0, buckets)
    (out / "sensitivity_summary.txt").write_text(text + "\n", encoding="utf-8")
    try:
        from .plots.sensitivity import plot_all
        for p in plot_all(df, cfg, out):
            log(f"wrote {p}")
    except ImportError as e:                       # matplotlib missing
        log(f"plots skipped: {e}")
    if not only:
        from .dashboard import build_dashboard
        try:
            log(f"wrote {build_dashboard(cfg, sens_dir=out)}")
        except SystemExit as e:                    # no site batch with per-site dirs yet
            log(f"dashboard skipped: {e}")
    log("")
    log(text)
    log(f"\nOutputs written to {out.resolve()}")
    return out


from .metered import sessions_note  # noqa: E402


def bucket_table(cfg: dict, out: Path, scs: list[dict]) -> pd.DataFrame:
    """Compact table: per parameter, the base case and every value; ALL, CPOs and sites;
    baseline strategy. Components of the simulated year closest to the median (they add
    up to the total), the same values the dashboard shows."""
    from .dashboard import _results
    from .portfolio import read as read_pf
    strategies = list(cfg["sourcing"]["strategies"])
    s = cfg["sourcing"]["baseline"]
    res = {}
    for sc in scs:
        bdir = out / "batches" / sc["scenario"].replace("=", "_")
        r = pd.read_csv(bdir / "mc_runs_all.csv")
        res[sc["scenario"]] = (_results(r, strategies, None, read_pf(bdir)), dict(zip(r["site_id"], r["cpo"])))
    base, cpo_of = res["base"]
    lost_value = float(cfg["sensitivity"].get("lost_energy_value_eur_mwh", 0.0))
    rows = []
    for p in dict.fromkeys(x["parameter"] for x in scs if x["parameter"] != "base"):
        first = next(x for x in scs if x["parameter"] == p)
        bv, ref = first["base_value"], first.get("base_scenario")
        ref_sc = next((x for x in scs if x["scenario"] == ref), None) if ref else None
        if ref and ref_sc is None:          # reference scenario not run (--only): skip the variant
            continue
        head = dict(scs[0], value="as configured" if bv is None else bv, base=True)
        if ref_sc is not None:              # variant: its base row is the rule at the base limits
            head = dict(ref_sc, value="as configured" if bv is None else bv, base=True)
        group = [head] +                 [dict(x, base=False) for x in scs if x["parameter"] == p]
        if all(isinstance(g["value"], (int, float)) for g in group):
            group.sort(key=lambda g: g["value"])
        for g in group:
            for key, e in res[g["scenario"]][0].items():
                d, b = e["strategies"][s], base[key]["strategies"][s]
                level = "ALL" if key == "ALL" else ("CPO" if key.startswith("CPO:") else "site")
                rows.append({
                    "parameter": p, "value": g["value"], "base_case": g["base"], "scenario": g["scenario"],
                    "level": level, "id": key.removeprefix("CPO:"),
                    "cpo": key[4:] if level == "CPO" else (cpo_of.get(key, "") if level == "site" else "ALL"),
                    "strategy": s, "commodity_eur": 1e3 * d["commodity_keur"], "service_fee_eur": 1e3 * d["service_keur"],
                    "grid_fees_eur": 1e3 * (e["grid_cap_keur"] + e["grid_energy_keur"] + e["grid_meter_keur"]),
                    "grid_capacity_charge_eur": 1e3 * e["grid_cap_keur"], "levies_eur": 1e3 * e["levies_keur"],
                    "total_eur": 1e3 * d["total_keur"], "total_eur_mwh": d["p50"],
                    "delta_vs_base_eur_mwh": d["p50"] - b["p50"],
                    "delta_vs_base_eur": 1e3 * (d["total_keur"] - b["total_keur"]),
                    "grid_energy_mwh": e["energy_mwh"], "energy_not_delivered_mwh": e["energy_free_mwh"] - e["energy_mwh"],
                    "energy_not_delivered_pct": e["lost_pct"], "peak_15min_kw": e["peak_kw"],
                    "lost_energy_value_eur_mwh": lost_value,
                    "lost_energy_value_eur": lost_value * (e["energy_free_mwh"] - e["energy_mwh"]),
                    "total_incl_lost_energy_eur": 1e3 * d["total_keur"] + lost_value * (e["energy_free_mwh"] - e["energy_mwh"]),
                })
    order = {"ALL": 0, "CPO": 1, "site": 2}
    params = {p: i for i, p in enumerate(dict.fromkeys(r["parameter"] for r in rows))}   # config order
    df = pd.DataFrame(rows)
    df["_p"], df["_o"] = df["parameter"].map(params), df["level"].map(order)
    return (df.sort_values(["_p", "_o", "cpo", "id"], kind="stable").drop(columns=["_p", "_o"])
            .reset_index(drop=True))


def summary_text(cfg: dict, df: pd.DataFrame, scs: list[dict], runs: int, runtime: float,
                 buckets: pd.DataFrame | None = None) -> str:
    sc = cfg["sourcing"]
    bs = sc["baseline"]
    strategies = list(sc["strategies"])
    w = 110
    b = df[df["scenario"] == "base"]
    L = ["=" * w, f"Sensitivity: {len(scs)} batches, {runs} Monte Carlo runs per site, runtime {runtime:.0f} s",
         f"Sites: {int(b['n_sites'].max())}. {sessions_note(cfg)}. Prices 2025 DA ({(cfg.get('country') or {}).get('day_ahead_source_short', '')}).",
         "All figures are total EUR/MWh = energy (strategy) + grid fees + taxes and levies, VAT excluded,",
         "P50 over runs of the per-run sum over sites. ASSUMPTIONS: grid cap (agreed), arrival profile, SOC, vehicle mix,",
         "forward prices, supplier service fee, sell-back spread, summer hedge ratio and all sensitivity ranges.",
         "-" * w, "BASE CASE per CPO and strategy, total EUR/MWh P50 [P10 to P90]:"]
    L.append(f"  {'CPO':<11}" + "".join(f"{s:>22}" for s in strategies))
    for cpo, g in b.groupby("cpo", sort=False):
        g = g.set_index("strategy")
        L.append(f"  {cpo:<11}" + "".join(
            f"{g.loc[s, 'eur_mwh_total']:>9.1f} [{g.loc[s, 'eur_mwh_total_p10']:.0f}-{g.loc[s, 'eur_mwh_total_p90']:.0f}]"
            .rjust(22) for s in strategies))
    a = b[b["cpo"] == "ALL"].set_index("strategy")
    L += ["", f"  ALL sites, volumes per strategy (MWh, P50): load {a['energy_mwh'].iloc[0]:,.0f}"]
    for s in strategies:
        L.append(f"    {s:<12} hedged {a.loc[s, 'hedge_mwh']:>8,.0f} | bought spot {a.loc[s, 'spot_mwh']:>8,.0f} | "
                 f"sold back {a.loc[s, 'sold_mwh']:>7,.0f} (of which at negative DA {a.loc[s, 'sold_neg_price_mwh']:,.0f})"
                 f" | energy {a.loc[s, 'eur_mwh_energy']:.1f} EUR/MWh")
    L += ["-" * w, f"ONE AT A TIME, ALL sites: total EUR/MWh P50 per strategy, change vs. base in brackets"]
    L.append(f"  {'scenario':<28}" + "".join(f"{s:>18}" for s in strategies) + f"{'MWh':>9}{'lost %':>8}")
    al = df[df["cpo"] == "ALL"]
    for name in dict.fromkeys(al["scenario"]):
        g = al[al["scenario"] == name].set_index("strategy")
        L.append(f"  {name:<28}" + "".join(
            f"{g.loc[s, 'eur_mwh_total']:.1f} ({g.loc[s, 'delta_vs_base_eur_mwh']:+.1f})".rjust(18)
            for s in strategies) + f"{g['energy_mwh'].iloc[0]:>9,.0f}{g['energy_lost_pct'].iloc[0]:>8.1f}")
    if buckets is not None and len(buckets):
        L += ["-" * w, f"COST BUCKETS, ALL sites, strategy {bs}, kEUR per year (sensitivity_buckets.csv: also per CPO and site):",
              f"  {'parameter = value':<32}{'commodity':>10}{'service':>9}{'grid':>8}{'levies':>8}{'total':>8}"
              f"{'EUR/MWh':>9}{'vs base':>9}{'MWh':>8}{'not deliv.':>11}"]
        for _, r in buckets[buckets["level"] == "ALL"].iterrows():
            v = r["value"]
            v = "workbook" if pd.isna(v) else (f"{v:g}" if isinstance(v, (int, float)) else str(v))
            L.append(f"  {(str(r['parameter']) + ' = ' + v + (' (base)' if r['base_case'] else '')):<32}"
                     f"{r['commodity_eur'] / 1e3:>10,.0f}{r['service_fee_eur'] / 1e3:>9,.1f}{r['grid_fees_eur'] / 1e3:>8,.0f}"
                     f"{r['levies_eur'] / 1e3:>8,.0f}{r['total_eur'] / 1e3:>8,.0f}{r['total_eur_mwh']:>9.1f}"
                     f"{r['delta_vs_base_eur_mwh']:>+9.1f}{r['grid_energy_mwh']:>8,.0f}{r['energy_not_delivered_pct']:>10.2f}%")
    rep = reported_shares(cfg)
    if rep is None:
        L.append("=" * w)
        return "\n".join(L)
    L += ["-" * w, f"COST SHARES, ALL sites, strategy {bs}, base case vs. {rep.get('label', 'reported split')}:"]
    r = a.loc[bs]
    L.append(f"  {'':<12}{'commodity':>11}{'grid':>8}{'levies':>8}{'service':>9}")
    L.append(f"  {'model':<12}{r['share_commodity_pct']:>10.1f}%{r['share_grid_pct']:>7.1f}%"
             f"{r['share_levies_pct']:>7.1f}%{r['share_service_pct']:>8.1f}%")
    c = rep["shares"]
    L.append(f"  {'reported':<12}{c['commodity']:>10.1f}%{c['grid']:>7.1f}%{c['levies']:>7.1f}%{c['service']:>8.1f}%")
    if rep.get("note"):
        L.append(f"  {rep['note']}")
    L.append("=" * w)
    return "\n".join(L)
