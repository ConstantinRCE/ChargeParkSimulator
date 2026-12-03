"""Metered session lists from the CPOs (config `sites.session_data`).

A site with a metered session list uses it instead of the synthetic sessions
built from Charging Radar: real start time and plug-in time per session. There
is still no energy per session, so vehicles and arrival SOC stay Monte Carlo.

File layout (xlsx first sheet or csv, one row per session): Site, Charging Session,
Start Date (DD.MM.YYYY), Start Time (HH:MM), Duration (HH:MM, or a timedelta
for sessions of 24 h and more). Files with one site have no Site column: the
file name (without extension) is the site name. Site names map to site ids via
`sites.session_data.site_names`.

Charger: the files have no charger id, so each session takes the fastest
charger free at its real start time. When all chargers are busy (more sessions
at once than chargers in charger_mix, e.g. outlets added during the year), a
recorded session is kept on the charger that frees first and counted as over
capacity: it happened, so it is not dropped. Sessions added as copies (filled
months raised to the Charging Radar level, demand_scale above 1) are modelled:
like synthetic sessions they wait up to chargers.max_wait_min for a free charger,
else they are lost (since 2026-12-03; before, copies could charge on a busy charger).

Low months (config `sites.session_data.fill_gaps`, same threshold as Charging
Radar: below sites.demand.gap_threshold x the site's median sessions per day over
months with sessions) and months listed in `replace_months` (user decisions) are
rebuilt from real metered days: every day of the month takes the sessions of a
random day of the same type (weekday / weekend) from the donor months (nearest
valid month before and after, or the listed months), with their real start times
of day and plug-in times. Months without any session (site opened during the year)
are rebuilt the same way with `fill_empty_months`, else they stay not open. Days before
the site's first session are never donors. With `opening_level_from_demand`, the filled
months before the first month with usable data (site not yet open) keep the start and
plug-in times of the donor days but take their number of sessions from the site's
Charging Radar month in the demand sheet (after its own gap cleaning): for sites that
opened during 2025 that is the same calendar month of the later CR window, not the
ramp-up months right after the opening.
"""
from __future__ import annotations

import datetime as dt
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .io import year_minutes, year_start
from .sites import _nearest_valid

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass
class MeteredReport:
    rows: int                # rows of this site in the file
    outside_year: int        # start outside the modelled year (dropped)
    clipped_long: int        # plug-in time above max_duration_min (clipped)
    over_capacity: int       # started while all chargers were busy (kept)
    scaled_from: int         # sessions before demand_scale (= kept when scale is 1)
    kept: int                # sessions simulated
    source: str              # file name
    # same fields as SynthReport, so batch / dashboard code reads either
    lost: int = 0
    waited: int = 0
    mean_wait_min: float = 0.0
    beyond_year: int = 0
    months: pd.DataFrame | None = None   # month, sessions_metered (per day), status, filled_from

    @property
    def expected(self) -> float:
        return float(self.kept)

    @property
    def generated(self) -> int:
        return self.kept

    def __str__(self) -> str:
        s = (f"metered sessions ({self.source}): {self.rows:,} rows, kept {self.kept:,}, "
             f"plug-in time clipped {self.clipped_long:,}, over charger capacity {self.over_capacity:,}")
        if self.months is not None:
            f = self.months[self.months["status"].isin(["gap_filled", "replaced"])]
            if len(f):
                s += ", months rebuilt from metered days of other months: " + "; ".join(
                    f"{MONTHS[m - 1]} ({st}, from {src})" for m, st, src in zip(f["month"], f["status"], f["filled_from"]))
        if self.outside_year:
            s += f", outside year {self.outside_year:,}"
        if self.scaled_from != self.kept:
            s += f", scaled from {self.scaled_from:,} (demand_scale)"
        return s


def _minutes(v) -> float:
    if isinstance(v, dt.time):
        return v.hour * 60 + v.minute + v.second / 60
    if isinstance(v, dt.timedelta):
        return v.total_seconds() / 60
    if isinstance(v, (int, float)):            # Excel day fraction
        return float(v) * 1440
    v = str(v).strip()
    if v.count(":") == 1:                      # HH:MM
        v += ":00"
    t = pd.to_timedelta(v)
    return t.total_seconds() / 60


def read_session_file(path: str | Path) -> pd.DataFrame:
    """-> site_name, start (Timestamp), duration_min (float)."""
    if str(path).lower().endswith(".csv"):
        df = pd.read_csv(path, dtype=str)
        df.columns = [str(c).strip() for c in df.columns]
    else:
        from python_calamine import CalamineWorkbook
        rows = CalamineWorkbook.from_path(str(path)).get_sheet_by_index(0).to_python()
        df = pd.DataFrame(rows[1:], columns=[str(c).strip() for c in rows[0]])
    if "Site" not in df.columns:                # one file per site
        df["Site"] = Path(path).stem
    need = {"Start Date", "Start Time", "Duration"}
    if not need <= set(df.columns):
        raise ValueError(f"{path}: columns {sorted(need - set(df.columns))} missing")
    df = df[df["Site"].astype(str).str.strip() != ""]
    date = df["Start Date"].map(lambda v: pd.Timestamp(v) if isinstance(v, (dt.date, dt.datetime))
                                else pd.to_datetime(str(v), format="%d.%m.%Y"))
    start = date + pd.to_timedelta(df["Start Time"].map(_minutes), unit="min")
    return pd.DataFrame({"site_name": df["Site"].astype(str).str.strip().to_numpy(),
                         "start": start.to_numpy(),
                         "duration_min": df["Duration"].map(_minutes).to_numpy(float)})


def load_session_data(cfg: dict) -> dict[str, tuple[pd.DataFrame, str]]:
    """site_id -> (sessions of that site, file name). Empty when disabled."""
    sd = cfg["sites"].get("session_data") or {}
    if not sd.get("enabled") or not sd.get("files"):
        return {}
    names = {str(k): str(v) for k, v in (sd.get("site_names") or {}).items()}
    out = {}
    for f in sd["files"]:
        df = read_session_file(f)
        unknown = sorted(set(df["site_name"]) - set(names))
        if unknown:
            raise ValueError(f"{Path(f).name}: site names without a site id in "
                             f"sites.session_data.site_names: {unknown}")
        for name, g in df.groupby("site_name"):
            sid = names[name]
            if sid in out:
                raise ValueError(f"{sid}: session data in more than one file / site name")
            out[sid] = (g.drop(columns="site_name").reset_index(drop=True), Path(f).name)
    return out


def _scale(start_min: np.ndarray, dur: np.ndarray, scale: float, year: int,
           rng: np.random.Generator, copy: np.ndarray | None = None):
    """demand_scale on metered data. Below 1: each session kept with probability scale.
    Above 1: every session kept, plus Poisson(scale - 1) copies, each on a random day of the
    same month at the same time of day. -> start, duration, copy mask (copies queue for a
    free charger; see metered_sessions)."""
    copy = np.zeros(len(start_min), bool) if copy is None else copy
    if scale <= 1.0:
        k = rng.random(len(start_min)) < scale
        return start_min[k], dur[k], copy[k]
    n = rng.poisson(scale - 1.0, len(start_min))
    idx = np.repeat(np.arange(len(start_min)), n)
    t0 = year_start(year)
    st = t0 + pd.to_timedelta(start_min[idx], unit="min")
    month_start = st.to_period("M").to_timestamp()
    dim = st.days_in_month.to_numpy()
    day = rng.integers(0, dim)
    tod = (start_min[idx] % 1440)
    new = ((month_start - t0) // pd.Timedelta(minutes=1)).to_numpy() + day * 1440 + tod
    return (np.concatenate([start_min, new.astype(np.int64)]), np.concatenate([dur, dur[idx]]),
            np.concatenate([copy, np.ones(len(idx), bool)]))


def fill_months(s: np.ndarray, d: np.ndarray, year: int, sc: dict, site_id: str,
                level: np.ndarray | None = None, return_copies: bool = False):
    """Rebuild low months and replace_months from metered days of donor months.
    s: start minute of the year, d: plug-in minutes; level: Charging Radar sessions per
    day per month (demand sheet, cleaned), used for the months before opening when
    `opening_level_from_demand` is set. -> s, d (sorted), months table (and with return_copies
    a mask of the sessions added as copies to reach that level)."""
    sd = sc.get("session_data") or {}
    t0 = year_start(year)
    first = pd.date_range(t0, periods=12, freq="MS")
    days = first.days_in_month.to_numpy()
    mday = np.concatenate([[0], np.cumsum(days)])            # first day index of each month
    o = np.lexsort((d, s))
    s, d = s[o], d[o]
    day = s // 1440
    month = np.searchsorted(mday, day, side="right") - 1
    n = np.bincount(month, minlength=12)
    per_day = n / days
    status = np.where(n > 0, "ok", "not_open").astype(object)
    rep = (sd.get("replace_months") or {}).get(site_id) or {}
    if sd.get("fill_gaps", False) and (n > 0).any():
        med = float(np.median(per_day[n > 0]))
        status[(n > 0) & (per_day < float(sc["demand"]["gap_threshold"]) * med)] = "gap_filled"
    if sd.get("fill_empty_months", False) and (n > 0).any():
        status[n == 0] = "gap_filled"
    for m in rep.get("months", []):
        status[int(m) - 1] = "replaced"
    valid = status == "ok"
    donors = {}
    for i in np.flatnonzero(status == "gap_filled"):
        nb = _nearest_valid(per_day, valid, i)
        if not nb:
            raise ValueError(f"{site_id}: no valid metered month to fill month {i + 1}")
        donors[i] = nb
    for m in rep.get("months", []):
        donors[int(m) - 1] = [int(f) - 1 for f in rep["from"]]
        if not all(valid[j] for j in donors[int(m) - 1]):
            raise ValueError(f"{site_id}: replace_months donor months {rep['from']} must be valid months")
    first_ok = int(np.flatnonzero(valid)[0]) if valid.any() else 12
    opening = set()
    if sd.get("opening_level_from_demand", False) and level is not None:
        opening = {i for i in donors if i < first_ok and status[i] == "gap_filled"
                   and np.isfinite(level[i]) and level[i] > 0}
    info = pd.DataFrame({"month": range(1, 13), "sessions_metered": per_day, "status": status,
                         "filled_from": [" and ".join(MONTHS[j] for j in donors[i]) if i in donors else ""
                                         for i in range(12)],
                         "level_from": ["Charging Radar" if i in opening else "" for i in range(12)]})
    if not donors:
        return (s, d, info, np.zeros(len(s), bool)) if return_copies else (s, d, info)
    rng = np.random.default_rng([int(sc["seed"]), zlib.crc32(site_id.encode()), 2])
    weekend = pd.date_range(t0, periods=int(mday[-1]), freq="D").day_of_week.to_numpy() >= 5
    lo = np.searchsorted(day, np.arange(mday[-1]), side="left")
    hi = np.searchsorted(day, np.arange(mday[-1]), side="right")
    keep = ~np.isin(month, list(donors))
    new_s, new_d, new_c = [s[keep]], [d[keep]], [np.zeros(int(keep.sum()), bool)]
    for i, nb in sorted(donors.items()):
        cand = np.concatenate([np.arange(mday[j], mday[j + 1]) for j in nb])
        cand = cand[cand >= day[0]]                          # not before the first session
        ms, md = [], []
        for t in range(mday[i], mday[i + 1]):
            pool = cand[weekend[cand] == weekend[t]]
            src = rng.choice(pool if pool.size else cand)
            ms.append(t * 1440 + s[lo[src]:hi[src]] % 1440)
            md.append(d[lo[src]:hi[src]])
        ms, md = np.concatenate(ms), np.concatenate(md)
        mc = np.zeros(len(ms), bool)
        if i in opening:                                     # count from Charging Radar
            target = int(round(level[i] * days[i]))
            if target < len(ms):
                k = np.sort(rng.choice(len(ms), target, replace=False))
                ms, md, mc = ms[k], md[k], mc[k]
            elif target > len(ms) and len(ms):
                k = rng.integers(0, len(ms), target - len(ms))   # copies on a random day of the
                ds = ms[k] // 1440                               # same type in the month
                tday = np.empty(len(k), np.int64)
                for wk in (False, True):
                    sel = weekend[ds] == wk
                    tgt = np.arange(mday[i], mday[i + 1])
                    tgt = tgt[weekend[tgt] == wk] if (weekend[tgt] == wk).any() else tgt
                    tday[sel] = rng.choice(tgt, int(sel.sum()))
                ms = np.concatenate([ms, tday * 1440 + ms[k] % 1440])
                md = np.concatenate([md, md[k]])
                mc = np.concatenate([mc, np.ones(len(k), bool)])
        new_s.append(ms)
        new_d.append(md)
        new_c.append(mc)
    s, d, c = np.concatenate(new_s), np.concatenate(new_d), np.concatenate(new_c)
    o = np.lexsort((d, s))
    return (s[o], d[o], info, c[o]) if return_copies else (s[o], d[o], info)


def metered_sessions(site: pd.Series, raw: pd.DataFrame, source: str, year: int, cfg: dict,
                     site_id: str, level: np.ndarray | None = None) -> tuple[pd.DataFrame, MeteredReport]:
    """Sessions in the format of synth_sessions (charger_id, wait_min = 0). level: Charging
    Radar sessions per day per month (see fill_months)."""
    sc = cfg["sites"]
    md = float(sc["session_data"].get("max_duration_min", sc["duration"]["max_min"]))
    t0 = year_start(year)
    n_min = year_minutes(year)
    s = ((pd.DatetimeIndex(raw["start"]) - t0) // pd.Timedelta(minutes=1)).to_numpy(np.int64)
    inside = (s >= 0) & (s < n_min)
    d = raw["duration_min"].to_numpy(float)[inside]
    s = s[inside]
    clipped = int((d > md).sum())
    d = np.clip(np.rint(d), 1, md).astype(np.int64)
    s, d, months, copy_ = fill_months(s, d, year, sc, site_id, level, return_copies=True)
    rows_in_year = len(s)
    scale = float(sc.get("demand_scale", 1.0))
    if scale != 1.0:
        rng = np.random.default_rng([int(sc["seed"]), zlib.crc32(site_id.encode()), 1])
        s, d, copy_ = _scale(s, d, scale, year, rng, copy_)
        s = np.clip(s, 0, n_min - 1)
    o = np.lexsort((d, s))
    s, d, copy_ = s[o], d[o], copy_[o]
    max_wait = int(sc["chargers"]["max_wait_min"])

    kws = np.asarray(site["chargers"], float)
    order = np.argsort(-kws, kind="stable")              # fastest first
    kw_sorted = kws[order]
    free_at = np.zeros(len(kws), np.int64)
    pick = np.full(len(s), -1, np.int64)
    over = lost = waited = 0
    wait = np.zeros(len(s), np.int64)
    for i in range(len(s)):
        free = np.flatnonzero(free_at <= s[i])
        if free.size:
            c = free[0]
        elif copy_[i]:                                   # copy (filled level, demand_scale): queue
            c = int(np.argmin(free_at))
            w = int(free_at[c] - s[i])
            if w > max_wait:
                lost += 1
                continue
            wait[i] = w
            waited += 1
            s[i] = free_at[c]
        else:                                            # recorded session: it happened, keep it
            c = int(np.argmin(free_at))
            over += 1
        pick[i] = c
        free_at[c] = max(free_at[c], s[i]) + d[i]
    kept_ = pick >= 0
    s, d, pick, wait = s[kept_], d[kept_], pick[kept_], wait[kept_]
    o = np.argsort(s, kind="stable")
    s, d, pick, wait = s[o], d[o], pick[o], wait[o]
    s = np.minimum(s, n_min - 1)
    st = t0 + pd.to_timedelta(s, unit="min")
    out = pd.DataFrame({
        "row": np.arange(1, len(s) + 1),
        "start": st,
        "end": st + pd.to_timedelta(d, unit="min"),
        "duration_min": d,
        "charger_kw": kw_sorted[pick],
        "wrapped": (s % 1440 + d) >= 1440,
        "charger_id": order[pick] + 1,
        "wait_min": wait,
    })
    rep = MeteredReport(rows=len(raw), outside_year=int((~inside).sum()), clipped_long=clipped,
                        over_capacity=over, scaled_from=rows_in_year, kept=len(s), source=source,
                        lost=lost, waited=waited, mean_wait_min=float(wait[wait > 0].mean()) if waited else 0.0,
                        months=months)
    return out, rep


def metered_monthly(sessions: pd.DataFrame, cr_monthly: pd.DataFrame | None, year: int,
                    months: pd.DataFrame | None = None) -> pd.DataFrame:
    """Monthly table in the layout of SiteDemand.monthly: *_used from the sessions
    simulated (per calendar day), *_in from the Charging Radar demand sheet;
    with `months` (MeteredReport.months) also sessions_metered (as in the file),
    status gap_filled / replaced and filled_from."""
    m = sessions["start"].dt.month
    days = pd.Series(pd.date_range(year_start(year), periods=12, freq="MS").days_in_month,
                     index=range(1, 13))
    n = m.value_counts().reindex(range(1, 13), fill_value=0)
    dur = sessions.groupby(m)["duration_min"].mean().reindex(range(1, 13))
    t = pd.DataFrame({"day_type": "all", "month": range(1, 13)})
    if cr_monthly is not None and len(cr_monthly):
        cr = cr_monthly[cr_monthly["day_type"] == cr_monthly["day_type"].iloc[0]].set_index("month")
        t["sessions_in"] = t["month"].map(cr["sessions_in"]).to_numpy()
        t["duration_in"] = t["month"].map(cr["duration_in"]).to_numpy()
    else:
        t["sessions_in"] = np.nan
        t["duration_in"] = np.nan
    t["sessions_used"] = (n / days).to_numpy()
    t["duration_used"] = dur.to_numpy()
    t["median_sessions"] = float(np.median(t["sessions_used"]))
    t["status"] = np.where(n.to_numpy() > 0, "ok", "not_open")
    if months is not None:
        mi = months.set_index("month").reindex(range(1, 13))
        t["sessions_metered"] = mi["sessions_metered"].to_numpy()
        t["status"] = mi["status"].to_numpy()
        t["filled_from"] = mi["filled_from"].fillna("").to_numpy()
        if "level_from" in mi:
            t["level_from"] = mi["level_from"].fillna("").to_numpy()
    t["source"] = "metered"
    return t


def sessions_note(cfg: dict) -> str:
    """One line on where the sessions come from, for reports and plot notes."""
    sd = cfg.get("sites", {}).get("session_data") or {}
    n = len(sd.get("site_names") or {}) if sd.get("enabled") and sd.get("files") else 0
    if not n:
        return "Sessions SYNTHETIC from Charging Radar"
    return f"Sessions METERED for {n} sites (CPO session lists), any other site SYNTHETIC from Charging Radar"
