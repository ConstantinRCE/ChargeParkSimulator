"""Input check before a run (`python -m chargepark check [--config projects/<name>/config.yaml]`).

Loads the config (with `extends`), the site workbook, the session lists, the price files of
every year needed and builds the configuration of every site exactly as `sites` does (grid
connection, grid tariff, taxes and levies). Prints one line per finding:

  ERROR  the run would stop or give a wrong result; fix before running
  WARN   the run works, but something is missing or still German / a default
  OK     a group of inputs is complete

Exit code 1 if there is any ERROR. Nothing is simulated and nothing is written.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]


class Report:
    def __init__(self, log=print):
        self.log, self.errors, self.warnings = log, 0, 0

    def ok(self, msg):
        self.log(f"OK     {msg}")

    def warn(self, msg):
        self.warnings += 1
        self.log(f"WARN   {msg}")

    def error(self, msg):
        self.errors += 1
        self.log(f"ERROR  {msg}")


def _exists(rep: Report, label: str, path, required=True) -> bool:
    if not path:
        (rep.error if required else rep.warn)(f"{label}: no path in the config")
        return False
    if not Path(path).exists():
        (rep.error if required else rep.warn)(f"{label}: file not found: {path}")
        return False
    return True


def run_check(cfg: dict, log=print) -> int:
    from .gridfees import model as fee_model
    from .io import load_prices
    from .levies import rates_for_year
    from .sites import load_workbook, site_config

    rep = Report(log)
    sc = cfg["sites"]
    c = cfg.get("country") or {}
    rep.log(f"Project: {c.get('name') or 'country not set'}; workbook {sc['workbook']}; results to {cfg['output']['dir']}")
    if not c.get("name"):
        rep.warn("country.name is empty (dashboard wording falls back to neutral text)")

    # ---- site workbook
    if not _exists(rep, "site workbook (sites.workbook)", sc["workbook"]):
        return _end(rep)
    try:
        wb = load_workbook(sc["workbook"])
    except Exception as e:                       # noqa: BLE001 - report every problem as text
        rep.error(f"site workbook: {e}")
        return _end(rep)
    ids = wb.cpo_sites()
    excl = {x.lower() for x in sc.get("exclude_cpos") or []}
    ids = [i for i in ids if str(wb.sites.loc[i, "cpo"]).lower() not in excl]
    rep.ok(f"site workbook: {len(wb.sites)} sites, {len(ids)} in the run "
           f"({', '.join(sorted(wb.sites.loc[ids, 'cpo'].astype(str).unique()))})")
    for msg in wb.issues:
        rep.warn(f"workbook: {msg}")
    years = sorted({int(wb.sites.loc[i, "data_year"]) for i in ids})

    # ---- every site as the run builds it: grid connection, tariff, levies
    bad = 0
    for sid in ids:
        try:
            site_config(cfg, sid, wb.sites.loc[sid])
        except Exception as e:                   # noqa: BLE001
            bad += 1
            rep.error(f"{sid}: {e}")
    if not bad:
        rep.ok(f"site set-up: grid connection, grid tariff ({fee_model(cfg['grid_fees'])}) and taxes for all {len(ids)} sites")

    # ---- use case per site (arrival SOC by use case: base profile or the SOC sensitivity lever)
    from .sites import use_cases
    uc = use_cases(sc.get("use_case_file"))
    profiles = {cfg["vehicles"].get("soc_profile", "single")} | {
        v for prm in (cfg.get("sensitivity") or {}).get("parameters") or []
        if prm.get("path") == "vehicles.soc_profile" for v in prm.get("values") or []}
    profiles.discard("single")
    known = set(next(iter(cfg["vehicles"]["soc_profiles"].values()), {})) if profiles else set()
    miss = [i for i in ids if i not in uc]
    bad_uc = sorted({f"{i}: {uc[i]}" for i in ids if i in uc and known and uc[i] not in known})
    if bad_uc:
        rep.error(f"use case not one of {sorted(known)}: {', '.join(bad_uc)}")
    if miss:
        (rep.error if profiles else rep.warn)(
            f"no use case in sites.use_case_file ({sc.get('use_case_file')}) for {', '.join(miss)}"
            + (f" (needed by the arrival SOC profile(s) {', '.join(sorted(profiles))})" if profiles else ""))
    elif not bad_uc:
        rep.ok(f"use case for all {len(ids)} sites")

    # ---- session lists
    sd = sc.get("session_data") or {}
    if sd.get("enabled") and sd.get("files"):
        missing = [f for f in sd["files"] if not Path(f).exists()]
        for f in missing:
            rep.error(f"session list not found: {f}")
        if not missing:
            try:
                from .metered import load_session_data
                got = load_session_data(cfg)
                without = [i for i in ids if i not in got]
                rep.ok(f"session lists: {len(got)} sites")
                if without:
                    rep.warn(f"no session list (synthetic sessions from the workbook demand sheet): {', '.join(without)}")
            except Exception as e:               # noqa: BLE001
                rep.error(f"session lists: {e}")
    else:
        rep.warn("sites.session_data is off: every site uses synthetic sessions from the workbook demand sheet")

    # ---- prices, taxes and holidays per year
    yc = cfg.get("year_compare") or {}
    all_years = sorted(set(years) | ({int(yc["compare_year"])} if yc.get("compare_year") else set()))
    for y in all_years:
        try:
            if y in years:                       # simulated year: the whole year is needed
                p, prep = load_prices(cfg, y)
                rep.ok(f"{y}: day-ahead prices, {len(p):,} quarter hours (whole year, simulation)")
            else:                                # compare year only: the year_compare window
                from .yearcompare import load_prices as window_prices, window
                p = window_prices(cfg, window(cfg, y))
                rep.ok(f"{y}: day-ahead prices, {len(p):,} quarter hours (year comparison window "
                       f"{yc['window']['start']} to {yc['window']['end']})")
        except Exception as e:                   # noqa: BLE001
            rep.error(f"{y}: day-ahead prices: {e}")
        if (cfg.get("taxes_levies") or {}).get("enabled"):
            try:
                rates_for_year(cfg, y)
            except Exception as e:               # noqa: BLE001
                rep.error(str(e))
        if y in years and not ((c.get("holidays") or {}).get(y) or (c.get("holidays") or {}).get(str(y))):
            rep.warn(f"{y}: no public holidays in country.holidays (average weekday chart treats every weekday as working day)")
        pv = (cfg.get("sourcing") or {}).get("pv_profile")
        uses_pv = any(s.get("ppa_profile") == "pv" for s in ((cfg.get("sourcing") or {}).get("strategies") or {}).values())
        if pv and uses_pv:
            _exists(rep, f"{y}: solar profile for the PPA strategies (sourcing.pv_profile)", pv.replace("{year}", str(y)))

    # ---- year comparison inputs
    if yc.get("compare_year"):
        if fee_model(cfg["grid_fees"]) == "threshold_pair":
            _exists(rep, "year_compare.grid_fees_file", yc.get("grid_fees_file"))

    # ---- dashboard inputs
    d = cfg.get("dashboard") or {}
    _exists(rep, "dashboard map (dashboard.map)", d.get("map"), required=False)
    if _exists(rep, "site coordinates (dashboard.coordinates)", d.get("coordinates"), required=False):
        co = pd.read_csv(d["coordinates"])
        miss = [i for i in ids if "site_id" in co and i not in set(co["site_id"])]
        if miss:
            rep.warn(f"no coordinates (not on the map): {', '.join(miss)}")
    if not (cfg.get("sensitivity") or {}).get("reported_cost_shares"):
        rep.warn("no sensitivity.reported_cost_shares: the provided cost split check is left out")
    return _end(rep)


def _end(rep: Report) -> int:
    rep.log(f"\n{rep.errors} error(s), {rep.warnings} warning(s)."
            + (" Fix the errors before running." if rep.errors else " Ready to run."))
    return 1 if rep.errors else 0
