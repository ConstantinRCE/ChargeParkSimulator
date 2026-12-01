"""Interactive HTML dashboard (one self-contained file, no internet needed).

  python -m chargepark dashboard
      [--batch results/sites/<id>]           site batch with per-site run dirs (default: latest)
      [--sensitivity results/sensitivity/<id>]  (default: latest; optional)
      [--out file.html]                      (default: <batch>/dashboard.html)

Tabs per selected site (or CPO / all sites):
  Summary: plain-language result, headline tiles, cost split, drivers (site)
    or cost per site (CPO / portfolio).
  Step by step: one site's typical year from Charging Radar demand to
    sessions, energy per session (with a real example session), load
    management, the 15-min profile and the annual cost (cost_path()).
  Site detail: the one-pager content (inputs with placeholder flags, average
    weekday, monthly energy, cost breakdown, grid fee calculation).
  Sourcing: baseline (spot) and every hedge strategy.
  Sensitivity: one-at-a-time tornado, scenario x strategy matrix, cost split
    vs. the client's actual split.
  Method and assumptions: placeholder list F1..F11 and reading notes.
Every chart and KPI has a "How is this calculated?" panel built from the
embedded numbers.

Data: all tabs but Sensitivity come from the site batch (its runs, e.g. 50 per site);
Sensitivity from the sensitivity run (base case and scenarios share its run
count, e.g. 30, so deltas are like for like). Reads only result files, never
re-runs the model.

Which run is shown: a site uses the batch's reference run (the same run as
the slides and the per-site files); a CPO or the portfolio sums every run over
its sites and uses the run whose spot total per MWh is closest to the P50. The
same run is used for every strategy, so components add up and grid fees and
levies are identical across strategies. P10 / P90 are over runs.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

TEMPLATE = Path(__file__).with_name("dashboard_template.html")
GUIDED_TEMPLATE = Path(__file__).with_name("dashboard_guided.html")
SUM = ["energy_mwh", "energy_unconstrained_mwh", "grid_fee_eur", "grid_fee_capacity_eur",
       "grid_fee_energy_eur", "grid_fee_metering_eur", "levies_eur", "peak_15min_kw"]
SRC = ["energy_eur", "handling_eur", "hedge_eur", "ppa_eur", "spot_eur", "sold_eur", "total_eur",
       "hedge_mwh", "ppa_mwh", "spot_mwh", "sold_mwh", "sold_neg_price_mwh"]
HOLIDAYS_2025 = ["2025-01-01", "2025-04-18", "2025-04-21", "2025-05-01", "2025-05-29", "2025-06-09",
                 "2025-10-03", "2025-12-24", "2025-12-25", "2025-12-26", "2025-12-31"]


def latest(root: Path, marker: str) -> Path:
    dirs = sorted(p for p in root.iterdir() if p.is_dir() and (p / marker).exists()) if root.exists() else []
    if not dirs:
        raise SystemExit(f"no run with {marker} in {root}")
    return dirs[-1]


def latest_batch(root: Path) -> Path:
    """Latest site batch that has per-site run dirs and strategy columns."""
    for p in sorted((q for q in root.iterdir() if (q / "mc_runs_all.csv").exists()), reverse=True):
        head = pd.read_csv(p / "mc_runs_all.csv", nrows=1)
        sid = head["site_id"].iloc[0]
        if any(c.startswith("src_") for c in head.columns) and (p / sid / "qh.parquet").exists():
            return p
    raise SystemExit(f"no site batch with per-site run dirs and sourcing strategies in {root}")


# --------------------------------------------------------------------------- results per entity
def _entity(runs: pd.DataFrame, strategies: list[str], run: int | None = None) -> dict:
    """runs: one row per Monte Carlo run (already summed over sites).
    run: run number to show (sites: reference run); None = median by spot."""
    runs = runs.reset_index(drop=True)
    e = runs["energy_mwh"].where(runs["energy_mwh"] > 0)
    if run is not None and (runs["run"] == run).any():
        i = int(np.flatnonzero(runs["run"].to_numpy() == run)[0])
    else:
        tot0 = (runs[f"src_{strategies[0]}_total_eur"] / e).to_numpy()
        i = int(np.nanargmin(np.abs(tot0 - np.nanpercentile(tot0, 50))))
    r = runs.iloc[i]
    em = r["energy_mwh"]
    out = {}
    for s in strategies:
        tot = runs[f"src_{s}_total_eur"] / e
        p10, p90 = np.nanpercentile(tot, [10, 90])
        g = lambda c: float(r[f"src_{s}_{c}"])
        out[s] = {
            "p10": p10, "p50": g("total_eur") / em, "p90": p90,
            "commodity": (g("energy_eur") - g("handling_eur")) / em,
            "service": g("handling_eur") / em, "grid": r["grid_fee_eur"] / em, "levies": r["levies_eur"] / em,
            "total_keur": g("total_eur") / 1e3, "hedge_mwh": g("hedge_mwh"), "ppa_mwh": g("ppa_mwh"),
            "spot_mwh": g("spot_mwh"), "sold_mwh": g("sold_mwh"), "sold_neg_mwh": g("sold_neg_price_mwh"),
            "sold_keur": g("sold_eur") / 1e3, "hedge_keur": g("hedge_eur") / 1e3, "ppa_keur": g("ppa_eur") / 1e3,
            "spot_keur": g("spot_eur") / 1e3,
            "commodity_keur": (g("energy_eur") - g("handling_eur")) / 1e3, "service_keur": g("handling_eur") / 1e3,
        }
    res = {
        "run": int(r["run"]), "energy_mwh": em, "energy_free_mwh": r["energy_unconstrained_mwh"],
        "lost_pct": 100 * (1 - em / r["energy_unconstrained_mwh"]) if r["energy_unconstrained_mwh"] > 0 else 0,
        "peak_kw": r["peak_15min_kw"], "flh": em * 1000 / r["peak_15min_kw"] if r["peak_15min_kw"] > 0 else 0,
        "grid_cap": r["grid_fee_capacity_eur"] / em, "grid_energy": r["grid_fee_energy_eur"] / em,
        "grid_meter": r["grid_fee_metering_eur"] / em,
        "grid_cap_keur": r["grid_fee_capacity_eur"] / 1e3, "grid_energy_keur": r["grid_fee_energy_eur"] / 1e3,
        "grid_meter_keur": r["grid_fee_metering_eur"] / 1e3, "levies_keur": r["levies_eur"] / 1e3,
        "strategies": out,
        # baseline EUR/MWh of every simulated year (run order), for the distribution strip
        "dist": (runs[f"src_{strategies[0]}_total_eur"] / e).tolist(),
    }
    if "tariff_above_threshold" in runs:
        res["above_share"] = float(runs["tariff_above_threshold"].astype(float).mean())
        res["above"] = bool(r["tariff_above_threshold"])
    if "mean_session_kwh" in runs:
        res["kwh_session"] = float(r["mean_session_kwh"])
    if "sessions_curtailed_pct" in runs:
        res["curtailed_pct"] = float(r["sessions_curtailed_pct"])
    return res


def _results(runs: pd.DataFrame, strategies, ref_runs: dict | None = None) -> dict:
    cols = [c for c in SUM if c in runs] + [f"src_{s}_{m}" for s in strategies for m in SRC]
    res = {}
    for sid, g in runs.groupby("site_id", sort=False):
        res[sid] = _entity(g, strategies, (ref_runs or {}).get(sid))
    for cpo, g in runs.groupby("cpo", sort=True):
        res[f"CPO:{cpo}"] = _entity(g.groupby("run")[cols].sum().reset_index(), strategies)
    res["ALL"] = _entity(runs.groupby("run")[cols].sum().reset_index(), strategies)
    return res


# --------------------------------------------------------------------------- site details (slides)
def _beta_q(a, b, qs, n=400_000):
    return np.quantile(np.random.default_rng(0).beta(a, b, n), qs)


def _q(x, qs=(0.1, 0.5, 0.9)) -> list[float]:
    return [float(v) for v in np.quantile(np.asarray(x, float), qs)] if len(x) else [np.nan] * len(qs)


def cost_path(sdir: Path, target_soc: float, cap_kw: float, dem: pd.DataFrame) -> dict:
    """Intermediate results of the reference run for the step-by-step tab (sessions -> energy -> load -> cost)."""
    ses = pd.read_parquet(sdir / "sessions.parquet")
    st = pd.to_datetime(ses["start"])
    n_days = max(int(st.dt.normalize().nunique()), 1)
    reached = ses["soc_end"] >= target_soc - 1e-3
    lm = pd.read_parquet(sdir / "load_1min.parquet", columns=["load_kw", "load_uncapped_kw", "n_active_sessions", "cap_binding"])
    qh = pd.read_parquet(sdir / "qh.parquet", columns=["timestamp", "energy_kwh"])
    prof = (qh.groupby(qh["timestamp"].dt.hour * 4 + qh["timestamp"].dt.minute // 15)["energy_kwh"].mean() * 4)
    out = {
        "month_dur": dem.set_index("month")["duration_used"].reindex(range(1, 13)).round(1).tolist(),
        "arr_hour": np.bincount(st.dt.hour, minlength=24).tolist(), "n_days_active": n_days,
        "dur_q": _q(ses["duration_min"]), "batt_q": _q(ses["battery_kwh"]), "soc_in_q": _q(ses["soc_arrival"]),
        "kwh_q": _q(ses["energy_kwh"]), "reached_pct": 100 * float(reached.mean()),
        "left_early_pct": 100 * float((~reached).mean()), "curtailed_pct": 100 * float(ses["curtailed"].mean()),
        "n_vehicles_used": int(ses["representative_curve_id"].nunique()),
        "cap_minutes": int(lm["cap_binding"].sum()), "peak1_capped": float(lm["load_kw"].max()),
        "peak1_free": float(lm["load_uncapped_kw"].max()), "max_active": int(lm["n_active_sessions"].max()),
        "cap_kw": float(cap_kw), "avg_day_kw": prof.reindex(range(96), fill_value=0).round(1).tolist(),
    }
    # one real session from the traced example days: energy close to the median, plugged in >= 15 min,
    ex_path = sdir / "session_power_examples.parquet"
    if ex_path.exists():
        tr = pd.read_parquet(ex_path)
        cand = ses[ses["session_id"].isin(tr["session_id"].unique()) & (ses["duration_min"] >= 15)]
        full = cand[cand["soc_end"] >= target_soc - 1e-3]          # prefer one that shows the curve tapering to the target
        cand = full if len(full) else cand
        if len(cand):
            row = cand.iloc[int((cand["energy_kwh"] - ses["energy_kwh"].median()).abs().to_numpy().argmin())]
            t = tr[tr["session_id"] == row["session_id"]].sort_values("timestamp")
            cat = pd.read_parquet(sdir / "catalog_curves.parquet", columns=["rep_index", "name"]).set_index("rep_index")["name"]
            out["example"] = {
                "vehicle": str(cat.get(int(row["rep_index"]), row["representative_curve_id"])),
                "battery_kwh": float(row["battery_kwh"]), "charger_kw": float(row["charger_kw"]),
                "start": pd.Timestamp(row["start"]).strftime("%d %b %Y %H:%M"), "duration_min": int(row["duration_min"]),
                "soc_in": float(row["soc_arrival"]), "soc_out": float(row["soc_end"]),
                "energy_kwh": float(row["energy_kwh"]), "curtailed": bool(row["curtailed"]),
                "reached": bool(row["soc_end"] >= target_soc - 1e-3),
                "kw": t["power_kw"].round(1).tolist(), "req_kw": t["requested_kw"].round(1).tolist(),
                "soc": t["soc"].round(3).tolist(),
            }
    return out


def _data_window(wb_demand: pd.DataFrame, sid: str, year: int) -> str:
    """Demand period of a site: the CR months named in the workbook notes ("CR month YYYY-MM",
    sites using the last 12 months), else the modelled year."""
    notes = wb_demand.loc[wb_demand["site_id"] == sid, "notes"] if "notes" in wb_demand else pd.Series(dtype=str)
    ms = pd.PeriodIndex(notes.astype(str).str.extract(r"CR month (\d{4}-\d{2})")[0].dropna(), freq="M")
    if len(ms) == 0:
        return f"{year} Charging Radar data"
    return f"{ms.min().strftime('%b %Y')} to {ms.max().strftime('%b %Y')} Charging Radar data, priced as {year}"


def site_details(sdir: Path, wb_sites: pd.DataFrame, wb_demand: pd.DataFrame, issues: list[str]) -> dict:
    meta = json.loads((sdir / "run_meta.json").read_text(encoding="utf-8"))
    cfg = yaml.safe_load((sdir / "config_snapshot.yaml").read_text(encoding="utf-8"))
    sid = meta["site_id"]
    qh = pd.read_parquet(sdir / "qh.parquet", columns=["timestamp", "energy_kwh", "da_price"])
    ses = pd.read_parquet(sdir / "sessions.parquet", columns=["start", "energy_kwh", "duration_min"])
    dem = pd.read_csv(sdir / "demand_resolved.csv").sort_values("month")
    cc = pd.read_parquet(sdir / "catalog_curves.parquet")
    year = int(meta["year"])
    days_m = np.array([pd.Period(f"{year}-{m:02d}").days_in_month for m in range(1, 13)])

    # average weekday: weekday, no holiday, daily energy closest to the mean (as the slides)
    ts = qh["timestamp"]
    daily = qh.groupby(ts.dt.normalize())["energy_kwh"].sum()
    hol = pd.to_datetime(HOLIDAYS_2025) if year == 2025 else pd.DatetimeIndex([])
    wd = daily[(daily.index.dayofweek < 5) & ~daily.index.isin(hol) & (daily > 0)]
    day = (wd - wd.mean()).abs().idxmin() if len(wd) else daily.idxmax()
    d = qh[ts.dt.normalize() == day]
    n_day = int((pd.to_datetime(ses["start"]).dt.normalize() == day).sum())
    month_mwh = qh.groupby(ts.dt.month)["energy_kwh"].sum().reindex(range(1, 13), fill_value=0) / 1000
    month_price = (qh.assign(c=qh.energy_kwh * qh.da_price).groupby(ts.dt.month)["c"].sum()
                   / qh.groupby(ts.dt.month)["energy_kwh"].sum()).reindex(range(1, 13))

    open_m = (dem["status"] != "not_open").to_numpy()
    su = dem["sessions_used"].to_numpy(float)
    sess_open_day = (su * days_m)[open_m].sum() / max(days_m[open_m].sum(), 1)
    # utilization over the open months, from the simulated sessions (same rule for metered and
    # synthetic sites): plug-in time / (chargers x time open), and sessions per charger and day
    open_days = max(int(days_m[open_m].sum()), 1)
    n_cp = int(meta["n_chargers"])
    util_model = float(ses["duration_min"].sum()) / (n_cp * open_days * 1440) * 100
    sess_cp_day = len(ses) / (n_cp * open_days)
    dur = (su * days_m * dem["duration_used"].fillna(0).to_numpy()).sum() / max((su * days_m).sum(), 1)
    w = wb_demand[wb_demand["site_id"] == sid].copy()
    w["period"] = pd.to_numeric(w["period"], errors="coerce")
    w = w.dropna(subset=["period"]).set_index("period")
    valid = [int(m) for m, s in zip(dem["month"], dem["status"]) if s in ("ok", "high") and m in w.index]
    util = float(np.average(w.loc[valid, "utilization_pct"], weights=days_m[np.array(valid) - 1])) if valid else None
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    notes = []
    metered = meta.get("session_source") == "metered"
    for st, lab in (("not_open", "not open"), ("gap_filled", "data gap, filled"), ("high", "high, kept"),
                    ("replaced", "replaced (user decision)")):
        g = dem[dem["status"] == st]
        if metered and "filled_from" in dem and st in ("gap_filled", "replaced"):
            for src, gg in g.groupby("filled_from", sort=False):
                notes.append(f"{', '.join(months[m - 1] for m in gg['month'])}: {lab} with metered days of {src}")
        elif len(g):
            notes.append(f"{', '.join(months[m - 1] for m in g['month'])}: {lab}")
    if not metered and any(i.startswith(sid + ":") and "utilization" in i for i in issues):
        notes.append("Charging Radar utilization does not match sessions x duration")
    ckw = cfg["site"]["charger_kw"]
    soc_cols = [c for c in cc.columns if c.startswith("soc_")]
    peaks = np.minimum(cc[soc_cols].max(axis=1), ckw)
    beta = cfg["vehicles"]["arrival_soc_beta"]
    q10, q90 = _beta_q(beta["a"], beta["b"], [0.1, 0.9])
    gf = cfg["grid_fees"]
    w0 = wb_sites.loc[sid]
    rates = cfg["taxes_levies"]["rates"]
    lev_year = rates.get(year, rates.get(str(year), {}))
    return {
        "site_name": str(w0.get("site_name", "")), "postcode": str(w0.get("postcode", "")).zfill(5),
        "voltage": str(w0.get("voltage_level", "")), "grid_fee_source": str(w0.get("grid_fee_source", "")),
        "grid_cap_kw": meta["grid_cap_kw"], "cap_placeholder": "PLACEHOLDER" in meta["grid_cap_source"],
        "arrival_profile": meta["arrival_profile"].split(" (")[0],
        "arrival_placeholder": "PLACEHOLDER" in meta["arrival_profile"],
        "metering_fee": gf.get("metering_fee_eur_a") or 0.0,
        "tariff": [gf["lp_below_eur_per_kw_a"], gf["ap_below_ct_per_kwh"], gf["lp_above_eur_per_kw_a"],
                   gf["ap_above_ct_per_kwh"]], "threshold_h": gf["threshold_h"],
        "sess_open_day": sess_open_day, "n_open": int(open_m.sum()), "dur_min": dur, "util_pct": util,
        "demand_notes": notes, "n_curves": int(meta.get("n_curves", len(cc))), "pmin": float(peaks.min()),
        "pmax": float(peaks.max()), "soc_p10": q10, "soc_p90": q90, "soc_target": cfg["vehicles"]["target_soc"],
        "efficiency": cfg["site"]["charger_efficiency"], "lm_mode": cfg["site"]["lm_mode"],
        "util_model_pct": util_model, "sess_cp_day": sess_cp_day,
        "year": year, "metered": metered, "session_file": meta["synth"].get("source", "") if metered else "",
        "sessions_over_capacity": int(meta["synth"].get("over_capacity", 0)),
        "sessions_clipped": int(meta["synth"].get("clipped_long", 0)),
        "sessions": int(meta["n_sessions"]), "sessions_lost": int(meta["synth"]["lost"]),
        "sessions_waited": int(meta["synth"]["waited"]),
        "day": day.strftime("%Y-%m-%d"), "day_sessions": n_day,
        "day_kw": (d["energy_kwh"] * 4).round(1).tolist(), "day_price": d["da_price"].round(1).tolist(),
        "month_mwh": month_mwh.round(2).tolist(), "month_price": month_price.round(1).tolist(),
        "month_status": dem.set_index("month")["status"].reindex(range(1, 13)).fillna("ok").tolist(),
        "month_sessions": dem.set_index("month")["sessions_used"].reindex(range(1, 13)).round(2).tolist(),
        "month_sessions_in": dem.set_index("month")["sessions_in"].reindex(range(1, 13)).round(2).tolist(),
        "month_sessions_metered": (dem.set_index("month")["sessions_metered"].reindex(range(1, 13)).round(2).tolist()
                                   if "sessions_metered" in dem else None),
        "month_filled_from": (dem.set_index("month")["filled_from"].reindex(range(1, 13)).fillna("").tolist()
                              if "filled_from" in dem else None),
        "levy_rates": dict(lev_year), "levy_threshold_kwh": cfg["taxes_levies"]["threshold_kwh"],
        "data_window": f"{year} metered sessions" if metered else _data_window(wb_demand, sid, year),
        "path": cost_path(sdir, cfg["vehicles"]["target_soc"], meta["grid_cap_kw"], dem),
    }


def _assumptions(snapshot: Path) -> dict:
    """Model settings quoted in the assumptions register (from a site's config snapshot, so they match the run)."""
    c = yaml.safe_load(snapshot.read_text(encoding="utf-8"))
    sc, v, st = c["sites"], c["vehicles"], c["site"]
    beta = v["arrival_soc_beta"]
    return {
        "soc_q": _beta_q(beta["a"], beta["b"], [0.1, 0.5, 0.9]).tolist(), "soc_beta": [beta["a"], beta["b"]],
        "target_soc": v["target_soc"], "charger_eff": st["charger_efficiency"], "vehicle_eff": v["vehicle_efficiency"],
        "lm_mode": st["lm_mode"], "derating": bool(v.get("temperature_derating", {}).get("enabled", False)),
        "dur": sc["duration"], "metered_max_min": (sc.get("session_data") or {}).get("max_duration_min"),
        "max_wait_min": sc["chargers"]["max_wait_min"], "charger_choice": sc["chargers"]["choice"],
        "gap_threshold": sc["demand"]["gap_threshold"], "high_threshold": sc["demand"]["high_flag_threshold"],
        "metering_points": sc.get("metering_points", 1), "weights_csv": c["representatives"].get("weights_csv"),
        "levy_threshold_kwh": c["taxes_levies"]["threshold_kwh"], "seed": sc.get("seed"),
    }


def _price_meta(qh_path: Path, src: dict) -> dict:
    """Plain (time-weighted) day-ahead averages and the forward price per quarter, as sourcing.py uses them."""
    from .sourcing import forward_prices
    qh = pd.read_parquet(qh_path, columns=["timestamp", "da_price"])
    da, q = qh["da_price"].to_numpy(float), qh["timestamp"].dt.quarter.to_numpy() - 1
    return {"da_avg": float(da.mean()), "da_q": [float(da[q == i].mean()) for i in range(4)],
            "forward_q": forward_prices(da, q, src).tolist()}


def site_quarters(sdir: Path) -> pd.DataFrame:
    """Per run x strategy x quarter sourcing breakdown of one site. Read from
    sourcing_quarters.csv; batches written before that file existed are priced
    again from the saved 15-min profiles with the same sourcing.quarterly()
    (profiles are stored at 0.1 kW, so totals agree to about 1e-5)."""
    f = sdir / "sourcing_quarters.csv"
    if f.exists():
        return pd.read_csv(f)
    from .sourcing import quarterly
    cfg = yaml.safe_load((sdir / "config_snapshot.yaml").read_text(encoding="utf-8"))
    prof = pd.read_parquet(sdir / "mc_profiles_15min.parquet")
    qh = pd.read_parquet(sdir / "qh.parquet", columns=["timestamp", "da_price"])
    prices = pd.DataFrame({"da": qh["da_price"].to_numpy(float)}, index=pd.DatetimeIndex(qh["timestamp"]))
    cols = [c for c in prof.columns if c.startswith("run_")]
    return quarterly(prof[cols].to_numpy(float).T, prices, cfg, [int(c[4:]) for c in cols])


def _add_quarters(main: dict, qs: dict[str, pd.DataFrame], sites: pd.DataFrame) -> None:
    """main[entity]["quarters"][strategy][metric] = 4 values, for the run that entity shows
    (site: reference run; CPO / portfolio: its median run, summed over its sites)."""
    from .sourcing import QMETRICS
    sums = list(QMETRICS) + ["expected_mwh"]
    first = ["hedge_ratio", "forward_eur_mwh"]

    def pack(df):
        out = {}
        for s, g in df.groupby("strategy", sort=False):
            g = g.groupby("quarter").agg({**{k: "sum" for k in sums}, **{k: "first" for k in first}}).sort_index()
            out[s] = {k: g[k].tolist() for k in sums + first}
        return out

    for sid, q in qs.items():
        main[sid]["quarters"] = pack(q[q["run"] == main[sid]["run"]])
    groups = {f"CPO:{c}": g["site_id"].tolist() for c, g in sites.groupby("cpo")}
    groups["ALL"] = sites["site_id"].tolist()
    for key, ids in groups.items():
        run = main[key]["run"]
        main[key]["quarters"] = pack(pd.concat([qs[i][qs[i]["run"] == run] for i in ids]))


# --------------------------------------------------------------------------- collect
def _round(x):
    if isinstance(x, dict):
        return {k: _round(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_round(v) for v in x]
    if isinstance(x, np.bool_):
        return bool(x)
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else round(float(x), 3)
    if isinstance(x, np.integer):
        return int(x)
    return x


def collect(batch_dir: Path, sens_dir: Path | None, cfg: dict) -> dict:
    from .sensitivity import CLIENT_SHARES, get_path
    from .sites import load_workbook
    src = cfg["sourcing"]
    bs = src["baseline"]
    strategies = [bs] + [s for s in src["strategies"] if s != bs]

    runs = pd.read_csv(batch_dir / "mc_runs_all.csv")
    sites = pd.read_csv(batch_dir / "sites_summary.csv")
    issues = (batch_dir / "input_issues.txt").read_text(encoding="utf-8").splitlines() \
        if (batch_dir / "input_issues.txt").exists() else []
    wb_path = cfg["sites"]["workbook"]
    first = batch_dir / sites["site_id"].iloc[0] / "run_meta.json"
    if first.exists():
        wb_path = json.loads(first.read_text(encoding="utf-8")).get("workbook", wb_path)
    wb = load_workbook(wb_path)
    wb_demand = pd.read_excel(wb_path, sheet_name="demand", engine="calamine")
    ref_runs, details = {}, {}
    for sid in sites["site_id"]:
        sdir = batch_dir / sid
        ref_runs[sid] = json.loads((sdir / "run_meta.json").read_text(encoding="utf-8"))["reference_run"]
        details[sid] = site_details(sdir, wb.sites, wb_demand, issues)
    main = _results(runs, strategies, ref_runs)
    _add_quarters(main, {sid: site_quarters(batch_dir / sid) for sid in sites["site_id"]}, sites)

    ent = [{"id": "ALL", "label": f"All sites ({len(sites)})", "kind": "all"}]
    for cpo, g in sites.groupby("cpo", sort=True):
        ent.append({"id": f"CPO:{cpo}", "label": f"{cpo}, all {len(g)} sites", "kind": "cpo", "cpo": cpo})
    for _, r in sites.sort_values(["cpo", "site_id"]).iterrows():
        w = wb.sites.loc[r["site_id"]]
        ent.append({
            "id": r["site_id"], "kind": "site", "cpo": r["cpo"],
            "label": f"{r['site_id']}  {w.get('street', '')}, {r['city']}",
            "street": str(w.get("street", "")), "city": str(r["city"]), "dso": str(r["dso"]),
            "mix": str(w.get("charger_mix", "")), "n_chargers": int(r["n_chargers"]),
            "installed_kw": r["installed_kw"], "grid_cap_kw": r["grid_cap_kw"],
            "cap_source": str(r["grid_cap_source"]),
        })
    for e in ent:
        if e["kind"] != "site":
            m = sites if e["kind"] == "all" else sites[sites["cpo"] == e["cpo"]]
            e.update({"n_sites": len(m), "n_chargers": int(m["n_chargers"].sum()),
                      "installed_kw": float(m["installed_kw"].sum()), "grid_cap_kw": float(m["grid_cap_kw"].sum()),
                      "members": m.sort_values("site_id")["site_id"].tolist()})

    sens = None
    if sens_dir is not None:
        sv = pd.read_csv(sens_dir / "sensitivity.csv")
        sc_rows = sv.drop_duplicates("scenario")[["scenario", "parameter", "label", "value"]]
        res, info = {}, {}
        for _, sc in sc_rows.iterrows():
            bdir = sens_dir / "batches" / sc["scenario"].replace("=", "_")
            sr = pd.read_csv(bdir / "mc_runs_all.csv")
            sr = sr[sr["site_id"].isin(sites["site_id"])]
            res[sc["scenario"]] = _results(sr, strategies)
            ss = pd.read_csv(bdir / "sites_summary.csv")
            info[sc["scenario"]] = {r["site_id"]: {"grid_cap_kw": r["grid_cap_kw"],
                                                   "sessions": r["sessions_simulated"]} for _, r in ss.iterrows()}
        params = {p["name"]: p for p in cfg["sensitivity"]["parameters"]}
        sens = {
            "source_dir": sens_dir.name,
            "runs": int(pd.read_csv(sens_dir / "batches" / "base" / "mc_runs_all.csv")["run"].nunique()),
            "scenarios": [{"id": r["scenario"], "param": r["parameter"], "label": r["label"],
                           "value": None if r["parameter"] == "base" else r["value"]} for _, r in sc_rows.iterrows()],
            "base_values": {k: get_path(cfg, v["path"]) for k, v in params.items()},
            "results": res, "info": info,
        }

    meta = {
        "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "batch_dir": batch_dir.name,
        "runs": int(runs["run"].nunique()), "baseline": bs,
        "strategies": [{"id": s, "hedge": src["strategies"][s]["hedge_ratio"],
                        "ppa": src["strategies"][s].get("ppa_share", 0.0),
                        "ppa_price": src["strategies"][s].get("ppa_price_eur_mwh")} for s in strategies],
        "forward": src["forward"], "handling_fee": src["handling_fee_eur_mwh"],
        "sell_back_spread": src["sell_back_spread_eur_mwh"],
        "grid_cap_fraction": cfg["sites"]["grid_cap_fraction_of_installed"],
        "assump": _assumptions(batch_dir / sites["site_id"].iloc[0] / "config_snapshot.yaml"),
        **_price_meta(batch_dir / sites["site_id"].iloc[0] / "qh.parquet", src),
        "client_shares": CLIENT_SHARES,
    }
    return _round({"meta": meta, "entities": ent, "main": main, "details": details, "sens": sens})


def build_dashboard(cfg: dict, batch_dir: str | Path | None = None, sens_dir: str | Path | None = None,
                    out: str | Path | None = None) -> Path:
    root = Path(cfg["output"]["dir"])
    batch_dir = Path(batch_dir) if batch_dir else latest_batch(root / cfg["sites"]["output_subdir"])
    if sens_dir is None:
        try:
            sens_dir = latest(root / cfg["sensitivity"]["output_subdir"], "sensitivity.csv")
        except SystemExit:
            sens_dir = None
    data = collect(batch_dir, Path(sens_dir) if sens_dir else None, cfg)
    html = TEMPLATE.read_text(encoding="utf-8").replace(
        "/*__DATA__*/null", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
    out = Path(out) if out else batch_dir / "dashboard.html"
    out.write_text(html, encoding="utf-8")
    # guided view (mockup, branch dashboard-guided): same data, links to dashboard.html as analyst view
    guided = GUIDED_TEMPLATE.read_text(encoding="utf-8").replace(
        "/*__DATA__*/null", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
    (out.parent / "dashboard_guided.html").write_text(guided, encoding="utf-8")
    return out
