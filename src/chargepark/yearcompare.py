"""Year comparison: the simulated load of a site batch priced in two price years.

Sourcing workbook v2.1, model change G8 (2026 block): no re-simulation. Every Monte
Carlo profile (mc_profiles_15min.parquet of each site) is priced
  base year     on its own dates,
  compare year  shifted by year_compare.shift_days (364 = same weekday, last Sundays of
                March and October stay the DST days),
both on the same calendar window (year_compare.window, end inclusive), so the two years
differ only by prices, network fees, taxes and levies, and the sourcing price inputs.
Run i is the same simulated year in both price years.

Per site, year and run (window energy E, window peak P, f = days of year / days of window):
  grid fees     gridfees.grid_fee(E x f, P) / f: capacity price x P pro rata of the window,
                energy price x E, metering pro rata; tariff pair on the annualised
                full-load hours E x f / P
  levies        levies.levies(E x f) / f: the 1 GWh threshold pro rata of the window
  energy        sourcing.evaluate on the window, per site and per portfolio (G7: each
                CPO, ALL, ALL excl. the robustness sites); Q4 hedge volume on Oct-Nov only
Tariffs: base year from the site's config snapshot (site workbook), compare year per DSO
from year_compare.grid_fees_file. Levy rates from taxes_levies.rates per year. Sourcing:
config sourcing, with year_compare.sourcing merged in for the compare year.

Output results/years/<id>/:
  entities.csv           entity (site, CPO, ALL, ALL excl.) x year x strategy: mean over
                         runs of energy, commodity, supplier service fee, grid fees (capacity
                         part), taxes and levies, total, EUR/MWh, P10 / P50 / P90 of total EUR/MWh
  portfolio_kpis.csv     portfolio.kpis per year (energy only, delta vs day-ahead, bands, O2-O7)
  portfolio_quarters.csv portfolio x year x strategy x quarter, mean over runs
  monthly.csv            entity x year x month: MWh and day-ahead commodity EUR/MWh (mean over runs)
  prices_monthly.csv     year x month: day-ahead base and peak average
  prices_quarters.csv    year x quarter: day-ahead base and peak average in the window, forward price
  runs.csv               site x year x run (energy, peak, grid fees, levies, day-ahead energy cost)
  summary.txt, run_meta.json
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from . import gridfees, levies, portfolio, sourcing
from .config import deep_merge
from .io import align_to_grid, read_price_series, SeriesReport

FILES = ("entities.csv", "portfolio_kpis.csv", "portfolio_quarters.csv", "monthly.csv",
         "prices_monthly.csv", "prices_quarters.csv", "runs.csv", "summary.txt", "run_meta.json")


# --------------------------------------------------------------------------- inputs
def window(cfg: dict, year: int) -> pd.DatetimeIndex:
    """15-min grid of the comparison window in `year` (end day inclusive)."""
    w = cfg["year_compare"]["window"]
    a = pd.Timestamp(f"{year}-{w['start']}")
    b = pd.Timestamp(f"{year}-{w['end']}") + pd.Timedelta(days=1)
    return pd.date_range(a, b, freq="15min", inclusive="left")


def year_factor(idx: pd.DatetimeIndex) -> float:
    """Days of the calendar year / days of the window (pro rata of annual fees)."""
    y = idx[0].year
    return (pd.Timestamp(y + 1, 1, 1) - pd.Timestamp(y, 1, 1)).days / (len(idx) / 96)


def year_cfg(cfg: dict, year: int) -> dict:
    """Config of a price year: the compare year merges year_compare.sourcing into sourcing;
    ppa_price_eur_mwh there replaces the price of every PPA strategy."""
    yc = cfg["year_compare"]
    if year != int(yc["compare_year"]):
        return cfg
    over = dict(yc.get("sourcing") or {})
    ppa = over.pop("ppa_price_eur_mwh", None)
    sc = deep_merge(cfg["sourcing"], over)
    if ppa is not None:
        for st in sc["strategies"].values():
            if float(st.get("ppa_share", 0.0)) > 0:
                st["ppa_price_eur_mwh"] = float(ppa)
    return {**cfg, "sourcing": sc}


def load_prices(cfg: dict, idx: pd.DatetimeIndex) -> pd.DataFrame:
    """DA prices (EUR/MWh) on the window grid; prices.da.path with {year}."""
    spec = dict(cfg["prices"]["da"])
    spec["path"] = str(spec["path"]).format(year=idx[0].year)
    if not Path(spec["path"]).exists():
        raise FileNotFoundError(f"DA price file not found: {spec['path']} (scripts/fetch_energy_charts.py)")
    s, n = read_price_series(spec, cfg["site"]["local_timezone"])
    rep = SeriesReport(product="da", path=spec["path"], timestamps_tz=spec["timestamps_tz"], n_read=n)
    da = align_to_grid(s, idx[0].year, cfg["prices"]["max_fill_steps"], rep, cfg["site"]["local_timezone"],
                       grid=idx)
    return pd.DataFrame({"da": da})


def tariffs(cfg: dict, site_cfg: dict, dso: str, year: int) -> dict:
    """grid_fees config of a site in a price year."""
    gf = dict(site_cfg["grid_fees"])
    if year != int(cfg["year_compare"]["compare_year"]):
        return gf
    if gridfees.model(gf) == "components":      # tariffs file rows per year
        gf.update({k: v for k, v in gridfees.component_tariff(gf, dso, year).items() if k != "tariff_source"})
        return gf
    t = pd.read_csv(cfg["year_compare"]["grid_fees_file"]).set_index("dso_name")
    if dso not in t.index:
        raise ValueError(f"{cfg['year_compare']['grid_fees_file']}: no tariffs for DSO {dso!r}")
    for k in gridfees.TARIFF_KEYS:
        col = k.replace("_below_", "_below_2500h_").replace("_above_", "_above_2500h_")
        gf[k] = float(t.loc[dso, col])
    return gf


def window_profiles(prof: pd.DataFrame, idx: pd.DatetimeIndex, shift_days: int) -> np.ndarray:
    """(runs, window quarter hours) kW: the base-year profile moved by shift_days, cut to idx."""
    t = pd.DatetimeIndex(pd.to_datetime(prof["timestamp"])) + pd.Timedelta(days=shift_days)
    pos = t.get_indexer(idx)
    if (pos < 0).any():
        raise ValueError(f"profiles do not cover the window {idx[0]} to {idx[-1]} "
                         f"(shift {shift_days} days)")
    runs = [c for c in prof.columns if c.startswith("run_")]
    return prof[runs].to_numpy(np.float64).T[:, pos]


# --------------------------------------------------------------------------- pricing
def site_year(prof_w: np.ndarray, prices: pd.DataFrame, cfg_y: dict, site_cfg: dict, gf: dict,
              year: int) -> pd.DataFrame:
    """One row per run: window energy, peak, grid fees, levies, src_* of every strategy."""
    f = year_factor(prices.index)
    e_mwh = prof_w.sum(axis=1) / 4 / 1000
    peak = prof_w.max(axis=1)
    lev_cfg = {**cfg_y, "taxes_levies": {**cfg_y["taxes_levies"],
                                         "threshold_kwh": site_cfg["taxes_levies"]["threshold_kwh"],
                                         "metering_points": site_cfg["taxes_levies"].get("metering_points", 1)}}
    rows = []
    comp = gridfees.model(gf) == "components"
    for i, (e, p) in enumerate(zip(e_mwh, peak)):
        # monthly peaks of the window months x f: after the division by f below they count once each
        mp = gridfees.monthly_peaks(prof_w[i], prices.index) * f if comp else None
        g = gridfees.grid_fee(e * 1000 * f, float(p), gf, mp, gf.get("contract_kw"))
        row = {"energy_mwh": e, "peak_15min_kw": float(p), "full_load_hours": g["full_load_hours"],
               "tariff_above_threshold": g["tariff_above_threshold"]}
        row.update({k: g[k] / f for k in ("grid_fee_capacity_eur", "grid_fee_energy_eur",
                                          "grid_fee_metering_eur", "grid_fee_eur")})
        row.update({k: v / f for k, v in levies.levies(e * 1000 * f, lev_cfg, year).items()})
        rows.append(row)
    out = pd.DataFrame(rows)
    out.insert(0, "run", np.arange(len(out)))
    out = pd.concat([out, sourcing.evaluate(prof_w, prices, cfg_y)], axis=1)
    return sourcing.add_totals(out, cfg_y)


def monthly(prof_w: np.ndarray, prices: pd.DataFrame) -> pd.DataFrame:
    """Per month, mean over runs: MWh and day-ahead commodity EUR/MWh (load-weighted DA)."""
    m = prices.index.month.to_numpy()
    e = prof_w.mean(axis=0) / 4 / 1000
    da = prices["da"].to_numpy()
    rows = []
    for k in np.unique(m):
        sel = m == k
        mwh = e[sel].sum()
        rows.append({"month": int(k), "energy_mwh": mwh,
                     "da_eur_mwh": (e[sel] * da[sel]).sum() / mwh if mwh > 0 else np.nan})
    return pd.DataFrame(rows)


def _entity_rows(name: str, kind: str, cpo: str, year: int, g: pd.DataFrame, cfg_y: dict) -> list[dict]:
    """g: one row per run (sites summed). One row per strategy, means over runs."""
    sc = cfg_y["sourcing"]
    e = g["energy_mwh"]
    rows = []
    for s in sourcing.strategy_names(cfg_y):
        p = f"src_{s}_"
        tot = g[p + "energy_eur"] + g["grid_fee_eur"] + g["levies_eur"]
        per = tot / e.where(e > 0)
        rows.append({
            "entity": name, "kind": kind, "cpo": cpo, "year": year, "strategy": s,
            "label": sc["strategies"][s].get("label", s), "runs": len(g),
            "energy_mwh": e.mean(), "peak_15min_kw": g["peak_15min_kw"].mean(),
            "commodity_eur": (g[p + "energy_eur"] - g[p + "handling_eur"]).mean(),
            "service_fee_eur": g[p + "handling_eur"].mean(),
            "energy_eur": g[p + "energy_eur"].mean(),
            "grid_fee_eur": g["grid_fee_eur"].mean(), "grid_fee_capacity_eur": g["grid_fee_capacity_eur"].mean(),
            "levies_eur": g["levies_eur"].mean(), "total_eur": tot.mean(),
            "eur_mwh": tot.mean() / e.mean(),
            "eur_mwh_p10": float(np.nanpercentile(per, 10)), "eur_mwh_p50": float(np.nanpercentile(per, 50)),
            "eur_mwh_p90": float(np.nanpercentile(per, 90)),
            "band_low_eur": (g[p + "band_low_eur"] + g["grid_fee_eur"] + g["levies_eur"]).mean(),
            "band_high_eur": (g[p + "band_high_eur"] + g["grid_fee_eur"] + g["levies_eur"]).mean()})
    return rows


# --------------------------------------------------------------------------- run
def run_years(cfg: dict, batch_dir: str | Path, out_root: str | Path | None = None, log=print) -> Path:
    yc = cfg["year_compare"]
    batch = Path(batch_dir)
    years = [int(yc["base_year"]), int(yc["compare_year"])]
    shift = {years[0]: 0, years[1]: int(yc["shift_days"])}
    runs_all = pd.read_csv(batch / "mc_runs_all.csv", usecols=["site_id", "cpo"]).drop_duplicates()
    info = pd.read_csv(batch / "sites_summary.csv").set_index("site_id")
    sites = [s for s in runs_all["site_id"] if (batch / s / "mc_profiles_15min.parquet").exists()]
    missing = sorted(set(runs_all["site_id"]) - set(sites))
    if missing:
        raise SystemExit(f"{batch}: no mc_profiles_15min.parquet for {', '.join(missing)}; rerun "
                         f"`python -m chargepark sites` to rebuild the per-site run files")
    cpo_of = dict(zip(runs_all["site_id"], runs_all["cpo"]))

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = Path(out_root or Path(cfg["output"]["dir"]) / "years") / f"{stamp}-{batch.name[-8:]}"
    out.mkdir(parents=True, exist_ok=True)
    log(f"Year comparison {years[0]} vs {years[1]} on batch {batch.name} -> {out}")

    idx = {y: window(cfg, y) for y in years}
    prices = {y: load_prices(cfg, idx[y]) for y in years}
    cfg_y = {y: year_cfg(cfg, y) for y in years}
    for y in years:
        levies.rates_for_year(cfg, y)
    site_runs, month_rows, ent_rows = [], [], []
    acc = {y: portfolio.Accumulator(cfg_y[y]) for y in years}
    for n, sid in enumerate(sites, 1):
        scfg = yaml.safe_load((batch / sid / "config_snapshot.yaml").read_text(encoding="utf-8"))
        prof = pd.read_parquet(batch / sid / "mc_profiles_15min.parquet")
        for y in years:
            pw = window_profiles(prof, idx[y], shift[y])
            gf = tariffs(cfg, scfg, str(info.loc[sid, "dso"]), y)
            r = site_year(pw, prices[y], cfg_y[y], scfg, gf, y)
            r.insert(0, "year", y)
            r.insert(0, "cpo", cpo_of[sid])
            r.insert(0, "site_id", sid)
            site_runs.append(r)
            acc[y].add(sid, cpo_of[sid], y, prices[y], pw.astype(np.float32), r["run"])
            month_rows.append(monthly(pw, prices[y]).assign(entity=sid, year=y))
        log(f"  [{n}/{len(sites)}] {sid}")
    runs = pd.concat(site_runs, ignore_index=True)

    # portfolios: sourcing priced once per portfolio (G7); grid fees and levies summed per site
    kpis, quarters = [], []
    for y in years:
        pf, q = acc[y].evaluate(cfg_y[y], log)
        kpis.append(portfolio.kpis(pf, cfg_y[y]).assign(year=y))
        qm = q.groupby(["portfolio", "strategy", "quarter"], sort=False).mean(numeric_only=True).reset_index()
        quarters.append(qm.drop(columns=["run"]).assign(year=y))
        ry = runs[runs["year"] == y]
        for sid, g in ry.groupby("site_id", sort=False):
            ent_rows += _entity_rows(sid, "site", cpo_of[sid], y, g.reset_index(drop=True), cfg_y[y])
        num = [c for c in ry.columns if c not in ("site_id", "cpo", "year", "run", "tariff_above_threshold",
                                                  "full_load_hours")]
        for name, members in acc[y].sites.items():
            g = ry[ry["site_id"].isin(members)].groupby("run")[num].sum().reset_index()
            g = portfolio.override(g, pf, name)
            kind = "portfolio" if name.startswith("ALL") else "cpo"
            ent_rows += _entity_rows(name, kind, name if kind == "cpo" else "", y, g, cfg_y[y])
            prof_sum = acc[y].sum[name]
            month_rows.append(monthly(prof_sum, prices[y]).assign(entity=name, year=y))

    ent = pd.DataFrame(ent_rows)
    ent.to_csv(out / "entities.csv", index=False, float_format="%.6g")
    pd.concat(kpis, ignore_index=True).to_csv(out / "portfolio_kpis.csv", index=False, float_format="%.6g")
    pd.concat(quarters, ignore_index=True).to_csv(out / "portfolio_quarters.csv", index=False, float_format="%.6g")
    pd.concat(month_rows, ignore_index=True).to_csv(out / "monthly.csv", index=False, float_format="%.6g")
    pm = []
    for y in years:
        p = prices[y]
        pk = sourcing.peak_mask(p.index, cfg["sourcing"])
        for m, g in p.groupby(p.index.month):
            sel = pk[p.index.month == m]
            pm.append({"year": y, "month": int(m), "da_base_eur_mwh": g["da"].mean(),
                       "da_peak_eur_mwh": g["da"][sel].mean(), "hours": len(g) / 4})
    pd.DataFrame(pm).to_csv(out / "prices_monthly.csv", index=False, float_format="%.6g")
    pq = []
    for y in years:
        p, sc = prices[y], cfg_y[y]["sourcing"]
        q = p.index.quarter.to_numpy() - 1
        pk = sourcing.peak_mask(p.index, sc)
        fwd = sourcing.forward_prices(p["da"].to_numpy(), q, sc, pk)
        for i in range(4):
            sel = q == i
            pq.append({"year": y, "quarter": sourcing.QUARTERS[i], "da_base_eur_mwh": p["da"][sel].mean(),
                       "da_peak_eur_mwh": p["da"][sel & pk].mean(), "peak_hours": (sel & pk).sum() / 4,
                       "forward_eur_mwh": fwd[i]})
    pd.DataFrame(pq).to_csv(out / "prices_quarters.csv", index=False, float_format="%.6g")
    cols = ["site_id", "cpo", "year", "run", "energy_mwh", "peak_15min_kw", "full_load_hours",
            "grid_fee_capacity_eur", "grid_fee_energy_eur", "grid_fee_metering_eur", "grid_fee_eur", "levies_eur",
            *[c for c in runs.columns if c.startswith("levy_")],
            *[f"src_{s}_{k}" for s in sourcing.strategy_names(cfg) for k in ("energy_eur", "handling_eur")]]
    runs[cols].to_csv(out / "runs.csv", index=False, float_format="%.6g")
    meta = {"batch_dir": str(batch.resolve()), "batch_id": batch.name, "years": years,
            "shift_days": shift[years[1]], "window": yc["window"], "runs": int(runs["run"].nunique()),
            "sites": sites, "grid_fees_file": yc["grid_fees_file"],
            "price_files": {y: str(cfg["prices"]["da"]["path"]).format(year=y) for y in years},
            "levy_rates": {y: levies.rates_for_year(cfg, y) for y in years},
            "sourcing_compare_year": yc.get("sourcing")}
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    text = summary_text(ent, pd.concat(kpis, ignore_index=True), years, cfg, batch.name)
    (out / "summary.txt").write_text(text + "\n", encoding="utf-8")
    log(text)
    log(f"\nOutputs written to {out.resolve()}")
    return out


def summary_text(ent: pd.DataFrame, kpis: pd.DataFrame, years: list[int], cfg: dict, batch: str) -> str:
    w = cfg["year_compare"]["window"]
    bs = cfg["sourcing"]["baseline"]
    L = [f"Year comparison {years[0]} vs {years[1]}, window {w['start']} to {w['end']} in both years, "
         f"batch {batch}",
         f"Same simulated load (profiles shifted {cfg['year_compare']['shift_days']} days), prices, grid fees,",
         "taxes and levies and sourcing inputs of each year. EUR/MWh = mean total cost / mean energy over the runs.",
         "", f"Day-ahead only ({bs}), EUR/MWh: commodity | supplier service fee | grid fees | taxes and levies | total"]
    b = ent[ent["strategy"] == bs]
    order = list(b[b["kind"] == "portfolio"]["entity"].unique()) + list(b[b["kind"] == "cpo"]["entity"].unique()) \
        + list(b[b["kind"] == "site"]["entity"].unique())
    for name in order:
        parts = []
        for y in years:
            r = b[(b["entity"] == name) & (b["year"] == y)].iloc[0]
            e = r["energy_mwh"]
            parts.append(f"{y}: {r['commodity_eur'] / e:6.1f} {r['service_fee_eur'] / e:4.1f} "
                         f"{r['grid_fee_eur'] / e:6.1f} {r['levies_eur'] / e:5.1f} = {r['eur_mwh']:6.1f}")
        d = (b[(b["entity"] == name) & (b["year"] == years[1])]["eur_mwh"].iloc[0]
             - b[(b["entity"] == name) & (b["year"] == years[0])]["eur_mwh"].iloc[0])
        L.append(f"  {name:<24}{parts[0]} | {parts[1]} | {d:+6.1f}")
    L += ["", "Sourcing per portfolio, energy only, delta vs day-ahead only (EUR/MWh of load):"]
    for name in [n for n in ("ALL", portfolio.robustness_label(cfg)) if n in set(kpis["portfolio"])]:
        g = kpis[kpis["portfolio"] == name]
        L.append(f"  {name}")
        for s in sourcing.strategy_names(cfg)[1:]:
            vals = [g[(g["year"] == y) & (g["strategy"] == s)].iloc[0] for y in years]
            L.append(f"    {vals[0]['label']:<40}" + "  ".join(
                f"{y}: {v['delta_eur_mwh']:+6.2f} ({v['band_low_eur_mwh']:+.2f}..{v['band_high_eur_mwh']:+.2f})"
                for y, v in zip(years, vals)))
    return "\n".join(L)
