"""Run the Monte Carlo model for every site of a site workbook.

Output: <output.dir>/sites/<batch_id>/
  batch_summary.txt       assumptions, input issues, site and CPO tables
  sites_summary.csv       one row per site: inputs used + P10/P50/P90 KPIs
  cpo_summary.csv         per CPO: per-run sums over its sites, then P10/P50/P90
  mc_runs_all.csv         every Monte Carlo run of every site
  demand_flags.csv        months that were gap-filled, not open or flagged high
  input_issues.txt        workbook validation messages
  <site_id>/              a normal run directory (plots: python -m chargepark.plots
                          --run <site dir>) plus demand_resolved.csv and
                          sessions_synthetic.csv (input format, re-runnable)
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd

from .curves import load_curves
from .io import load_prices, synthetic_prices
from .montecarlo import run_montecarlo
from .report import format_summary, summary_table
from .representatives import build_representatives
from .results import new_run_dir, write_results
from .sites import (arrival_profile, load_workbook, resolve_demand, sessions_to_csv, site_config,
                    site_rng, synth_sessions)
from .vehicles import Catalog

SUM_COLS = ["energy_mwh", "energy_unconstrained_mwh", "cost_eur", "grid_fee_eur",
            "grid_fee_capacity_eur", "grid_fee_energy_eur", "total_cost_eur",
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


def run_sites(cfg: dict, workbook=None, cpos=None, site_ids=None, runs=None, out_root=None,
              synthetic=False, log=print) -> Path:
    t_all = time.time()
    wb_path = workbook or cfg["sites"]["workbook"]
    wb = load_workbook(wb_path)
    ids = wb.cpo_sites(cpos, site_ids)
    if not ids:
        raise SystemExit(f"No sites match cpo={cpos} site={site_ids} in {wb_path}")
    runs = int(runs or cfg["montecarlo"]["runs"])
    cfg = {**cfg, "montecarlo": {**cfg["montecarlo"], "runs": runs}}
    root = Path(out_root or cfg["output"]["dir"]) / cfg["sites"]["output_subdir"]
    batch = new_run_dir(root, cfg, {"workbook": str(Path(wb_path).resolve()), "sites": ids,
                                    "synthetic_prices": synthetic})
    log(f"Workbook {wb_path}: {len(wb.sites)} sites, running {len(ids)} -> {batch}")
    (batch / "input_issues.txt").write_text("\n".join(wb.issues) + "\n", encoding="utf-8")
    for msg in wb.issues:
        log(f"  input: {msg}")

    curves = load_curves(cfg)
    reps, prices_by_year = {}, {}
    all_runs, site_rows, flags, skipped = [], [], [], []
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
        prof, prof_src = arrival_profile(sid, str(site["cpo"]), wb, scfg)
        sessions, srep = synth_sessions(site, sd, prof, year, scfg, site_rng(scfg, sid))
        if len(sessions) == 0:
            skipped.append(f"{sid}: no sessions generated")
            continue
        if year not in prices_by_year:
            prices_by_year[year] = synthetic_prices(year, cfg) if synthetic else load_prices(cfg, year)
        prices, prep = prices_by_year[year]
        kw = scfg["site"]["charger_kw"]
        if kw not in reps:
            reps[kw] = build_representatives(curves, scfg)
        rep = reps[kw]
        catalog = Catalog.from_representatives(rep)

        res = run_montecarlo(sessions, year, prices, scfg, catalog, runs)
        runtime = time.time() - t0
        sdir = batch / sid
        meta = {"site_id": sid, "cpo": str(site["cpo"]), "sessions": "SYNTHETIC from workbook",
                "workbook": str(Path(wb_path).resolve()), "synthetic_sessions": True,
                "synthetic_prices": bool(prep.synthetic), "price_source": prep.source(),
                "k": rep.k_label, "n_curves": len(rep.curves), "runtime_s": round(runtime, 1),
                "arrival_profile": prof_src, **info, "synth": vars(srep)}
        write_results(sdir, res, sessions, year, prices, scfg, catalog, rep, meta=meta)
        summary_table(res.runs).to_csv(sdir / "summary.csv")
        rep.table.to_csv(sdir / "vehicle_catalog.csv", index=False)
        sd.monthly.to_csv(sdir / "demand_resolved.csv", index=False)
        sessions_to_csv(sessions, sdir / "sessions_synthetic.csv")
        text = format_summary(res, scfg, _SessionReportLike(len(sessions), year), prep, runtime)
        head = [f"Site {sid} ({site['cpo']}, {site.get('city', '')}): {info['n_chargers']} chargers, "
                f"{info['installed_kw']:.0f} kW installed, grid cap {info['grid_cap_kw']:.0f} kW "
                f"({info['grid_cap_source']})",
                f"Sessions are SYNTHETIC: {srep}", f"Arrival profile: {prof_src}"]
        (sdir / "summary.txt").write_text("\n".join(head) + "\n" + text + "\n", encoding="utf-8")

        r = res.runs.assign(site_id=sid, cpo=str(site["cpo"]))
        all_runs.append(r)
        f = sd.flags.assign(site_id=sid)
        flags.append(f)
        row = {"site_id": sid, "cpo": str(site["cpo"]), "city": site.get("city", ""),
               "dso": site.get("dso_name", ""), "n_chargers": info["n_chargers"],
               "installed_kw": info["installed_kw"], "grid_cap_kw": info["grid_cap_kw"],
               "grid_cap_source": info["grid_cap_source"],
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
        site_rows.append(row)
        log(f"[{n}/{len(ids)}] {sid}: {len(sessions):,} sessions, {runs} runs, {runtime:.0f} s | "
            f"P50 {row['energy_mwh']:,.0f} MWh, peak {row['peak_15min_kw']:,.0f} kW, "
            f"{row['full_load_hours']:,.0f} h, total {row['total_eur_mwh']:.0f} EUR/MWh")
        if "warning" in info:
            log(f"    warning: {info['warning']}")

    if not site_rows:
        raise SystemExit("No site could be run:\n" + "\n".join(skipped))
    runs_df = pd.concat(all_runs, ignore_index=True)
    runs_df.to_csv(batch / "mc_runs_all.csv", index=False)
    sites_df = pd.DataFrame(site_rows)
    sites_df.to_csv(batch / "sites_summary.csv", index=False)
    flags_df = pd.concat(flags, ignore_index=True) if flags else pd.DataFrame()
    flags_df.to_csv(batch / "demand_flags.csv", index=False)
    cpo_df = cpo_summary(runs_df)
    cpo_df.to_csv(batch / "cpo_summary.csv", index=False)

    text = batch_text(cfg, wb, sites_df, cpo_df, flags_df, skipped, prices_by_year, runs,
                      time.time() - t_all)
    (batch / "batch_summary.txt").write_text(text + "\n", encoding="utf-8")
    log("")
    log(text)
    log(f"\nOutputs written to {batch.resolve()}")
    return batch


def cpo_summary(runs_df: pd.DataFrame) -> pd.DataFrame:
    """Sum each run over the sites of a CPO (sites are independent samples),
    then take P10 / P50 / P90 over runs. Peaks are summed per site (not
    coincident), useful only as installed-grid-capacity indicator."""
    cols = [c for c in SUM_COLS if c in runs_df]
    g = runs_df.groupby(["cpo", "run"])[cols].sum()
    if "levies_eur" not in g:
        g["levies_eur"] = g["levies_nocap_eur"] = 0.0
    g["n_sites"] = runs_df.groupby(["cpo", "run"])["site_id"].nunique()
    g["eur_mwh_energy"] = g["cost_eur"] / g["energy_mwh"]
    g["eur_mwh_grid"] = g["grid_fee_eur"] / g["energy_mwh"]
    g["eur_mwh_levies"] = g["levies_eur"] / g["energy_mwh"]
    g["eur_mwh_total"] = g["total_cost_eur"] / g["energy_mwh"]
    g["eur_mwh_total_nocap"] = g["total_cost_nocap_eur"] / g["energy_unconstrained_mwh"]
    rows = []
    for cpo, x in g.groupby(level="cpo"):
        row = {"cpo": cpo, "n_sites": int(x["n_sites"].iloc[0])}
        for c in g.columns.drop("n_sites"):
            row[f"{c}_p10"], row[c], row[f"{c}_p90"] = np.percentile(x[c], [10, 50, 90])
        rows.append(row)
    return pd.DataFrame(rows)


def batch_text(cfg, wb, sites_df, cpo_df, flags_df, skipped, prices_by_year, runs, runtime) -> str:
    sc = cfg["sites"]
    from .levies import enabled as tl_enabled, rates_for_year
    levies_rates = {}
    if tl_enabled(cfg):
        for y in prices_by_year:
            levies_rates = rates_for_year(cfg, y)
    srcs = "; ".join(f"{y}: {p[1].source()}" for y, p in prices_by_year.items())
    synthetic_p = any(p[1].synthetic for p in prices_by_year.values())
    w = 122
    L = ["=" * w, f"Multi-site run: {len(sites_df)} sites, {runs} Monte Carlo runs each, "
                  f"runtime {runtime:.0f} s", f"Workbook: {wb.path}", f"Prices: {srcs}", "-" * w,
         "ASSUMPTIONS (change in config.yaml, section sites / grid_fees):",
         f"  A Grid cap: workbook grid_connection_kw; if empty "
         f"{sc['grid_cap_fraction_of_installed']:.0%} of installed DC kW (PLACEHOLDER). "
         f"No-cap scenario reported alongside (same fleets).",
         f"  B Arrival profile: arrival_profile sheet if a row exists for the site / CPO / CPO_DEFAULT, "
         f"else a generic HPC profile (PLACEHOLDER).",
         f"  C Demand: month < {sc['demand']['gap_threshold']:.0%} of the site median = data gap, "
         f"filled with the mean of the nearest valid months; month without data = "
         f"{sc['demand']['missing_month']}; month > {sc['demand']['high_flag_threshold']:.0f}x median "
         f"is flagged and kept.",
         f"  Sessions are SYNTHETIC: Poisson daily counts, lognormal plug-in time (cv "
         f"{sc['duration']['cv']}, {sc['duration']['min_min']} to {sc['duration']['max_min']} min), "
         f"{sc['chargers']['choice']}, wait up to {sc['chargers']['max_wait_min']} min else lost.",
         f"  Grid fees: DSO network fees, tariff below/above {cfg['grid_fees']['threshold_h']} "
         f"full-load hours chosen per run.",
         ("  Taxes and levies: " + ", ".join(
             f"{k} {v if not isinstance(v, dict) else str(v['up_to']) + '/' + str(v['above'])}"
             for k, v in levies_rates.items()) + f" ct/kWh (up to / above "
             f"{cfg['taxes_levies']['threshold_kwh'] / 1e6:g} GWh per site and year); VAT excluded."
          if levies_rates else "  Taxes and levies: NOT included (taxes_levies.enabled = false)."),
         f"  Energy: procurement {cfg['procurement']['mode']}, PPA share and price from the workbook "
         f"if given, else config (PLACEHOLDER). Arrival SOC and vehicle mix: PLACEHOLDERS.",
         "-" * w]
    if synthetic_p:
        L.insert(4, "PRICES ARE SYNTHETIC: cost figures are NOT an estimate of real cost.")
    cols = [("site_id", "Site", "{}", 11), ("cpo", "CPO", "{}", 11), ("n_chargers", "Chg", "{:d}", 4),
            ("grid_cap_kw", "Cap kW", "{:,.0f}", 8), ("sessions_simulated", "Sessions", "{:,}", 9),
            ("energy_mwh", "MWh", "{:,.0f}", 7), ("peak_15min_kw", "Peak kW", "{:,.0f}", 8),
            ("full_load_hours", "FLH h", "{:,.0f}", 7), ("avg_cost_eur_mwh", "Energy", "{:.0f}", 7),
            ("grid_fee_eur", "Grid kEUR", "{:,.1f}", 10), ("levies_eur", "Levy kEUR", "{:,.1f}", 10),
            ("total_cost_eur", "Total kEUR", "{:,.1f}", 11),
            ("total_eur_mwh", "EUR/MWh", "{:.0f}", 8), ("total_eur_mwh_nocap", "NoCap", "{:.0f}", 7)]
    L.append("Per site, P50 over runs. Energy = energy cost EUR/MWh; EUR/MWh = total (energy, grid "
             "fees, taxes and levies); NoCap = total EUR/MWh without load management:")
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
    L += ["-" * w, "Per CPO, sum over its sites, P10 / P50 / P90 over runs:"]
    for _, r in cpo_df.iterrows():
        L.append(f"  {r['cpo']:<11} {r['n_sites']} sites | energy {r['energy_mwh']:,.0f} MWh | "
                 f"energy cost {r['cost_eur'] / 1e3:,.0f} kEUR ({r['eur_mwh_energy']:.0f} EUR/MWh) | "
                 f"grid fees {r['grid_fee_eur'] / 1e3:,.0f} kEUR ({r['eur_mwh_grid']:.0f} EUR/MWh) | "
                 f"taxes+levies {r['levies_eur'] / 1e3:,.0f} kEUR ({r['eur_mwh_levies']:.0f} EUR/MWh) | "
                 f"total {r['eur_mwh_total_p10']:.0f} / {r['eur_mwh_total']:.0f} / "
                 f"{r['eur_mwh_total_p90']:.0f} EUR/MWh (no cap {r['eur_mwh_total_nocap']:.0f})")
    if len(flags_df):
        L += ["-" * w, "Demand months changed or flagged (demand_flags.csv):"]
        for sid, g in flags_df.groupby("site_id", sort=False):
            parts = [f"{m:02d} {st}" + (f" ({si:.1f} -> {su:.1f}/day)" if st == "gap_filled" else "")
                     for m, st, si, su in zip(g["month"], g["status"], g["sessions_in"], g["sessions_used"])]
            L.append(f"  {sid}: " + ", ".join(parts))
    if wb.issues:
        L += ["-" * w, f"Input issues ({len(wb.issues)}, see input_issues.txt)"]
    if skipped:
        L += ["-" * w, "Skipped sites:"] + [f"  {s}" for s in skipped]
    L.append("=" * w)
    return "\n".join(L)
