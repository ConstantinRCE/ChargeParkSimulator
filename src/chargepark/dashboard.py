"""Interactive HTML dashboard (one self-contained file, no internet needed).

  python -m chargepark dashboard
      [--batch results/sites/<id>]           site batch with per-site run dirs (default: latest)
      [--sensitivity results/sensitivity/<id>]  (default: latest; optional)
      [--out file.html]                      (default: <batch>/dashboard.html)

A guided view for a site, an operator or the portfolio: 1 choose, 2 inputs,
3 results, 4 sensitivity and hedging (dashboard_template.html; see docs/model.md). Every card has a
"How is this calculated?" panel built from the embedded numbers.

Data: everything but step 4 comes from the site batch (its runs, e.g. 50 per site);
step 4 from the sensitivity run (base case and scenarios share its run
count, e.g. 30, so deltas are like for like). Reads only result files, never
re-runs the model.

Which run is shown: a site uses the batch's reference run (the same run as
the slides and the per-site files; chosen by the same rule); a CPO or the portfolio sums every run over
its sites and uses the run whose spot total per MWh is closest to the P50. The
same run is used for every strategy, so components add up and grid fees and
levies are identical across strategies. P10 / P90 are over runs.
"""

from __future__ import annotations

import copy

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

TEMPLATE = Path(__file__).with_name("dashboard_template.html")
SUM = ["energy_mwh", "energy_unconstrained_mwh", "grid_fee_eur", "grid_fee_capacity_eur",
       "grid_fee_energy_eur", "grid_fee_metering_eur", "levies_eur", "peak_15min_kw"]
SRC = ["energy_eur", "handling_eur", "hedge_eur", "ppa_eur", "spot_eur", "sold_eur", "total_eur",
       "hedge_mwh", "ppa_mwh", "spot_mwh", "sold_mwh", "sold_neg_price_mwh"]   # basic metrics per strategy


def holidays(cfg: dict, year: int) -> list[str]:
    """Public holidays of the project's country in a year (config country.holidays), as dates."""
    h = ((cfg.get("country") or {}).get("holidays") or {})
    return [str(d) for d in (h.get(year) or h.get(str(year)) or [])]


def country(cfg: dict) -> dict:
    """Country wording and register overrides for the dashboard (config country), with labels
    of the taxes and levies; defaults are neutral."""
    c = {k: v for k, v in (cfg.get("country") or {}).items() if k != "holidays"}
    c.setdefault("name", "")
    c["levy_labels"] = (cfg.get("taxes_levies") or {}).get("labels") or {}
    c["grid_fee_model"] = (cfg.get("grid_fees") or {}).get("model") or "threshold_pair"
    return c


def latest(root: Path, marker: str) -> Path:
    dirs = sorted(p for p in root.iterdir() if p.is_dir() and (p / marker).exists()) if root.exists() else []
    if not dirs:
        raise SystemExit(f"no run with {marker} in {root}")
    return dirs[-1]


def latest_batch(root: Path) -> Path:
    """Latest site batch that has per-site run dirs and strategy columns."""
    if not root.exists():
        raise SystemExit(f"no site batch in {root}: run `sites` first (a --quick batch is in quick/sites/, "
                         f"pass it with --batch)")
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
            "spot_mwh": g("spot_mwh"), "sold_mwh": g("sold_mwh"),
            "commodity_keur": (g("energy_eur") - g("handling_eur")) / 1e3, "service_keur": g("handling_eur") / 1e3,
        }
        if f"src_{s}_band_low_eur" in r:    # price ranges, hedge shares (sourcing workbook Run_KPIs)
            vol = g("hedge_mwh") + g("ppa_mwh")
            out[s].update({
                "band_lo": (g("total_eur") + g("band_low_eur") - g("energy_eur")) / em,
                "band_hi": (g("total_eur") + g("band_high_eur") - g("energy_eur")) / em,
                "peak_mwh": g("peak_load_mwh"),
                "hedge_peak_pct": 100 * g("hedge_mwh") / g("peak_load_mwh") if g("peak_load_mwh") > 0 else 0.0,
                "hedge_total_pct": 100 * g("hedge_mwh") / em, "ppa_pct": 100 * g("ppa_mwh") / em,
                "sold_pct": 100 * g("sold_mwh") / vol if vol > 0 else 0.0,
                "sold_neg_mwh": g("sold_neg_price_mwh"), "ppa_neg_mwh": g("ppa_neg_mwh"),
                "o": {c[len(f"src_{s}_"):-len("_eur")]: float(r[c]) / em for c in r.index
                      if c.startswith(f"src_{s}_o") and c.endswith("_eur")},
            })
    res = {
        "run": int(r["run"]), "energy_mwh": em, "energy_free_mwh": r["energy_unconstrained_mwh"],
        "lost_pct": 100 * (1 - em / r["energy_unconstrained_mwh"]) if r["energy_unconstrained_mwh"] > 0 else 0,
        "peak_kw": r["peak_15min_kw"], "flh": em * 1000 / r["peak_15min_kw"] if r["peak_15min_kw"] > 0 else 0,
        "grid_cap_keur": r["grid_fee_capacity_eur"] / 1e3, "grid_energy_keur": r["grid_fee_energy_eur"] / 1e3,
        "grid_meter_keur": r["grid_fee_metering_eur"] / 1e3, "levies_keur": r["levies_eur"] / 1e3,
        "strategies": out,
    }
    return res


def _results(runs: pd.DataFrame, strategies, ref_runs: dict | None = None,
             pf: pd.DataFrame | None = None) -> dict:
    """Sites: priced on their own. CPOs and ALL: sourcing priced per portfolio when
    pf (portfolio_sourcing.csv) is given, grid fees and levies summed over sites."""
    from .portfolio import override
    cols = [c for c in SUM if c in runs] + list(dict.fromkeys(
        c for s in strategies for c in runs.columns
        if c.startswith(f"src_{s}_") and c.endswith(("_eur", "_mwh")) and "_eur_mwh_" not in c))
    res = {}
    for sid, g in runs.groupby("site_id", sort=False):
        res[sid] = _entity(g, strategies, (ref_runs or {}).get(sid))
    for cpo, g in runs.groupby("cpo", sort=True):
        res[f"CPO:{cpo}"] = _entity(override(g.groupby("run")[cols].sum().reset_index(), pf, cpo), strategies)
    res["ALL"] = _entity(override(runs.groupby("run")[cols].sum().reset_index(), pf, "ALL"), strategies)
    return res


# --------------------------------------------------------------------------- site details (slides)
def _beta_q(a, b, qs, n=400_000):
    return np.quantile(np.random.default_rng(0).beta(a, b, n), qs)


def _q(x, qs=(0.1, 0.5, 0.9)) -> list[float]:
    return [float(v) for v in np.quantile(np.asarray(x, float), qs)] if len(x) else [np.nan] * len(qs)


def cost_path(sdir: Path, target_soc: float, cap_kw: float, dem: pd.DataFrame) -> dict:
    """Intermediate results of the reference run shown in steps 2 and 3 (sessions, energy, load)."""
    ses = pd.read_parquet(sdir / "sessions.parquet")
    st = pd.to_datetime(ses["start"])
    reached = ses["soc_end"] >= target_soc - 1e-3
    lm = pd.read_parquet(sdir / "load_1min.parquet", columns=["load_uncapped_kw", "cap_binding"])
    qh = pd.read_parquet(sdir / "qh.parquet", columns=["timestamp", "energy_kwh"])
    prof = (qh.groupby(qh["timestamp"].dt.hour * 4 + qh["timestamp"].dt.minute // 15)["energy_kwh"].mean() * 4)
    out = {
        "arr_hour": np.bincount(st.dt.hour, minlength=24).tolist(),
        "kwh_q": _q(ses["energy_kwh"]), "reached_pct": 100 * float(reached.mean()),
        "cap_minutes": int(lm["cap_binding"].sum()), "peak1_free": float(lm["load_uncapped_kw"].max()),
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
                "energy_kwh": float(row["energy_kwh"]),
                "kw": t["power_kw"].round(1).tolist(), "soc": t["soc"].round(3).tolist(),
            }
    return out


def site_details(sdir: Path, wb_sites: pd.DataFrame, issues: list[str], cur_cfg: dict | None = None) -> dict:
    meta = json.loads((sdir / "run_meta.json").read_text(encoding="utf-8"))
    cfg = yaml.safe_load((sdir / "config_snapshot.yaml").read_text(encoding="utf-8"))
    sid = meta["site_id"]
    qh = pd.read_parquet(sdir / "qh.parquet", columns=["timestamp", "energy_kwh", "da_price"])
    ses = pd.read_parquet(sdir / "sessions.parquet", columns=["start", "energy_kwh", "duration_min", "soc_end"])
    dem = pd.read_csv(sdir / "demand_resolved.csv").sort_values("month")
    year = int(meta["year"])
    days_m = np.array([pd.Period(f"{year}-{m:02d}").days_in_month for m in range(1, 13)])

    # average weekday: weekday, no holiday, daily energy closest to the mean (as the slides)
    ts = qh["timestamp"]
    daily = qh.groupby(ts.dt.normalize())["energy_kwh"].sum()
    # holidays of the run's config; runs from before the country block use the current config
    hol = pd.to_datetime(holidays(cfg, year) if cfg.get("country") else holidays(cur_cfg or {}, year))
    wd = daily[(daily.index.dayofweek < 5) & ~daily.index.isin(hol) & (daily > 0)]
    day = (wd - wd.mean()).abs().idxmin() if len(wd) else daily.idxmax()
    d = qh[ts.dt.normalize() == day]
    n_day = int((pd.to_datetime(ses["start"]).dt.normalize() == day).sum())
    month_mwh = qh.groupby(ts.dt.month)["energy_kwh"].sum().reindex(range(1, 13), fill_value=0) / 1000

    open_m = (dem["status"] != "not_open").to_numpy()
    su = dem["sessions_used"].to_numpy(float)
    sess_open_day = (su * days_m)[open_m].sum() / max(days_m[open_m].sum(), 1)
    # utilization over the open months, from the simulated sessions (same rule for metered and
    # synthetic sites): plug-in time / (chargers x time open)
    open_days = max(int(days_m[open_m].sum()), 1)
    util_model = float(ses["duration_min"].sum()) / (int(meta["n_chargers"]) * open_days * 1440) * 100
    dur = (su * days_m * dem["duration_used"].fillna(0).to_numpy()).sum() / max((su * days_m).sum(), 1)
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    notes = []
    metered = meta.get("session_source") == "metered"
    for st, lab in (("not_open", "not open"), ("gap_filled", "no usable data, filled"), ("high", "high, kept"),
                    ("replaced", "replaced")):
        g = dem[dem["status"] == st]
        if metered and "filled_from" in dem and st in ("gap_filled", "replaced"):
            lv = g["level_from"].fillna("") if "level_from" in g else pd.Series("", index=g.index)
            for (src, lev), gg in g.assign(_lv=lv).groupby(["filled_from", "_lv"], sort=False):
                notes.append(f"{', '.join(months[m - 1] for m in gg['month'])}: {lab} with recorded days of {src}"
                             + (f", sessions per day from {lev}" if lev else ""))
        elif len(g):
            notes.append(f"{', '.join(months[m - 1] for m in g['month'])}: {lab}")
    if not metered and any(i.startswith(sid + ":") and "utilization" in i for i in issues):
        notes.append("Charging Radar utilization does not match sessions x duration")
    gf = cfg["grid_fees"]
    w0 = wb_sites.loc[sid]
    rates = cfg["taxes_levies"]["rates"]
    lev_year = rates.get(year, rates.get(str(year), {}))
    return {
        "grid_fee_source": str(w0.get("grid_fee_source", "") or ""),
        "grid_cap_kw": meta["grid_cap_kw"],
        "metering_fee": gf.get("metering_fee_eur_a") or 0.0,
        "grid_model": gf.get("model") or "threshold_pair",
        "tariff": ([gf["lp_below_eur_per_kw_a"], gf["ap_below_ct_per_kwh"], gf["lp_above_eur_per_kw_a"],
                    gf["ap_above_ct_per_kwh"]] if (gf.get("model") or "threshold_pair") == "threshold_pair" else None),
        "threshold_h": gf.get("threshold_h"),
        "tariff_components": ({k: float(gf.get(k) or 0.0) for k in ("fixed_eur_a", "peak_eur_per_kw_a", "contract_eur_per_kw_a",
                                                                     "monthly_peak_eur_per_kw_month", "energy_ct_per_kwh")}
                              | {"contract_kw": float(gf.get("contract_kw") or 0.0)}
                              if gf.get("model") == "components" else None),
        "sess_open_day": sess_open_day, "dur_min": dur, "demand_notes": notes,
        "soc_end_mean": 100 * float(ses["soc_end"].mean()),
        "n_curves": int(meta.get("n_curves", 0)), "util_model_pct": util_model, "metered": metered,
        "sess_cp_day": len(ses) / (int(meta["n_chargers"]) * open_days),
        "sessions_over_capacity": int(meta["synth"].get("over_capacity", 0)), "sessions": int(meta["n_sessions"]),
        "day": day.strftime("%Y-%m-%d"), "day_sessions": n_day,
        "day_kw": (d["energy_kwh"] * 4).round(1).tolist(), "day_price": d["da_price"].round(1).tolist(),
        "month_mwh": month_mwh.round(2).tolist(),
        "month_status": dem.set_index("month")["status"].reindex(range(1, 13)).fillna("ok").tolist(),
        "month_sessions": dem.set_index("month")["sessions_used"].reindex(range(1, 13)).round(2).tolist(),
        "levy_rates": dict(lev_year), "levy_threshold_kwh": cfg["taxes_levies"]["threshold_kwh"],
        "path": cost_path(sdir, cfg["vehicles"]["target_soc"], meta["grid_cap_kw"], dem),
    }


def _use_cases(cfg: dict) -> dict:
    """site_id -> use case and the figures it rests on (scripts/classify_sites.py). A row without
    the rule figures (a use case set by hand: site_id, use_case, reason) is marked manual."""
    p = cfg["sites"].get("use_case_file")
    if not p or not Path(p).exists():
        return {}
    d = pd.read_csv(p)
    d = d[d["site_id"] != "EXAMPLE"]

    def num(r, k):
        v = r.get(k)
        return None if v is None or pd.isna(v) else float(v)

    out = {}
    for _, r in d.iterrows():
        manual = num(r, "km_motorway_junction") is None
        out[r["site_id"]] = {
            "use_case": r["use_case"], "manual": manual,
            "motorway_km": None if manual else float(min(r["km_motorway_junction"], r["km_service_area"])),
            "weekend_index": num(r, "weekend_index"),
            "near_motorway": bool(r.get("near_motorway", False)), "weekend_pattern": bool(r.get("weekend_pattern", False)),
            "use_case_reason": "" if pd.isna(r.get("reason")) else str(r.get("reason")),
            "recorded_months": int(num(r, "recorded_months") or 0),
            "sunday_share": num(r, "sunday_share"), "night_share": num(r, "night_share"),
            "host": "" if pd.isna(r.get("host")) else str(r.get("host")),
            "shop_pattern": bool(r.get("shop_pattern", False))}
    return out


def _departure(cfg: dict) -> dict:
    """group (ALL, operator) -> case -> departure battery level (scripts/departure_soc.py)."""
    p = cfg["vehicles"].get("departure_file")
    if not p or not Path(p).exists():
        return {}
    d = pd.read_csv(p)
    out: dict = {}
    for _, r in d.iterrows():
        out.setdefault(r["group"], {})[r["case"]] = {k: float(r[k]) for k in ("end_mean", "end_above", "kwh", "published_end_mean", "published_end_above")}
    return out


def _number(v):
    """Sensitivity values are numbers or names; a mixed csv column reads as text."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return v


def _assumptions(snapshot: Path) -> dict:
    """Model settings quoted in the assumptions register (from a site's config snapshot, so they match the run)."""
    c = yaml.safe_load(snapshot.read_text(encoding="utf-8"))
    sc, v, st = c["sites"], c["vehicles"], c["site"]
    beta = v["arrival_soc_beta"]
    return {
        "soc_q": _beta_q(beta["a"], beta["b"], [0.1, 0.5, 0.9]).tolist(), "soc_beta": [beta["a"], beta["b"]],
        "target_soc": v["target_soc"], "charger_eff": st["charger_efficiency"],
        "derating": bool(v.get("temperature_derating", {}).get("enabled", False)),
        "metered_max_min": (sc.get("session_data") or {}).get("max_duration_min"), "dur_max_min": sc["duration"]["max_min"],
        "max_wait_min": sc["chargers"]["max_wait_min"], "gap_threshold": sc["demand"]["gap_threshold"],
        "weights_csv": c["representatives"].get("weights_csv"), "levy_threshold_kwh": c["taxes_levies"]["threshold_kwh"],
    }


def _price_meta(qh_path: Path, src: dict) -> dict:
    """Plain (time-weighted) day-ahead averages, overall and in peak hours, and the forward
    price per quarter (with its Low / High / neutral cases), as sourcing.py uses them."""
    from .sourcing import QUARTERS, forward_prices, peak_mask
    qh = pd.read_parquet(qh_path, columns=["timestamp", "da_price"])
    da, q = qh["da_price"].to_numpy(float), qh["timestamp"].dt.quarter.to_numpy() - 1
    pk = peak_mask(pd.DatetimeIndex(qh["timestamp"]), src)
    fr = (src.get("ranges") or {}).get("forward_prices_eur_mwh") or {}
    return {"da_avg": float(da.mean()), "da_q": [float(da[q == i].mean()) for i in range(4)],
            "da_peak_q": [float(da[(q == i) & pk].mean()) for i in range(4)],
            "peak_hours_q": [float(((q == i) & pk).sum() / 4) for i in range(4)],
            "forward_q": forward_prices(da, q, src, pk).tolist(),
            "forward_cases": {k: [float(v[x]) for x in QUARTERS] for k, v in fr.items()}}


# --------------------------------------------------------------------------- map
def _map(cfg: dict, ent: list[dict]) -> dict | None:
    """Germany outline as SVG paths and every site's position on it (offline map on the
    start page). Equirectangular projection around 51 deg N; x, y in a 1000-wide box.
    Sets lat, lon, x, y on site entities; None when the files are missing."""
    dc = cfg.get("dashboard") or {}
    mp, cp = dc.get("map"), dc.get("coordinates")
    if not mp or not cp or not Path(mp).exists() or not Path(cp).exists():
        return None
    geo = json.loads(Path(mp).read_text(encoding="utf-8"))
    coords = pd.read_csv(cp).set_index("site_id")
    k = np.cos(np.radians(51.0))
    pts = [(x * k, -y) for s in geo["states"] for r in s["rings"] for x, y in r]
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    sc = 1000 / (x1 - x0)
    proj = lambda lon, lat: (round((lon * k - x0) * sc, 1), round((-lat - y0) * sc, 1))
    paths = []
    for s in geo["states"]:
        d = " ".join("M" + " L".join(f"{a},{b}" for a, b in (proj(x, y) for x, y in r)) + " Z" for r in s["rings"])
        paths.append({"name": s["name"], "d": d})
    for e in ent:
        if e["kind"] == "site" and e["id"] in coords.index:
            lat, lon = float(coords.loc[e["id"], "lat"]), float(coords.loc[e["id"], "lon"])
            e["lat"], e["lon"] = lat, lon
            e["x"], e["y"] = proj(lon, lat)
    return {"w": 1000, "h": round((y1 - y0) * sc, 1), "states": paths, "source": geo.get("source", "")}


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


def latest_years(root: Path, batch_dir: Path) -> Path | None:
    """Latest year comparison (results/years/<id>) made on this batch, else None."""
    if not root.exists():
        return None
    for p in sorted((q for q in root.iterdir() if (q / "run_meta.json").exists()), reverse=True):
        if json.loads((p / "run_meta.json").read_text(encoding="utf-8")).get("batch_id") == batch_dir.name:
            return p
    return None


def _years(ydir: Path, cfg: dict, site_ids: list[str]) -> dict:
    """Step 4 block "2025 vs 2026": components per entity and year (mean over runs, EUR/MWh),
    strategies vs day-ahead only with price range, months, quarters (portfolios), inputs."""
    meta = json.loads((ydir / "run_meta.json").read_text(encoding="utf-8"))
    years = [int(y) for y in meta["years"]]
    ent = pd.read_csv(ydir / "entities.csv")
    bs = cfg["sourcing"]["baseline"]
    from .portfolio import robustness_label
    rob = robustness_label(cfg)
    eid = lambda r: r["entity"] if r["kind"] == "site" or r["entity"] == "ALL" else (
        "robust" if r["entity"] == rob else f"CPO:{r['entity']}")
    ent = ent[(ent["kind"] != "site") | ent["entity"].isin(site_ids)]
    out_ent: dict = {}
    for (name, y), g in ent.groupby(["entity", "year"], sort=False):
        g = g.set_index("strategy")
        b = g.loc[bs]
        e = b["energy_mwh"]
        rec = {"mwh": e, "commodity": b["commodity_eur"] / e, "service": b["service_fee_eur"] / e,
               "grid": b["grid_fee_eur"] / e, "grid_cap": b["grid_fee_capacity_eur"] / e, "levies": b["levies_eur"] / e,
               "total": b["eur_mwh"], "keur": b["total_eur"] / 1000, "p10": b["eur_mwh_p10"], "p90": b["eur_mwh_p90"],
               "peak_kw": b["peak_15min_kw"],
               "strat": {s: {"d": r["eur_mwh"] - b["eur_mwh"], "lo": r["band_low_eur"] / e - b["eur_mwh"],
                             "hi": r["band_high_eur"] / e - b["eur_mwh"]} for s, r in g.iterrows()
                          if s in cfg["sourcing"]["strategies"]}}
        out_ent.setdefault(eid(g.reset_index().iloc[0]), {})[str(int(y))] = rec
    mon = pd.read_csv(ydir / "monthly.csv")
    out_mon: dict = {}
    for _, r in mon.iterrows():
        k = r["entity"]
        k = k if k in site_ids or k == "ALL" else ("robust" if k == rob else f"CPO:{k}")
        out_mon.setdefault(k, {}).setdefault(str(int(r["year"])), []).append(
            {"m": int(r["month"]), "mwh": r["energy_mwh"], "da": r["da_eur_mwh"]})
    pm = pd.read_csv(ydir / "prices_monthly.csv")
    pq = pd.read_csv(ydir / "prices_quarters.csv")
    q = pd.read_csv(ydir / "portfolio_quarters.csv")
    out_q: dict = {}
    for (pname, y), g in q.groupby(["portfolio", "year"], sort=False):
        k = "ALL" if pname == "ALL" else ("robust" if pname == rob else f"CPO:{pname}")
        rec = {}
        for part, qs in (("q1_3", ["Q1", "Q2", "Q3"]), ("q4", ["Q4"])):
            h = g[g["quarter"].isin(qs)].groupby("strategy")[["energy_eur", "load_mwh"]].sum()
            ref = h.loc[bs, "energy_eur"] / h.loc[bs, "load_mwh"]
            rec[part] = {"spot": ref, "d": {s: v["energy_eur"] / v["load_mwh"] - ref for s, v in h.iterrows()
                                            if s in cfg["sourcing"]["strategies"]},
                         "mwh": h.loc[bs, "load_mwh"]}
        out_q.setdefault(k, {})[str(int(y))] = rec
    tf = pd.read_csv(meta["grid_fees_file"]) if Path(meta["grid_fees_file"]).exists() else None
    sites = pd.read_csv(Path(meta["batch_dir"]) / "sites_summary.csv") if Path(meta["batch_dir"]).exists() else None
    fee_src = {}
    if tf is not None and sites is not None:
        t = tf.set_index("dso_name")
        for _, r in sites.iterrows():
            if r["site_id"] in site_ids and r["dso"] in t.index:
                fee_src[r["site_id"]] = {"method": t.loc[r["dso"], "method"], "source": t.loc[r["dso"], "source"]}
    yc = cfg["year_compare"]
    from .yearcompare import year_cfg
    ppa = lambda c: next((st.get("ppa_price_eur_mwh") for st in c["sourcing"]["strategies"].values()
                          if float(st.get("ppa_share", 0)) > 0), None)
    return {
        "source_dir": ydir.name, "years": years, "window": meta["window"], "runs": meta["runs"],
        "shift_days": meta["shift_days"], "ent": out_ent, "monthly": out_mon, "quarters": out_q,
        "prices_m": {str(y): {"base": g.sort_values("month")["da_base_eur_mwh"].tolist(),
                              "peak": g.sort_values("month")["da_peak_eur_mwh"].tolist(),
                              "avg": float((g["da_base_eur_mwh"] * g["hours"]).sum() / g["hours"].sum())}
                     for y, g in pm.groupby("year")},
        "prices_q": {str(y): {c: g.sort_values("quarter")[c].tolist() for c in ("da_base_eur_mwh", "da_peak_eur_mwh", "forward_eur_mwh", "peak_hours")}
                     for y, g in pq.groupby("year")},
        "levy_rates": {str(k): v for k, v in meta["levy_rates"].items()},
        "fee_src": fee_src,
        "fee_counts": {k: len({sites.set_index("site_id").loc[i, "dso"] for i, v in fee_src.items() if (v["method"] == "price_sheet") == (k == "sheet")})
                       for k in ("sheet", "derived")} if fee_src else None,
        "ppa": {str(y): None if cfg.get("_no_ppa") else ppa(year_cfg(cfg, y)) for y in years},
        "ppa_range": {str(y): None if cfg.get("_no_ppa") else (year_cfg(cfg, y)["sourcing"].get("ranges") or {}).get("ppa_price_eur_mwh") for y in years},
        "price_source": {str(y): str((yc.get("price_source") or {}).get(y, (yc.get("price_source") or {}).get(str(y)))
                                     or (cfg.get("country") or {}).get("day_ahead_source_short", "")) for y in years},
        "window_end_label": (lambda t: f"{t.day} {t:%B}")(pd.Timestamp(f"{years[1]}-{yc['window']['end']}")),
    }


def collect(batch_dir: Path, sens_dir: Path | None, cfg: dict, years_dir: Path | None = None) -> dict:
    from .sensitivity import get_path, reported_shares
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
    if first.exists():   # the batch's own workbook, if it exists on this machine (paths are absolute)
        p = json.loads(first.read_text(encoding="utf-8")).get("workbook")
        wb_path = p if p and Path(p).exists() else wb_path
    wb = load_workbook(wb_path)
    ref_runs, details = {}, {}
    use = _use_cases(cfg)
    for sid in sites["site_id"]:
        sdir = batch_dir / sid
        ref_runs[sid] = json.loads((sdir / "run_meta.json").read_text(encoding="utf-8"))["reference_run"]
        details[sid] = site_details(sdir, wb.sites, issues, cfg)
        details[sid].update(use.get(sid, {}))
        ev = cfg["vehicles"].get("soc_evidence")
        if ev:
            end = pd.read_parquet(sdir / "sessions.parquet", columns=["soc_end"])["soc_end"]
            details[sid]["soc_end_above"] = 100 * float((end > ev["above_pct"] / 100 + 1e-3).mean())
    from .portfolio import override, read as read_pf
    pf = read_pf(batch_dir)
    main = _results(runs, strategies, ref_runs, pf)
    robust = None
    excl = (src.get("portfolio") or {}).get("robustness_exclude") or []
    if pf is not None and excl and set(excl) & set(runs["site_id"]):
        from .portfolio import robustness_label
        rr = runs[~runs["site_id"].isin(excl)]
        cols = [c for c in SUM if c in rr] + [c for c in rr.columns if c.startswith("src_") and c.endswith(("_eur", "_mwh"))
                                              and "_eur_mwh_" not in c]
        robust = {"without": ", ".join(excl),
                  "res": _entity(override(rr.groupby("run")[cols].sum().reset_index(), pf, robustness_label(cfg)), strategies)}

    from .sites import cabinets
    opc = cfg["sites"]["grid_connection"]["outlets_per_cabinet"]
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
            "n_cabinets": len(cabinets(w["chargers"], opc)), "max_cabinet_kw": float(max(w["chargers"])),
        })
    for e in ent:
        if e["kind"] != "site":
            m = sites if e["kind"] == "all" else sites[sites["cpo"] == e["cpo"]]
            e.update({"n_sites": len(m), "n_chargers": int(m["n_chargers"].sum()),
                      "n_cabinets": sum(x["n_cabinets"] for x in ent if x["kind"] == "site" and x["id"] in set(m["site_id"])),
                      "installed_kw": float(m["installed_kw"].sum()), "grid_cap_kw": float(m["grid_cap_kw"].sum()),
                      "members": m.sort_values("site_id")["site_id"].tolist()})
    map_data = _map(cfg, ent)

    sens = None
    if sens_dir is not None:
        sv = pd.read_csv(sens_dir / "sensitivity.csv")
        sc_rows = sv.drop_duplicates("scenario")[["scenario", "parameter", "label", "value"]]
        res, info = {}, {}
        for _, sc in sc_rows.iterrows():
            bdir = sens_dir / "batches" / sc["scenario"].replace("=", "_")
            sr = pd.read_csv(bdir / "mc_runs_all.csv")
            sr = sr[sr["site_id"].isin(sites["site_id"])]
            rs = _results(sr, [bs], None, read_pf(bdir))    # step 4 reads only the baseline strategy here
            res[sc["scenario"]] = rs
            ss = pd.read_csv(bdir / "sites_summary.csv")
            info[sc["scenario"]] = {r["site_id"]: {"grid_cap_kw": r["grid_cap_kw"],
                                                   "grid_connection_kw": r.get("grid_connection_kw", r["grid_cap_kw"]),
                                                   "sessions": r["sessions_simulated"]} for _, r in ss.iterrows()}
        params = {p["name"]: p for p in cfg["sensitivity"]["parameters"]}
        sens = {
            "source_dir": sens_dir.name,
            "runs": int(pd.read_csv(sens_dir / "batches" / "base" / "mc_runs_all.csv")["run"].nunique()),
            "scenarios": [{"id": r["scenario"], "param": r["parameter"], "label": r["label"],
                           "value": None if r["parameter"] == "base" else _number(r["value"])} for _, r in sc_rows.iterrows()],
            "base_values": {k: get_path(cfg, v["path"]) for k, v in params.items()},
            # load management rules: variants of grid_cap, shown inside its card (not as levers)
            "variants": {k: {"of": v["variant_of"], "rule": (v.get("also") or {}).get("site.lm_mode"),
                             "gc": (v.get("also") or {}).get("sites.grid_connection_factor_all"),
                             "base_scenario": v.get("base_scenario")}
                         for k, v in params.items() if v.get("variant_of")},
            "base_rule": cfg["site"]["lm_mode"],
            "results": res, "info": info,
        }

    meta = {
        "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "batch_dir": batch_dir.name,
        "runs": int(runs["run"].nunique()), "baseline": bs,
        "strategies": [{"id": s, "label": src["strategies"][s].get("label", s),
                        "hedge": src["strategies"][s]["hedge_ratio"],
                        "ppa": src["strategies"][s].get("ppa_share", 0.0),
                        "ppa_profile": src["strategies"][s].get("ppa_profile", "load"),
                        "ppa_price": src["strategies"][s].get("ppa_price_eur_mwh")} for s in strategies],
        "sourcing": {"product": (src.get("forward") or {}).get("product", "base"),
                     "basis": src.get("hedge_basis", "total_energy"), "peak_hours": src.get("peak_hours") or {},
                     "transaction_cost": src.get("transaction_cost_eur_mwh", 0.0),
                     "ranges": {k: v for k, v in (src.get("ranges") or {}).items() if k != "forward_prices_eur_mwh"},
                     "portfolio": (src.get("portfolio") or {}).get("enabled", True)},
        "cpo_colors": (cfg.get("dashboard") or {}).get("cpo_colors") or {},
        "robust": robust, "forward": src["forward"], "handling_fee": src["handling_fee_eur_mwh"],
        "sell_back_spread": src["sell_back_spread_eur_mwh"],
        "grid_conn": cfg["sites"]["grid_connection"],
        "lost_value": float(cfg["sensitivity"].get("lost_energy_value_eur_mwh", 0.0)),
        "assump": _assumptions(batch_dir / sites["site_id"].iloc[0] / "config_snapshot.yaml"),
        **_price_meta(batch_dir / sites["site_id"].iloc[0] / "qh.parquet", src),
        "provided_shares": (reported_shares(cfg) or {}).get("shares"),
        "provided_label": (reported_shares(cfg) or {}).get("label", ""),
        "provided_note": (reported_shares(cfg) or {}).get("dashboard_note", ""),
        "country": country(cfg),
        "soc_evidence": cfg["vehicles"].get("soc_evidence"), "use_case_rule": cfg["sites"].get("use_case_rule"),
        "departure": _departure(cfg),
    }
    meta["map"] = map_data
    yrs = _years(years_dir, cfg, sites["site_id"].tolist()) if years_dir is not None else None
    return _round({"meta": meta, "entities": ent, "main": main, "details": details, "sens": sens, "years": yrs})


def _font_css(cfg: dict) -> str:
    """@font-face rules with the font files embedded (base64), so the shared file needs no install."""
    import base64
    fo = (cfg.get("dashboard") or {}).get("fonts") or {}
    css = []
    for w, f in (fo.get("files") or {}).items():
        if f and Path(f).exists():
            b = base64.b64encode(Path(f).read_bytes()).decode()
            css.append(f'@font-face {{ font-family: "{fo.get("family", "Montserrat")}"; font-weight: {w}; '
                       f'font-style: normal; src: url(data:font/woff;base64,{b}) format("woff"); }}')
    return "\n  ".join(css)


def without_ppa(cfg: dict) -> dict:
    """Config copy without the PPA strategies and PPA price ranges (dashboard copy for PPA terms
    not yet confirmed, user 2026-12-11): their figures are left out of the embedded data."""
    c = copy.deepcopy(cfg)
    src = c["sourcing"]
    src["strategies"] = {k: v for k, v in src["strategies"].items() if float(v.get("ppa_share", 0) or 0) == 0}
    for sec in [src] + [y.get("sourcing", {}) for y in (c.get("year_compare") or {}).get("years", {}).values()
                        if isinstance(y, dict)]:
        if isinstance(sec.get("ranges"), dict):
            sec["ranges"] = {k: v for k, v in sec["ranges"].items() if "ppa" not in k}
    c["_no_ppa"] = True
    return c


def build_dashboard(cfg: dict, batch_dir: str | Path | None = None, sens_dir: str | Path | None = None,
                    out: str | Path | None = None, years: str | Path | None = None, no_ppa: bool = False) -> Path:
    if no_ppa:
        cfg = without_ppa(cfg)
    root = Path(cfg["output"]["dir"])
    batch_dir = Path(batch_dir) if batch_dir else latest_batch(root / cfg["sites"]["output_subdir"])
    if sens_dir is None:
        try:
            sens_dir = latest(root / cfg["sensitivity"]["output_subdir"], "sensitivity.csv")
        except SystemExit:
            sens_dir = None
    ydir = Path(years) if years else (latest_years(root / "years", batch_dir) if cfg.get("year_compare") else None)
    data = collect(batch_dir, Path(sens_dir) if sens_dir else None, cfg, ydir)
    from .pptx_export import skeleton
    sk = skeleton(cfg)
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__FONTS__*/", _font_css(cfg)).replace(
        "/*__PPTX__*/null", json.dumps(sk, separators=(",", ":")).replace("</", "<\\/") if sk else "null").replace(
        "/*__DATA__*/null", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
    out = Path(out) if out else batch_dir / "dashboard.html"
    out.write_text(html, encoding="utf-8")
    return out
