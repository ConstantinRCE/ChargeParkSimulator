"""Network fees (Netzentgelte) for a load-metered (RLM) connection.

German DSO tariffs have two price pairs, chosen by the annual full-load hours
(Benutzungsdauer) h = annual energy / annual peak 15-min load:

  h <  threshold_h (2500)  low capacity price, high energy price
  h >= threshold_h         high capacity price, low energy price

  fee = capacity price (EUR/kW/a) x peak 15-min kW
      + energy price (ct/kWh) / 100 x annual kWh
      + metering fee (EUR/a)

Energy and peak are grid side (after charger losses). Only network fees;
concession fee, levies and taxes are in levies.py. No VAT.
A site that opens during the year is billed on its partial-year energy with
the full annual capacity price (no pro rata), which is a simplification.
"""

from __future__ import annotations

import math

TARIFF_KEYS = ("lp_below_eur_per_kw_a", "ap_below_ct_per_kwh",
               "lp_above_eur_per_kw_a", "ap_above_ct_per_kwh")


def enabled(cfg: dict) -> bool:
    return bool(cfg.get("grid_fees", {}).get("enabled", False))


def grid_fee(energy_kwh: float, peak_kw: float, gf: dict) -> dict[str, float]:
    """Annual network fee for one energy / peak pair. gf = cfg["grid_fees"]."""
    h = energy_kwh / peak_kw if peak_kw > 0 else 0.0
    above = h >= gf["threshold_h"]
    lp = gf["lp_above_eur_per_kw_a"] if above else gf["lp_below_eur_per_kw_a"]
    ap = gf["ap_above_ct_per_kwh"] if above else gf["ap_below_ct_per_kwh"]
    c_cap = lp * peak_kw
    c_en = ap / 100.0 * energy_kwh
    c_met = float(gf.get("metering_fee_eur_a") or 0.0)
    return {
        "full_load_hours": h,
        "tariff_above_threshold": bool(above),
        "grid_fee_capacity_eur": c_cap,
        "grid_fee_energy_eur": c_en,
        "grid_fee_metering_eur": c_met,
        "grid_fee_eur": c_cap + c_en + c_met,
    }


def validate(gf: dict) -> list[str]:
    errs = []
    for k in TARIFF_KEYS:
        v = gf.get(k)
        if v is None or (isinstance(v, float) and math.isnan(v)) or v < 0:
            errs.append(f"grid_fees.{k} must be a number >= 0 (got {v!r})")
    if not gf.get("threshold_h", 0) > 0:
        errs.append("grid_fees.threshold_h must be > 0")
    return errs
