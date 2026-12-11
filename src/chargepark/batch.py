"""Run the Monte Carlo model for every site of a site workbook.

Output: <output.dir>/sites/<batch_id>/
  batch_summary.txt       assumptions, input issues, site, CPO and strategy tables
  sites_summary.csv       one row per site: inputs used + P10/P50/P90 KPIs
  cpo_summary.csv         per CPO and for ALL sites: per-run sums over the sites,
                          then P10/P50/P90 (incl. every sourcing strategy)
  mc_runs_all.csv         every Monte Carlo run of every site
  demand_flags.csv        months that were gap-filled, not open or flagged high
  input_issues.txt        workbook validation messages
  <site_id>/              a normal run directory (plots: python -m chargepark.plots
                          --run <site dir>) plus demand_resolved.csv and
                          sessions_synthetic.csv or sessions_metered.csv (input
                          format, re-runnable)
Sites listed in sites.session_data use their metered session list (metered.py)
instead of synthetic sessions, unless synthetic_sessions=True.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import portfolio, sourcing
from .curves import load_curves
from .io import load_prices, synthetic_prices
from .levies import rate_text
from .metered import load_session_data, metered_monthly, metered_sessions
from .montecarlo import run_montecarlo
from .report import format_summary, summary_table
from .representatives import build_representatives
from .results import new_run_dir, write_results
from .sites import (arrival_profile, load_workbook, resolve_demand, sessions_to_csv, site_config,
                    site_rng, synth_sessions)
from .vehicles import Catalog

SUM_COLS = ["energy_mwh", "energy_unconstrained_mwh", "cost_eur", "grid_fee_eur",
            "grid_fee_capacity_eur", "grid_fee_energy_eur", "grid_fee_metering_eur", "total_cost_eur",
            "cost_nocap_eur", "grid_fee_nocap_eur", "total_cost_nocap_eur",
            "levies_eur", "levies_nocap_eur",
            "peak_15min_kw", "peak_15min_unconstrained_kw"]
SITE_P50 = ["energy_mwh", "energy_lost_pct", "sessions_curtailed_pct", "peak_15min_kw",
            "peak_15min_unconstrained_kw", "full_load_hours", "full_load_hours_nocap",
            "cost_eur", "avg_cost_eur_mwh", "grid_fee_eur", "grid_fee_nocap_eur",
            "levies_eur", "levies_nocap_eur",
            "total_cost_nocap_eur", "total_eur_mwh_nocap"]
SITE_P10_90 = ["total_cost_eur", "total_eur_mwh"]


class _SessionReportLike:
    """Minimal stand-in for io.SessionReport in report.format_summary."""
    def __init__(self, n, year):
        self.n_kept = self.n_read = n
        self.year = year


def _pct(s: pd.Series, q) -> float:
    return float(np.percentile(s, q))


def strategy_cols(cols) -> list[str]:
    """src_<s>_* columns that add up over sites (EUR and MWh)."""
    return [c for c in cols if c.startswith("src_") and (c.endswith("_eur") or c.endswith("_mwh"))]


def run_sites(cfg: dict, workbook=None, cpos=None, site_ids=None, runs=None, out_root=None,
              synthetic=False, log=print, write_site_dirs=True, root_dir=None,
              cache: dict | None = None, synthetic_sessions: bool = False) -> Path:
    """write_site_dirs=False skips the per-site run directories (sensitivity
    batches). root_dir: write into this directory instead of a new batch dir.
    cache: curves, representatives, prices and session data reused across calls.
    synthetic_sessions: ignore sites.session_data (synthetic sessions everywhere)."""
    t_all = time.time()
    wb_path = workbook or cfg["sites"]["workbook"]
    wb = load_workbook(wb_path)
    ids = wb.cpo_sites(cpos, site_ids)
    excl = {c.lower() for c in cfg["sites"].get("exclude_cpos") or []}
    if excl and not cpos:
        dropped = [i for i in ids if str(wb.sites.loc[i, "cpo"]).lower() in excl]
        ids = [i for i in ids if i not in dropped]
        if dropped:
            log(f"Excluded by sites.exclude_cpos: {', '.join(dropped)}")
    if not ids:
        raise SystemExit(f"No sites match cpo={cpos} site={site_ids} in {wb_path}")
    runs = int(runs or cfg["montecarlo"]["runs"])
    cfg = {**cfg, "montecarlo": {**cfg["montecarlo"], "runs": runs}}
    if root_dir is not None:
        batch = Path(root_dir)
        batch.mkdir(parents=True, exist_ok=True)
    else:
        root = Path(out_root or cfg["output"]["dir"]) / cfg["sites"]["output_subdir"]
        batch = new_run_dir(root, cfg, {"workbook": str(Path(wb_path).resolve()), "sites": ids,
                                        "synthetic_prices": synthetic,
                                        "synthetic_sessions_forced": synthetic_sessions})
    log(f"Workbook {wb_path}: {len(wb.sites)} sites, running {len(ids)} -> {batch}")
    (batch / "input_issues.txt").write_text("\n".join(wb.issues) + "\n", encoding="utf-8")
    for msg in wb.issues:
        log(f"  input: {msg}")

    cache = {} if cache is None else cache
    if "curves" not in cache:
        cache["curves"] = load_curves(cfg)
    curves = cache["curves"]
    reps = cache.setdefault("reps", {})
    prices_by_year = cache.setdefault("prices", {})
    if synthetic_sessions:
        metered = {}
    else:
        if "metered" not in cache:
            cache["metered"] = load_session_data(cfg)
        metered = cache["metered"]
        if metered:
            log(f"Metered session data for {len(metered)} sites: "
                f"{', '.join(sorted(set(metered) & set(ids))) or 'none in this run'}")
    all_runs, site_rows, flags, skipped = [], [], [], []
    acc = portfolio.Accumulator(cfg) if portfolio.enabled(cfg) else None
    for n, sid in enumerate(ids, 1):
        site = wb.sites.loc[sid]
        t0 = time.time()
        try:
            scfg, info = site_config(cfg, sid, site)
            year = int(site["data_year"])
            sd = resolve_demand(sid, wb.demand, year, scfg)
        except ValueError as e:
            skipped.append(f"{sid}: {e}")
            log(f"[{n}/{len(ids)}] {sid} SKIPPED: {e}")
            continue
        if sid in metered:
            raw, src = metered[sid]
            m0 = sd.monthly[sd.monthly["day_type"] == sd.monthly["day_type"].iloc[0]].set_index("month")
            level = m0["sessions_used"].reindex(range(1, 13)).to_numpy(float)
            sessions, srep = metered_sessions(site, raw, src, year, scfg, sid, level)
            sd.monthly = metered_monthly(sessions, sd.monthly, year, srep.months)
            prof_src = f"metered session data ({src})"
        else:
            prof, prof_src = arrival_profile(sid, str(site["cpo"]), wb, scfg)
            sessions, srep = synth_sessions(site, sd, prof, year, scfg, site_rng(scfg, sid))
        is_metered = sid in metered
        if len(sessions) == 0:
            skipped.append(f"{sid}: no sessions generated")
            continue
        pkey = (year, synthetic)
        if pkey not in prices_by_year:
            prices_by_year[pkey] = synthetic_prices(year, cfg) if synthetic else load_prices(cfg, year)
        prices, prep = prices_by_year[pkey]
        kw = scfg["site"]["charger_kw"]
        if kw not in reps:
            reps[kw] = build_representatives(curves, scfg)
        rep = reps[kw]
        catalog = Catalog.from_representatives(rep)

        res = run_montecarlo(sessions, year, prices, scfg, catalog, runs)
        runtime = time.time() - t0
        r = res.runs.assign(site_id=sid, cpo=str(site["cpo"]))
        all_runs.append(r)
        if acc is not None:
            acc.add(sid, str(site["cpo"]), year, prices, res.profiles_kw, res.runs["run"])
        flags.append(sd.flags.assign(site_id=sid))
        row = _site_row(sid, site, info, srep, sd, r, prof_src, cfg)
        row["session_source"] = "metered" if is_metered else "synthetic"
        row["sessions_over_capacity"] = getattr(srep, "over_capacity", 0)
        site_rows.append(row)
        log(f"[{n}/{len(ids)}] {sid}: {len(sessions):,} sessions, {runs} runs, {runtime:.0f} s | "
            f"P50 {row['energy_mwh']:,.0f} MWh, peak {row['peak_15min_kw']:,.0f} kW, "
            f"{row['full_load_hours']:,.0f} h, total {row['total_eur_mwh']:.0f} EUR/MWh")
        if "warning" in info:
            log(f"    warning: {info['warning']}")
        if not write_site_dirs:
            continue

        sdir = batch / sid
        meta = {"site_id": sid, "cpo": str(site["cpo"]),
                "sessions": f"METERED ({srep.source})" if is_metered else "SYNTHETIC from workbook",
                "workbook": str(Path(wb_path).resolve()), "synthetic_sessions": not is_metered,
                "session_source": "metered" if is_metered else "synthetic",
                "synthetic_prices": bool(prep.synthetic), "price_source": prep.source(),
                "k": rep.k_label, "n_curves": len(rep.curves), "runtime_s": round(runtime, 1),
                "arrival_profile": prof_src, **info,
                "synth": {**{k: v for k, v in vars(srep).items() if not isinstance(v, pd.DataFrame)},
                          "expected": srep.expected, "generated": srep.generated}}
        write_results(sdir, res, sessions, year, prices, scfg, catalog, rep, meta=meta)
        summary_table(res.runs).to_csv(sdir / "summary.csv")
        rep.table.to_csv(sdir / "vehicle_catalog.csv", index=False)
        sd.monthly.to_csv(sdir / "demand_resolved.csv", index=False)
        sessions_to_csv(sessions, sdir / ("sessions_metered.csv" if is_metered else "sessions_synthetic.csv"))
        text = format_summary(res, scfg, _SessionReportLike(len(sessions), year), prep, runtime)
        head = [f"Site {sid} ({site['cpo']}, {site.get('city', '')}): {info['n_chargers']} chargers, "
                f"{info['n_cabinets']} cabinets, {info['installed_kw']:.0f} kW installed (outlets {info['outlet_kw']:.0f} kW), grid cap {info['grid_cap_kw']:.0f} kW "
                f"({info['grid_cap_source']})",
                f"Sessions are METERED: {srep}" if is_metered else f"Sessions are SYNTHETIC: {srep}",
                f"Arrival profile: {prof_src}"]
        (sdir / "summary.txt").write_text("\n".join(head) + "\n" + text + "\n", encoding="utf-8")

    if not site_rows:
        raise SystemExit("No site could be run:\n" + "\n".join(skipped))
    runs_df = pd.concat(all_runs, ignore_index=True)
    runs_df.to_csv(batch / "mc_runs_all.csv", index=False)
    sites_df = pd.DataFrame(site_rows)
    sites_df.to_csv(batch / "sites_summary.csv", index=False)
    flags_df = pd.concat(flags, ignore_index=True) if flags else pd.DataFrame()
    flags_df.to_csv(batch / "demand_flags.csv", index=False)
    pf = portfolio.write(acc, cfg, batch, log) if acc is not None else None
    cpo_df = cpo_summary(runs_df, pf)
    cpo_df.to_csv(batch / "cpo_summary.csv", index=False)

    if pf is not None:
        portfolio.kpis(pf, cfg).to_csv(batch / "portfolio_kpis.csv", index=False, float_format="%.6g")
    text = batch_text(cfg, wb, sites_df, cpo_df, flags_df, skipped,
                      {y: p for (y, s), p in prices_by_year.items() if s == synthetic}, runs,
                      time.time() - t_all, pf)
    (batch / "batch_summary.txt").write_text(text + "\n", encoding="utf-8")
    log("")
    log(text)
    log(f"\nOutputs written to {batch.resolve()}")
    return batch


def _site_row(sid, site, info, srep, sd, r, prof_src, cfg) -> dict:
    row = {"site_id": sid, "cpo": str(site["cpo"]), "city": site.get("city", ""),
           "dso": site.get("dso_name", ""), "n_chargers": info["n_chargers"],
           "n_cabinets": info["n_cabinets"], "installed_kw": info["installed_kw"], "outlet_kw": info["outlet_kw"],
           "grid_cap_kw": info["grid_cap_kw"], "grid_connection_kw": info["grid_connection_kw"],
           "grid_cap_source": info["grid_cap_source"],
           "metering_points": info["metering_points"], "metering_fee_eur_a": info["metering_fee_eur_a"],
           "sessions_expected": round(srep.expected), "sessions_simulated": srep.kept,
           "sessions_lost": srep.lost, "sessions_waited": srep.waited,
           "months_gap_filled": int((sd.monthly["status"] == "gap_filled").sum()),
           "months_not_open": int((sd.monthly["status"] == "not_open").sum()),
           "months_high": int((sd.monthly["status"] == "high").sum()),
           "tariff_above_2500h_share_runs": float(r["tariff_above_threshold"].mean()),
           "arrival_profile": prof_src.split(" (")[0]}
    for c in SITE_P50:
        row[c] = _pct(r[c], 50) if c in r else np.nan
    for c in SITE_P10_90:
        row[f"{c}_p10"], row[c], row[f"{c}_p90"] = (_pct(r[c], q) for q in (10, 50, 90))
    if sourcing.enabled(cfg):
        for st in sourcing.strategy_names(cfg):
            c = f"src_{st}_eur_mwh_total"
            row[f"{c}_p10"], row[c], row[f"{c}_p90"] = (_pct(r[c], q) for q in (10, 50, 90))
            row[f"src_{st}_sold_mwh"] = _pct(r[f"src_{st}_sold_mwh"], 50)
    return row


def _strategies_in(cols) -> list[str]:
    out = []
    for c in cols:
        if c.startswith("src_") and c.endswith("_total_eur"):
            out.append(c[len("src_"):-len("_total_eur")])
    return out


def cpo_summary(runs_df: pd.DataFrame, pf: pd.DataFrame | None = None) -> pd.DataFrame:
    """Sum each run over the sites of a CPO (sites are independent samples),
    then take P10 / P50 / P90 over runs. Peaks are summed per site (not
    coincident), useful only as installed-grid-capacity indicator.
    A last row cpo = "ALL" sums over every site of the batch.
    pf: portfolio_sourcing.csv; sourcing columns are then priced per portfolio (G7)."""
    cols = [c for c in SUM_COLS if c in runs_df] + strategy_cols(runs_df.columns)
    both = pd.concat([runs_df, runs_df.assign(cpo="ALL")], ignore_index=True)
    g = both.groupby(["cpo", "run"])[cols].sum()
    if pf is not None:
        g = pd.concat({c: portfolio.override(x.droplevel("cpo").reset_index(), pf, c).set_index("run")
                       for c, x in g.groupby(level="cpo")}, names=["cpo"])[cols]
    if "levies_eur" not in g:
        g["levies_eur"] = g["levies_nocap_eur"] = 0.0
    g["n_sites"] = both.groupby(["cpo", "run"])["site_id"].nunique()
    g["eur_mwh_energy"] = g["cost_eur"] / g["energy_mwh"]
    g["eur_mwh_grid"] = g["grid_fee_eur"] / g["energy_mwh"]
    g["eur_mwh_levies"] = g["levies_eur"] / g["energy_mwh"]
    g["eur_mwh_total"] = g["total_cost_eur"] / g["energy_mwh"]
    g["eur_mwh_total_nocap"] = g["total_cost_nocap_eur"] / g["energy_unconstrained_mwh"]
    g["energy_lost_pct"] = 100 * (1 - g["energy_mwh"] / g["energy_unconstrained_mwh"])
    for st in _strategies_in(cols):
        p = f"src_{st}_"
        tot = g[p + "total_eur"]
        g[p + "eur_mwh_energy"] = g[p + "energy_eur"] / g["energy_mwh"]
        g[p + "eur_mwh_total"] = tot / g["energy_mwh"]
        # cost shares as in the client's invoice split (supplier service fee = service)
        g[p + "share_commodity_pct"] = 100 * (g[p + "energy_eur"] - g[p + "handling_eur"]) / tot
        g[p + "share_grid_pct"] = 100 * g["grid_fee_eur"] / tot
        g[p + "share_levies_pct"] = 100 * g["levies_eur"] / tot
        g[p + "share_service_pct"] = 100 * g[p + "handling_eur"] / tot
    rows = []
    order = sorted(set(g.index.get_level_values("cpo")) - {"ALL"}) + ["ALL"]
    for cpo in order:
        x = g.xs(cpo, level="cpo")
        row = {"cpo": cpo, "n_sites": int(x["n_sites"].iloc[0])}
        for c in g.columns.drop("n_sites"):
            row[f"{c}_p10"], row[c], row[f"{c}_p90"] = np.percentile(x[c], [10, 50, 90])
        rows.append(row)
    return pd.DataFrame(rows)


def strategy_lines(cfg: dict, cpo_df: pd.DataFrame) -> list[str]:
    """Total EUR/MWh per CPO and strategy (P50, P10 to P90 in brackets)."""
    strategies = _strategies_in(cpo_df.columns)
    if not strategies:
        return []
    sc = cfg["sourcing"]
    fwd = sc["forward"].get("prices_eur_mwh")
    prod = sc["forward"].get("product", "base")
    L = ["Sourcing strategies, total EUR/MWh (energy + grid fees + taxes and levies), P50 [P10 to P90];",
         "CPOs and ALL priced per portfolio:",
         *(f"  {s}: {st.get('label', s)}, hedge {'/'.join(f'{100 * x:.0f}' for x in st['hedge_ratio'])} % (Q1..Q4)"
           + (f", PPA {100 * st['ppa_share']:.0f} % ({st.get('ppa_profile', 'load')}) at {st['ppa_price_eur_mwh']:.2f} EUR/MWh"
              if st.get("ppa_share") else "")
           for s, st in sc["strategies"].items() if s in strategies),
         f"  Forward {prod} " + ("(" + " / ".join(f"{fwd[q]:.2f}" for q in ("Q1", "Q2", "Q3", "Q4")) + " EUR/MWh Q1..Q4)"
                                 if fwd else f"assumption = quarterly DA average + {sc['forward']['premium_eur_mwh']} EUR/MWh")
         + f", hedge share of {sc.get('hedge_basis', 'total_energy').replace('_', ' ')}; transaction cost "
           f"{sc.get('transaction_cost_eur_mwh', 0.0)}, supplier service fee {sc['handling_fee_eur_mwh']}, sell-back spread "
           f"{sc['sell_back_spread_eur_mwh']} EUR/MWh (assumptions); DA price factor {sc.get('da_price_factor', 1.0)}."]
    w = 14
    hedged = [s for s in strategies if any(sc["strategies"][s]["hedge_ratio"])] or strategies
    sb = hedged[0]
    L.append(f"  {'CPO':<11}" + "".join(f"{s:>{w + 10}}" for s in strategies) + f"{'  sold back MWh (' + sb + ')':>36}")
    for _, r in cpo_df.iterrows():
        cells = "".join(f"{r[f'src_{s}_eur_mwh_total']:>{w - 4}.1f} [{r[f'src_{s}_eur_mwh_total_p10']:.0f} to "
                        f"{r[f'src_{s}_eur_mwh_total_p90']:.0f}]" for s in strategies)
        L.append(f"  {r['cpo']:<11}{cells}{r[f'src_{sb}_sold_mwh']:>36,.0f}")
    return L


def batch_text(cfg, wb, sites_df, cpo_df, flags_df, skipped, prices_by_year, runs, runtime, pf=None) -> str:
    sc = cfg["sites"]
    from .levies import enabled as tl_enabled, rates_for_year
    levies_rates = {}
    if tl_enabled(cfg):
        for y in prices_by_year:
            levies_rates = rates_for_year(cfg, y)
    srcs = "; ".join(f"{y}: {p[1].source()}" for y, p in prices_by_year.items())
    synthetic_p = any(p[1].synthetic for p in prices_by_year.values())
    w = 122
    knobs = [f"{k} {sc.get(k)}" for k, d in (("grid_cap_scale", 1.0), ("demand_scale", 1.0),
                                              ("metering_fee_eur_a", None), ("metering_points", 1))
             if sc.get(k, d) != d]
    L = ["=" * w, f"Multi-site run: {len(sites_df)} sites, {runs} Monte Carlo runs each, "
                  f"runtime {runtime:.0f} s", f"Workbook: {wb.path}", f"Prices: {srcs}", "-" * w,
         "ASSUMPTIONS (change in config.yaml, section sites / grid_fees / sourcing):",
         f"  A Grid cap: workbook grid_connection_kw; if empty from the site size: cabinets = outlets / "
         + f"{sc['grid_connection']['outlets_per_cabinet']} per power class, P = cabinet power, "
         + "MIN(P; MAX(factor x P; largest cabinet)), factor by cabinets "
         + ", ".join(f">={x['min_cabinets']} {x['factor']:.2f}" for x in sc["grid_connection"]["factors"])
         + (f", SENSITIVITY factor {sc['grid_connection_factor_all']:.2f} for all sites" if sc.get("grid_connection_factor_all") is not None else "")
         + (f", SENSITIVITY load management limit {sc['dlm_fraction']:.0%} of the connection" if sc.get("dlm_fraction") is not None else "")
         + " (agreed assumption, F1). "
         f"No-cap scenario reported alongside (same fleets).",
         f"  B Arrival profile: arrival_profile sheet if a row exists for the site / CPO / CPO_DEFAULT, "
         f"else a generic HPC profile (assumption, F4).",
         f"  C Demand: month < {sc['demand']['gap_threshold']:.0%} of the site median = data gap, "
         f"filled with the mean of the nearest valid months; month without data = "
         f"{sc['demand']['missing_month']}; month > {sc['demand']['high_flag_threshold']:.0f}x median "
         f"is flagged and kept.",
         *([f"  METERED sessions (real start and plug-in time, config sites.session_data, plug-in "
            f"time clipped at {sc['session_data'].get('max_duration_min')} min) for: "
            + ", ".join(sites_df.loc[sites_df['session_source'] == 'metered', 'site_id'])
            + ". B does not apply; C: low months and replace_months rebuilt from metered days of other months (sites.session_data.fill_gaps)."]
           if (sites_df.get('session_source') == 'metered').any() else []),
         *([f"  {'Other sites: sessions are' if (sites_df.get('session_source') == 'metered').any() else 'Sessions are'} SYNTHETIC: Poisson daily counts, lognormal plug-in time (cv "
         f"{sc['duration']['cv']}, {sc['duration']['min_min']} to {sc['duration']['max_min']} min), "
         f"{sc['chargers']['choice']}, wait up to {sc['chargers']['max_wait_min']} min else lost."]
           if (sites_df.get('session_source') != 'metered').any() else []),
         (f"  Grid fees: DSO network fees, tariff below/above {cfg['grid_fees']['threshold_h']} "
          f"full-load hours chosen per run." if (cfg["grid_fees"].get("model") or "threshold_pair") == "threshold_pair"
          else f"  Grid fees: DSO network fees, fixed, capacity and energy components per grid operator "
               f"({Path(cfg['grid_fees']['tariffs_file']).name})."),
         ("  Taxes and levies: " + "; ".join(
             f"{k} {rate_text(v, cfg['taxes_levies']['threshold_kwh'])}" for k, v in levies_rates.items())
          + " (per metering point and year); VAT excluded."
          if levies_rates else "  Taxes and levies: NOT included (taxes_levies.enabled = false)."),
         f"  Energy: procurement {cfg['procurement']['mode']}, PPA {cfg['procurement']['share_ppa']:.0%} "
         f"(workbook if given). Arrival SOC and vehicle mix: agreed assumptions (F2, F3).",
         ]
    if sc.get("exclude_cpos"):
        L.append(f"  Excluded CPOs: {', '.join(sc['exclude_cpos'])}")
    if knobs:
        L.append(f"  SENSITIVITY settings: {', '.join(knobs)}")
    L.append("-" * w)
    if synthetic_p:
        L.insert(4, "PRICES ARE SYNTHETIC: cost figures are NOT an estimate of real cost.")
    cols = [("site_id", "Site", "{}", 11), ("cpo", "CPO", "{}", 11), ("n_chargers", "Chg", "{:d}", 4),
            ("grid_cap_kw", "Cap kW", "{:,.0f}", 8), ("sessions_simulated", "Sessions", "{:,}", 9),
            ("energy_mwh", "MWh", "{:,.0f}", 7), ("peak_15min_kw", "Peak kW", "{:,.0f}", 8),
            ("full_load_hours", "FLH h", "{:,.0f}", 7), ("avg_cost_eur_mwh", "Energy", "{:.0f}", 7),
            ("grid_fee_eur", "Grid kEUR", "{:,.1f}", 10), ("levies_eur", "Levy kEUR", "{:,.1f}", 10),
            ("total_cost_eur", "Total kEUR", "{:,.1f}", 11),
            ("total_eur_mwh", "EUR/MWh", "{:.0f}", 8), ("total_eur_mwh_nocap", "NoCap", "{:.0f}", 7)]
    L.append("Per site, P50 over runs. Energy = energy cost EUR/MWh (procurement mode, no supplier service fee); "
             "EUR/MWh = total (energy, grid fees, taxes and levies); NoCap = total EUR/MWh without load management:")
    L.append("".join(f"{h:>{wd}}" if i > 1 else f"{h:<{wd}}" for i, (_, h, _, wd) in enumerate(cols)))
    for _, r in sites_df.iterrows():
        cells = []
        for i, (c, _, fmt, wd) in enumerate(cols):
            v = r[c]
            if c in ("grid_fee_eur", "levies_eur", "total_cost_eur"):
                v = v / 1000
            s = fmt.format(int(v) if fmt in ("{:d}", "{:,}") else v)
            cells.append(f"{s:<{wd}}" if i <= 1 else f"{s:>{wd}}")
        L.append("".join(cells))
    L += ["-" * w, "Per CPO, sum over its sites, P10 / P50 / P90 over runs (ALL = every site of the batch):"]
    for _, r in cpo_df.iterrows():
        L.append(f"  {r['cpo']:<11} {r['n_sites']} sites | energy {r['energy_mwh']:,.0f} MWh | "
                 f"energy cost {r['cost_eur'] / 1e3:,.0f} kEUR ({r['eur_mwh_energy']:.0f} EUR/MWh) | "
                 f"grid fees {r['grid_fee_eur'] / 1e3:,.0f} kEUR ({r['eur_mwh_grid']:.0f} EUR/MWh) | "
                 f"taxes+levies {r['levies_eur'] / 1e3:,.0f} kEUR ({r['eur_mwh_levies']:.0f} EUR/MWh) | "
                 f"total {r['eur_mwh_total_p10']:.0f} / {r['eur_mwh_total']:.0f} / "
                 f"{r['eur_mwh_total_p90']:.0f} EUR/MWh (no cap {r['eur_mwh_total_nocap']:.0f})")
    if sourcing.enabled(cfg):
        L += ["-" * w] + strategy_lines(cfg, cpo_df)
        if pf is not None:
            L += ["-" * w] + portfolio.lines(pf, cfg)
    if len(flags_df):
        L += ["-" * w, "Demand months changed or flagged (demand_flags.csv):"]
        for sid, g in flags_df.groupby("site_id", sort=False):
            met = g["sessions_metered"] if "sessions_metered" in g else pd.Series(np.nan, index=g.index)
            src = g["filled_from"] if "filled_from" in g else pd.Series("", index=g.index)
            parts = [f"{m:02d} {st}" + (f" ({'metered ' if pd.notna(sm) else ''}{sm if pd.notna(sm) else si:.1f} -> {su:.1f}/day"
                                        + (f", days of {fr}" if isinstance(fr, str) and fr else "") + ")"
                                        if st in ("gap_filled", "replaced") else "")
                     for m, st, si, su, sm, fr in zip(g["month"], g["status"], g["sessions_in"], g["sessions_used"], met, src)]
            L.append(f"  {sid}: " + ", ".join(parts))
    if wb.issues:
        L += ["-" * w, f"Input issues ({len(wb.issues)}, see input_issues.txt)"]
    if skipped:
        L += ["-" * w, "Skipped sites:"] + [f"  {s}" for s in skipped]
    L.append("=" * w)
    return "\n".join(L)
