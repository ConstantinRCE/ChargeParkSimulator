"""Network fees (grid fees) for a load-metered connection. Two tariff models, chosen by
`grid_fees.model` in config.yaml:

threshold_pair (Germany, default): German DSO tariffs have two price pairs, chosen by the
annual full-load hours (Benutzungsdauer) h = annual energy / annual peak 15-min load:

  h <  threshold_h (2500)  low capacity price, high energy price
  h >= threshold_h         high capacity price, low energy price

  fee = capacity price (EUR/kW/a) x peak 15-min kW
      + energy price (ct/kWh) / 100 x annual kWh
      + metering fee (EUR/a)

  Tariffs per site from the site workbook (columns lp_below_2500h_eur_per_kw_a,
  ap_below_2500h_ct_per_kwh, lp_above_2500h_eur_per_kw_a, ap_above_2500h_ct_per_kwh).

components (generic, any country): every component is optional (0 = not charged):

  fee = fixed_eur_a
      + peak_eur_per_kw_a        x annual peak 15-min kW
      + contract_eur_per_kw_a    x contracted capacity kW (= the site's grid connection)
      + monthly_peak_eur_per_kw_month x sum of the 12 monthly peak 15-min kW
      + energy_ct_per_kwh / 100  x annual kWh

  Tariffs per grid operator from `grid_fees.tariffs_file` (CSV, one row per dso_name and
  year, the columns above; template in projects/_template/grid_tariffs.csv). The site
  workbook's dso_name picks the row.

Energy and peak are grid side (after charger losses). Only network fees; taxes and levies
are in levies.py. No VAT. A site that opens during the year is billed on its partial-year
energy with the full annual prices (no pro rata), which is a simplification.
"""

from __future__ import annotations

import math

import numpy as np

TARIFF_KEYS = ("lp_below_eur_per_kw_a", "ap_below_ct_per_kwh",
               "lp_above_eur_per_kw_a", "ap_above_ct_per_kwh")
COMPONENT_KEYS = ("fixed_eur_a", "peak_eur_per_kw_a", "contract_eur_per_kw_a",
                  "monthly_peak_eur_per_kw_month", "energy_ct_per_kwh")
MODELS = ("threshold_pair", "components")


def enabled(cfg: dict) -> bool:
    return bool(cfg.get("grid_fees", {}).get("enabled", False))


def model(gf: dict) -> str:
    return gf.get("model") or "threshold_pair"


def monthly_peaks(kw_15min, timestamps) -> np.ndarray:
    """Highest 15-min kW of every calendar month present in timestamps (array per month)."""
    s = np.asarray(kw_15min, float)
    m = np.asarray(getattr(timestamps, "month", timestamps))
    return np.array([s[m == k].max() for k in np.unique(m)])


def grid_fee(energy_kwh: float, peak_kw: float, gf: dict, monthly_peaks_kw=None,
             contract_kw: float | None = None) -> dict[str, float]:
    """Annual network fee for one energy / peak pair. gf = the site's cfg["grid_fees"].
    monthly_peaks_kw and contract_kw are used only by the components model."""
    h = energy_kwh / peak_kw if peak_kw > 0 else 0.0
    c_met = float(gf.get("metering_fee_eur_a") or 0.0)
    if model(gf) == "components":
        g = lambda k: float(gf.get(k) or 0.0)
        mp = float(np.sum(monthly_peaks_kw)) if monthly_peaks_kw is not None else 12 * peak_kw
        c_cap = (g("peak_eur_per_kw_a") * peak_kw + g("contract_eur_per_kw_a") * float(contract_kw or 0.0)
                 + g("monthly_peak_eur_per_kw_month") * mp)
        c_en = g("energy_ct_per_kwh") / 100.0 * energy_kwh
        c_met += g("fixed_eur_a")
        above = False
    else:
        above = h >= gf["threshold_h"]
        lp = gf["lp_above_eur_per_kw_a"] if above else gf["lp_below_eur_per_kw_a"]
        ap = gf["ap_above_ct_per_kwh"] if above else gf["ap_below_ct_per_kwh"]
        c_cap = lp * peak_kw
        c_en = ap / 100.0 * energy_kwh
    return {
        "full_load_hours": h,
        "tariff_above_threshold": bool(above),
        "grid_fee_capacity_eur": c_cap,
        "grid_fee_energy_eur": c_en,
        "grid_fee_metering_eur": c_met,
        "grid_fee_eur": c_cap + c_en + c_met,
    }


def _bad(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v)) or not isinstance(v, (int, float))


def validate(gf: dict, site_level: bool = True) -> list[str]:
    """site_level=False: the config section only (tariffs are filled per site later)."""
    errs = []
    m = model(gf)
    if m not in MODELS:
        return [f"grid_fees.model must be one of {MODELS} (got {m!r})"]
    if m == "components":
        if not site_level:
            if not gf.get("tariffs_file"):
                errs.append("grid_fees.tariffs_file is needed for model 'components'")
            return errs
        for k in COMPONENT_KEYS:
            v = gf.get(k, 0.0)
            if _bad(v) or (k != "fixed_eur_a" and v < 0):
                errs.append(f"grid_fees.{k} must be a number{' >= 0' if k != 'fixed_eur_a' else ''} (got {v!r})")
        return errs
    if site_level:
        for k in TARIFF_KEYS:
            v = gf.get(k)
            if _bad(v) or v < 0:
                errs.append(f"grid_fees.{k} must be a number >= 0 (got {v!r})")
    if not gf.get("threshold_h", 0) > 0:
        errs.append("grid_fees.threshold_h must be > 0")
    return errs


_TARIFF_CACHE: dict[str, "object"] = {}


def component_tariff(gf: dict, dso: str, year: int) -> dict:
    """Tariff row of a grid operator and year from grid_fees.tariffs_file (components model).
    A row with an empty year applies to every year without its own row."""
    import pandas as pd
    path = gf["tariffs_file"]
    if path not in _TARIFF_CACHE:
        t = pd.read_csv(path, comment="#")
        t.columns = [str(c).strip() for c in t.columns]
        miss = [c for c in ("dso_name",) + COMPONENT_KEYS if c not in t.columns]
        if miss:
            raise ValueError(f"{path}: columns {miss} missing (template: projects/_template/grid_tariffs.csv)")
        t["dso_name"] = t["dso_name"].astype(str).str.strip()
        _TARIFF_CACHE[path] = t
    t = _TARIFF_CACHE[path]
    rows = t[t["dso_name"] == str(dso).strip()]
    if rows.empty:
        raise ValueError(f"{path}: no tariff row for grid operator {dso!r}")
    if "year" in rows:
        exact = rows[rows["year"].astype(str).str.replace(r"\.0$", "", regex=True) == str(year)]
        rows = exact if len(exact) else rows[rows["year"].isna()]
        if rows.empty:
            raise ValueError(f"{path}: no tariff row for {dso!r} in {year} (and none without a year)")
    r = rows.iloc[0]
    out = {k: (0.0 if pd.isna(r[k]) else float(r[k])) for k in COMPONENT_KEYS}
    out["tariff_source"] = "" if "source" not in r or pd.isna(r["source"]) else str(r["source"])
    return out
