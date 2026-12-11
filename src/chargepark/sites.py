"""Multi-site inputs: site workbook, demand cleaning, SYNTHETIC sessions.

Workbook (xlsx or xlsb), one row per site in `sites`, monthly Charging Radar
metrics in `demand`, optional hourly arrival shares in `arrival_profile`.
Column names follow data/sites/copilot_prompt_template.txt. Rows with site_id
"EXAMPLE" are ignored.

Sites have no session list. Sessions are generated per day from the cleaned
monthly metrics (see config `sites`):
  count    ~ Poisson(sessions_per_day of the month and day type)
  arrival  hour from the arrival profile, minute uniform within the hour
  duration ~ lognormal(mean = avg_duration_min, cv), clipped (plug-in time)
  charger  a free charger (fastest first); if none is free the driver waits up
           to max_wait_min, else the session is lost
The generated set is fixed per site (seeded); Monte Carlo runs resample only
vehicles and arrival SOC, as for real session data.
"""

from __future__ import annotations

import copy
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .io import year_minutes, year_start

HOURS = [f"h{h:02d}" for h in range(24)]
SITE_COLS = ["site_id", "cpo", "data_year", "n_chargers", "charger_kw"]
# grid fee model threshold_pair (Germany): tariffs per site in the workbook
TARIFF_COLS = ["lp_below_2500h_eur_per_kw_a", "ap_below_2500h_ct_per_kwh",
               "lp_above_2500h_eur_per_kw_a", "ap_above_2500h_ct_per_kwh"]
DEMAND_COLS = ["site_id", "period", "day_type", "sessions_per_day", "avg_duration_min"]
DAY_TYPES = ("all", "weekday", "weekend")
_MIX_RE = re.compile(r"(\d+)\s*[xX]\s*(\d+(?:\.\d+)?)")


# =============================================================================
# Workbook
# =============================================================================
@dataclass
class SiteWorkbook:
    path: str
    sites: pd.DataFrame          # index site_id; adds chargers (outlet kW list), outlet_kw
    demand: pd.DataFrame         # site_id, period ("year" | 1..12), day_type, ...
    profiles: pd.DataFrame       # index (site_id, day_type); h00..h23 as fractions
    issues: list[str] = field(default_factory=list)

    def cpo_sites(self, cpos=None, site_ids=None) -> list[str]:
        s = self.sites
        keep = np.ones(len(s), bool)
        if cpos:
            want = {c.strip().lower() for c in cpos}
            keep &= s["cpo"].str.lower().isin(want).to_numpy()
        if site_ids:
            keep &= s.index.isin(list(site_ids))
        return list(s.index[keep])


def parse_mix(mix, n_chargers=None, charger_kw=None) -> list[float]:
    """'10x300;4x400' -> [300]*10 + [400]*4. Empty mix -> n_chargers x charger_kw."""
    if isinstance(mix, str) and _MIX_RE.search(mix):
        out = []
        for n, kw in _MIX_RE.findall(mix):
            out += [float(kw)] * int(n)
        return out
    if n_chargers is None or charger_kw is None or pd.isna(n_chargers) or pd.isna(charger_kw):
        raise ValueError(f"no charger_mix and no n_chargers x charger_kw ({mix!r})")
    return [float(charger_kw)] * int(n_chargers)


def _period(x):
    if isinstance(x, str):
        x = x.strip().lower()
        if x == "year":
            return "year"
        try:
            x = float(x)
        except ValueError:
            return None
    if isinstance(x, (int, float, np.integer, np.floating)) and not pd.isna(x) and float(x).is_integer() \
            and 1 <= int(x) <= 12:
        return int(x)
    return None


def _blank(v) -> bool:
    return v is None or (isinstance(v, float) and np.isnan(v)) or (isinstance(v, str) and not v.strip())


def read_workbook(path: str | Path) -> dict[str, pd.DataFrame]:
    return pd.read_excel(path, sheet_name=None, engine="calamine")


def load_workbook(path: str | Path) -> SiteWorkbook:
    return workbook_from_frames(read_workbook(path), str(path))


def workbook_from_frames(frames: dict[str, pd.DataFrame], path: str = "") -> SiteWorkbook:
    issues: list[str] = []
    for sheet in ("sites", "demand"):
        if sheet not in frames:
            raise ValueError(f"{path}: sheet {sheet!r} missing (found {list(frames)})")
    sites = frames["sites"].rename(columns=lambda c: str(c).strip()).copy()
    demand = frames["demand"].rename(columns=lambda c: str(c).strip()).copy()
    for name, df, cols in (("sites", sites, SITE_COLS), ("demand", demand, DEMAND_COLS)):
        miss = [c for c in cols if c not in df.columns]
        if miss:
            raise ValueError(f"{path}: sheet {name!r} misses columns {miss}")

    # ---- sites
    sites["site_id"] = sites["site_id"].astype("string").str.strip()
    sites = sites[sites["site_id"].notna() & (sites["site_id"] != "EXAMPLE")]
    if sites.empty:
        raise ValueError(f"{path}: no sites yet in sheet 'sites' (rows with site_id EXAMPLE are ignored)")
    dup = sites["site_id"][sites["site_id"].duplicated()].tolist()
    if dup:
        raise ValueError(f"{path}: duplicate site_id {dup}")
    sites = sites.set_index("site_id")
    sites["cpo"] = sites["cpo"].astype("string").str.strip()
    if "postcode" in sites:
        sites["postcode"] = (sites["postcode"].astype("string").str.replace(r"\.0$", "", regex=True)
                             .str.strip().str.zfill(5))
    chargers = {}
    for sid, r in sites.iterrows():
        kws = parse_mix(r.get("charger_mix"), r["n_chargers"], r["charger_kw"])
        if not pd.isna(r["n_chargers"]) and len(kws) != int(r["n_chargers"]):
            issues.append(f"{sid}: charger_mix has {len(kws)} chargers, n_chargers says "
                          f"{int(r['n_chargers'])}; using charger_mix")
        chargers[sid] = kws
    sites["chargers"] = pd.Series(chargers)
    sites["outlet_kw"] = sites["chargers"].map(sum)   # sum of outlet ratings; installed = cabinets (site_config)
    sites["data_year"] = sites["data_year"].astype(int)

    # ---- demand
    demand["site_id"] = demand["site_id"].astype("string").str.strip()
    demand = demand[demand["site_id"].notna() & (demand["site_id"] != "EXAMPLE")].copy()
    demand["period"] = demand["period"].map(_period)
    demand["day_type"] = demand["day_type"].astype("string").str.strip().str.lower().fillna("all")
    bad = demand["period"].isna() | ~demand["day_type"].isin(DAY_TYPES)
    unknown = ~demand["site_id"].isin(sites.index)
    invalid = ~(demand["sessions_per_day"] >= 0) | ~(demand["avg_duration_min"] > 0)
    for mask, why in ((bad, "invalid period or day_type"), (unknown, "site_id not in sheet sites"),
                      (invalid & ~bad & ~unknown, "sessions_per_day < 0 / missing or "
                                                  "avg_duration_min <= 0 / missing")):
        for _, r in demand[mask].iterrows():
            issues.append(f"demand row dropped ({why}): {r['site_id']} period {r['period']} "
                          f"{r['day_type']}")
    demand = demand[~(bad | unknown | invalid)]
    key = ["site_id", "period", "day_type"]
    d = demand[demand.duplicated(key, keep=False)]
    if len(d):
        raise ValueError(f"{path}: duplicate demand rows {d[key].drop_duplicates().values.tolist()}")
    for sid in sites.index:
        if not (demand["site_id"] == sid).any():
            issues.append(f"{sid}: no demand rows; site is skipped")

    # utilization cross-check (informational): time occupied implied by
    # sessions x duration over all chargers vs. the reported value
    if "utilization_pct" in demand:
        n = demand["site_id"].map(sites["chargers"].map(len))
        implied = demand["sessions_per_day"] * demand["avg_duration_min"] / (n * 1440) * 100
        ratio = demand["utilization_pct"] / implied
        off = demand[(ratio - 1).abs() > 0.15]
        for sid, g in off.groupby("site_id"):
            months = ", ".join(f"{p} ({u:.1f} % reported vs {i:.1f} % implied)"
                               for p, u, i in zip(g["period"], g["utilization_pct"], implied[g.index]))
            issues.append(f"{sid}: utilization differs > 15 % from sessions x duration / "
                          f"(chargers x 24 h) in {months}. Charger count may have changed during "
                          f"the year; the model uses sessions_per_day and avg_duration_min")

    # ---- arrival profiles (optional)
    prof = frames.get("arrival_profile")
    rows = {}
    if prof is not None:
        prof = prof.rename(columns=lambda c: str(c).strip())
        if all(h in prof for h in HOURS) and "site_id" in prof:
            for _, r in prof.iterrows():
                sid = str(r["site_id"]).strip()
                if sid in ("EXAMPLE", "nan", ""):
                    continue
                v = pd.to_numeric(r[HOURS], errors="coerce").to_numpy(float)
                dt = str(r.get("day_type", "all")).strip().lower()
                if np.isnan(v).any() or (v < 0).any() or v.sum() <= 0 or dt not in DAY_TYPES:
                    issues.append(f"arrival_profile row {sid} {dt} ignored (needs 24 values >= 0)")
                    continue
                rows[(sid, dt)] = v / v.sum()
    profiles = pd.DataFrame.from_dict(rows, orient="index", columns=HOURS)
    return SiteWorkbook(path, sites, demand.reset_index(drop=True), profiles, issues)


# =============================================================================
# Demand cleaning
# =============================================================================
@dataclass
class SiteDemand:
    monthly: pd.DataFrame   # day_type, month, input and used values, status
    daily: pd.DataFrame     # index date: day_type_used, sessions_per_day, avg_duration_min, status

    @property
    def flags(self) -> pd.DataFrame:
        return self.monthly[~self.monthly["status"].isin(["ok", "annual"])]


def _nearest_valid(vals: np.ndarray, valid: np.ndarray, i: int) -> list[int]:
    out = []
    for step in (-1, 1):
        j = i + step
        while 0 <= j < len(vals) and not valid[j]:
            j += step
        if 0 <= j < len(vals):
            out.append(j)
    return out


def resolve_demand(site_id: str, demand: pd.DataFrame, year: int, cfg: dict) -> SiteDemand:
    """Monthly table with gap handling, then one row per day of `year`.

    status per month: ok | high (kept, flagged) | gap_filled (below
    gap_threshold x median, replaced by the mean of the nearest valid month
    before and after) | not_open (no row: 0 sessions) | annual (from a
    period="year" row)."""
    dc = cfg["sites"]["demand"]
    d = demand[demand["site_id"] == site_id]
    tables = []
    for dt, g in d.groupby("day_type"):
        m = g[g["period"] != "year"].set_index("period")
        a = g[g["period"] == "year"]
        t = pd.DataFrame({"day_type": dt, "month": np.arange(1, 13)})
        t["sessions_in"] = t["month"].map(m["sessions_per_day"]).astype(float)
        t["duration_in"] = t["month"].map(m["avg_duration_min"]).astype(float)
        if len(m):
            s = t["sessions_in"].to_numpy()
            med = np.nanmedian(s)
            present = ~np.isnan(s)
            status = np.where(present, "ok", "not_open").astype(object)
            status[present & (s < dc["gap_threshold"] * med)] = "gap_filled"
            status[present & (s > dc["high_flag_threshold"] * med)] = "high"
            if dc["missing_month"] == "fill":
                status[~present] = "gap_filled"
            valid = np.isin(status, ["ok", "high"])
            su, du = s.copy(), t["duration_in"].to_numpy().copy()
            for i in np.flatnonzero(status == "gap_filled"):
                nb = _nearest_valid(s, valid, i)
                if not nb:
                    raise ValueError(f"{site_id}: no valid month to fill month {i + 1}")
                su[i] = np.mean(s[nb])
                du[i] = np.mean(t["duration_in"].to_numpy()[nb])
            su[status == "not_open"] = 0.0
            t["median_sessions"] = med
        elif len(a):
            su = np.full(12, float(a["sessions_per_day"].iloc[0]))
            du = np.full(12, float(a["avg_duration_min"].iloc[0]))
            status = np.full(12, "annual", dtype=object)
            t["median_sessions"] = su[0]
        else:
            continue
        t["sessions_used"], t["duration_used"], t["status"] = su, du, status
        tables.append(t)
    if not tables:
        raise ValueError(f"{site_id}: no demand rows")
    monthly = pd.concat(tables, ignore_index=True)

    days = pd.date_range(year_start(year), year_start(year + 1), freq="D", inclusive="left")
    have = set(monthly["day_type"])
    kind = np.where(days.day_of_week >= 5, "weekend", "weekday")
    use = [k if k in have else ("all" if "all" in have else next(iter(have))) for k in kind]
    look = monthly.set_index(["day_type", "month"])
    keys = list(zip(use, days.month))
    daily = pd.DataFrame({
        "day_type_used": use,
        "sessions_per_day": look.loc[keys, "sessions_used"].to_numpy(),
        "avg_duration_min": look.loc[keys, "duration_used"].to_numpy(),
        "status": look.loc[keys, "status"].to_numpy(),
    }, index=days)
    return SiteDemand(monthly, daily)


def arrival_profile(site_id: str, cpo: str, wb: SiteWorkbook, cfg: dict) -> tuple[dict, str]:
    """Hourly arrival shares per day type ('all' always present) and a label.
    Lookup by arrival_profile.site_id: the site id, then the CPO name (e.g.
    "Ionity", one profile for all sites of that CPO), then CPO_DEFAULT (all
    sites in the workbook), then the config default (PLACEHOLDER)."""
    p = wb.profiles
    for key, label in ((site_id, "site"), (cpo, "CPO"), ("CPO_DEFAULT", "workbook default")):
        rows = {dt: p.loc[(key, dt)].to_numpy(float) for dt in DAY_TYPES if (key, dt) in p.index}
        if rows:
            rows.setdefault("all", next(iter(rows.values())))
            return rows, f"arrival_profile sheet ({label})"
    v = np.asarray(cfg["sites"]["default_arrival_profile"], float)
    return {"all": v / v.sum()}, "generic HPC profile (PLACEHOLDER, config sites.default_arrival_profile)"


# =============================================================================
# Synthetic sessions
# =============================================================================
@dataclass
class SynthReport:
    expected: float          # sum of daily means
    generated: int           # Poisson draws (arrivals)
    kept: int                # got a charger
    lost: int                # no charger within max_wait_min
    waited: int              # got a charger after waiting
    mean_wait_min: float
    beyond_year: int         # start pushed past year end by waiting (dropped)

    def __str__(self) -> str:
        return (f"synthetic sessions: expected {self.expected:,.0f}, drawn {self.generated:,}, "
                f"kept {self.kept:,}, lost (no free charger) {self.lost:,}, waited {self.waited:,} "
                f"(mean {self.mean_wait_min:.1f} min)")


def lognormal_durations(mean: np.ndarray, cv: float, lo: float, hi: float,
                        rng: np.random.Generator) -> np.ndarray:
    if cv <= 0:
        d = mean.astype(float)
    else:
        s2 = np.log1p(cv ** 2)
        d = rng.lognormal(np.log(mean) - s2 / 2, np.sqrt(s2))
    return np.clip(np.rint(d), lo, hi).astype(np.int64)


def assign_chargers(arr_min: np.ndarray, dur: np.ndarray, charger_kw: np.ndarray, choice: str,
                    max_wait: int, rng: np.random.Generator):
    """Arrivals sorted by time -> (charger index or -1, start minute). Chargers
    must be sorted fastest first so index 0 is the fastest."""
    free_at = np.zeros(len(charger_kw), np.int64)
    pick = np.full(len(arr_min), -1, np.int64)
    start = arr_min.copy()
    for i in range(len(arr_min)):
        t = arr_min[i]
        free = np.flatnonzero(free_at <= t)
        if free.size:
            c = free[0] if choice == "fastest_free" else free[rng.integers(free.size)]
        else:
            tf = free_at.min()
            if tf - t > max_wait:
                continue
            c = int(np.flatnonzero(free_at == tf)[0])
            start[i] = tf
        pick[i] = c
        free_at[c] = start[i] + dur[i]
    return pick, start


def synth_sessions(site: pd.Series, sd: SiteDemand, profile: dict, year: int, cfg: dict,
                   rng: np.random.Generator) -> tuple[pd.DataFrame, SynthReport]:
    """Sessions in the format of io.load_sessions plus charger_id, wait_min."""
    sc = cfg["sites"]
    daily = sd.daily
    lam = daily["sessions_per_day"].to_numpy(float) * float(sc.get("demand_scale", 1.0))
    counts = rng.poisson(lam)
    day = np.repeat(np.arange(len(daily)), counts)
    kind = np.where(daily.index.day_of_week >= 5, "weekend", "weekday")[day]
    hour = np.empty(len(day), np.int64)
    for k in ("weekday", "weekend"):
        sel = kind == k
        p = profile.get(k, profile["all"])
        hour[sel] = rng.choice(24, sel.sum(), p=p)
    arr = day * 1440 + hour * 60 + rng.integers(0, 60, len(day))
    dur = lognormal_durations(daily["avg_duration_min"].to_numpy(float)[day], sc["duration"]["cv"],
                              sc["duration"]["min_min"], sc["duration"]["max_min"], rng)
    o = np.argsort(arr, kind="stable")
    arr, dur = arr[o], dur[o]

    kws = np.asarray(site["chargers"], float)
    order = np.argsort(-kws, kind="stable")              # fastest first
    kw_sorted = kws[order]
    pick, start = assign_chargers(arr, dur, kw_sorted, sc["chargers"]["choice"],
                                  int(sc["chargers"]["max_wait_min"]), rng)
    n_min = year_minutes(year)
    ok = (pick >= 0) & (start < n_min)
    beyond = int(((pick >= 0) & (start >= n_min)).sum())
    wait = start - arr
    s0, d, c = start[ok], dur[ok], pick[ok]
    o2 = np.argsort(s0, kind="stable")
    s0, d, c, w = s0[o2], d[o2], c[o2], wait[ok][o2]
    t0 = year_start(year)
    st = t0 + pd.to_timedelta(s0, unit="min")
    out = pd.DataFrame({
        "row": np.arange(1, len(s0) + 1),
        "start": st,
        "end": st + pd.to_timedelta(d, unit="min"),
        "duration_min": d,
        "charger_kw": kw_sorted[c],
        "wrapped": (s0 % 1440 + d) >= 1440,
        "charger_id": order[c] + 1,                     # 1-based position in charger_mix
        "wait_min": w,
    })
    rep = SynthReport(expected=float(lam.sum()), generated=int(len(arr)), kept=int(ok.sum()),
                      lost=int((pick < 0).sum()), waited=int((w > 0).sum()),
                      mean_wait_min=float(w[w > 0].mean()) if (w > 0).any() else 0.0,
                      beyond_year=beyond)
    return out, rep


def sessions_to_csv(sessions: pd.DataFrame, path: str | Path) -> None:
    """Write sessions in the input CSV format (date, arrival_time, end_time,
    charger_kw, charger_id) so a site can be re-run with `chargepark run`."""
    s, e = sessions["start"], sessions["end"]
    pd.DataFrame({
        "date": s.dt.strftime("%Y-%m-%d"),
        "arrival_time": s.dt.strftime("%H:%M"),
        "end_time": e.dt.strftime("%H:%M"),
        "charger_kw": sessions["charger_kw"],
        "charger_id": sessions["charger_id"],
    }).to_csv(path, index=False)


# =============================================================================
# Per-site config
# =============================================================================
def use_cases(path) -> dict[str, str]:
    """site_id -> highway | urban (scripts/classify_sites.py); empty without the file."""
    if not path or not Path(path).exists():
        return {}
    d = pd.read_csv(path, dtype=str)
    return dict(zip(d["site_id"], d["use_case"]))


def cabinets(kws, per_cabinet: int = 2) -> list[float]:
    """Cabinets of a site from its outlet powers: per power class ceil(outlets / per_cabinet)
    cabinets of the class power; outlets of different classes are never paired (Henrik, 2026-12-10)."""
    out = []
    for kw in sorted(set(kws)):
        out += [float(kw)] * -(-sum(k == kw for k in kws) // int(per_cabinet))
    return out


def size_factor(n_cabinets: int, steps) -> float:
    """Simultaneity factor of the step whose min_cabinets is the largest one <= n_cabinets."""
    ok = [s for s in steps if n_cabinets >= int(s["min_cabinets"])]
    if not ok:
        raise ValueError(f"no sites.grid_connection.factors step for {n_cabinets} cabinets")
    return float(max(ok, key=lambda s: int(s["min_cabinets"]))["factor"])


def grid_connection(sc: dict, kws) -> tuple[float, float, list[float], str]:
    """Assumed grid connection (kW) of a site without one in the workbook.

    Base: P = installed cabinet power, cap = MIN(P; MAX(factor(n cabinets) x P; largest cabinet)).
    Sensitivity grid_connection_factor_all: the same factor for every site instead of the factor
    by number of cabinets (same formula, floor at the largest cabinet kept).
    Returns (cap, P, cabinet list, description)."""
    g = sc["grid_connection"]
    cab = cabinets(kws, g["outlets_per_cabinet"])
    p = float(sum(cab))
    fixed = sc.get("grid_connection_factor_all")
    f = float(fixed) if fixed is not None else size_factor(len(cab), g["factors"])
    cap = min(p, max(f * p, max(cab)))
    return cap, p, cab, (f"MIN({p:.0f}; MAX({f:.2f} x {p:.0f}; largest cabinet {max(cab):.0f})) kW, "
                         f"{len(cab)} cabinets" + (", same factor for every site (sensitivity)" if fixed is not None else ""))


def site_config(cfg: dict, site_id: str, site: pd.Series) -> tuple[dict, dict]:
    """Effective config of one site and a dict describing what was assumed."""
    c = copy.deepcopy(cfg)
    sc = cfg["sites"]
    kws = site["chargers"]
    c["site"]["charger_kw"] = float(max(kws))
    use_case = use_cases(sc.get("use_case_file")).get(site_id)
    cap, cab_kw, cab, why = grid_connection(sc, kws)
    if _blank(site.get("grid_connection_kw")):
        cap_src = f"ASSUMPTION {why}"
    else:
        cap = float(site["grid_connection_kw"])
        cap_src = "workbook grid_connection_kw"
    scale = float(sc.get("grid_cap_scale", 1.0))
    if scale != 1.0:
        cap *= scale
        cap_src += f", x{scale:g} (sensitivity)"
    conn = float(cap)
    # dynamic load management (sensitivity): the site draw is limited to a share of the grid
    # connection, never above it (team feedback 2026-12-11)
    dlm = sc.get("dlm_fraction")
    if dlm is not None:
        cap = float(dlm) * conn
        cap_src += f", load management limit {float(dlm):.0%} of the connection (sensitivity)"
    c["site"]["grid_cap_kw"] = float(cap)
    c["sessions"]["year"] = int(site["data_year"])
    gf = c["grid_fees"]
    from .gridfees import component_tariff, model as fee_model
    if fee_model(gf) == "components":       # tariff of the site's grid operator from grid_fees.tariffs_file
        if _blank(site.get("dso_name")):
            raise ValueError(f"{site_id}: dso_name is empty in the site workbook (needed for grid_fees.tariffs_file)")
        t = component_tariff(gf, site["dso_name"], int(site["data_year"]))
        gf.update({k: v for k, v in t.items() if k != "tariff_source"})
        gf["contract_kw"] = float(conn)
    else:
        miss = [k for k in TARIFF_COLS if k not in site.index]
        if miss:
            raise ValueError(f"{site_id}: site workbook misses the grid tariff columns {miss} "
                             f"(grid_fees.model threshold_pair)")
        gf.update({
            "lp_below_eur_per_kw_a": float(site["lp_below_2500h_eur_per_kw_a"]),
            "ap_below_ct_per_kwh": float(site["ap_below_2500h_ct_per_kwh"]),
            "lp_above_eur_per_kw_a": float(site["lp_above_2500h_eur_per_kw_a"]),
            "ap_above_ct_per_kwh": float(site["ap_above_2500h_ct_per_kwh"]),
        })
    gf.update({
        "enabled": True,
        "metering_fee_eur_a": 0.0 if _blank(site.get("metering_fee_eur_a"))
        else float(site["metering_fee_eur_a"]),
    })
    # connection / metering setup (sensitivity): a fee override for all sites,
    # and n metering points per site. n points: metering fee n times and the
    # levy threshold (per metering point) n times; the load is assumed to be
    # split evenly, so the capacity charge (sum of peaks) does not change.
    if sc.get("metering_fee_eur_a") is not None:
        gf["metering_fee_eur_a"] = float(sc["metering_fee_eur_a"])
    n_mp = int(sc.get("metering_points", 1))
    gf["metering_fee_eur_a"] *= n_mp
    if "taxes_levies" in c:
        c["taxes_levies"]["threshold_kwh"] = float(c["taxes_levies"]["threshold_kwh"]) * n_mp
        c["taxes_levies"]["metering_points"] = n_mp      # bands and fixed amounts per metering point
    from .gridfees import validate
    errs = validate(gf)
    if errs:
        raise ValueError(f"{site_id}: " + "; ".join(errs))
    ppa_src = "config (PLACEHOLDER)"
    if not _blank(site.get("ppa_share")):
        c["procurement"]["share_ppa"] = float(site["ppa_share"])
        ppa_src = "workbook"
    if not _blank(site.get("ppa_price_eur_per_mwh")):
        c["procurement"]["ppa_price_eur_mwh"] = float(site["ppa_price_eur_per_mwh"])
        ppa_src = "workbook"
    prof = c["vehicles"].get("soc_profile", "single")
    if prof != "single":
        if use_case not in c["vehicles"]["soc_profiles"][prof]:
            raise ValueError(f"{site_id}: use case {use_case!r} not in vehicles.soc_profiles.{prof}")
        c["vehicles"].update(copy.deepcopy(c["vehicles"]["soc_profiles"][prof][use_case]))
    # independent Monte Carlo streams per site (stable across runs)
    c["montecarlo"]["seed"] = int((int(cfg["montecarlo"]["seed"]) * 1_000_003
                                   + zlib.crc32(site_id.encode())) % 2**32)
    info = {"grid_cap_kw": float(cap), "grid_connection_kw": conn, "grid_cap_source": cap_src, "ppa_source": ppa_src,
            "installed_kw": cab_kw, "n_cabinets": len(cab), "outlet_kw": float(site["outlet_kw"]),
            "n_chargers": len(kws),
            "max_charger_kw": float(max(kws)), "metering_points": n_mp,
            "metering_fee_eur_a": gf["metering_fee_eur_a"], "use_case": use_case, "soc_profile": prof}
    if not _blank(site.get("grid_fee_year")) and int(site["grid_fee_year"]) != int(site["data_year"]):
        info["warning"] = (f"grid_fee_year {int(site['grid_fee_year'])} != data_year "
                           f"{int(site['data_year'])}")
    return c, info


def site_rng(cfg: dict, site_id: str) -> np.random.Generator:
    return np.random.default_rng([int(cfg["sites"]["seed"]), zlib.crc32(site_id.encode())])
