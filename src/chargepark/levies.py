"""Taxes and levies per kWh (Stromsteuer, Paragraph 19 StromNEV surcharge,
offshore grid levy, KWKG levy, concession fee).

Rates are ct/kWh per modeled year in config `taxes_levies.rates`. A component
is either one number (flat) or {up_to, above}: up_to applies to the first
`threshold_kwh` per year per metering point (one site = one metering point),
above to the rest. Energy is grid side (after charger losses). VAT is not
included (assumed recoverable).
"""

from __future__ import annotations


def enabled(cfg: dict) -> bool:
    return bool(cfg.get("taxes_levies", {}).get("enabled", False))


def rates_for_year(cfg: dict, year: int) -> dict:
    rates = cfg["taxes_levies"]["rates"]
    r = rates.get(year, rates.get(str(year)))
    if r is None:
        raise ValueError(f"taxes_levies.rates has no entry for {year} "
                         f"(available: {sorted(map(int, rates))}); add that year's rates to config.yaml")
    return r


def _split(rate) -> tuple[float, float]:
    if isinstance(rate, dict):
        return float(rate["up_to"]), float(rate["above"])
    return float(rate), float(rate)


def levies(energy_kwh: float, cfg: dict, year: int) -> dict[str, float]:
    """EUR per component (levy_<name>_eur) and the total (levies_eur)."""
    t = float(cfg["taxes_levies"]["threshold_kwh"])
    lo, hi = min(energy_kwh, t), max(energy_kwh - t, 0.0)
    out, tot = {}, 0.0
    for name, rate in rates_for_year(cfg, year).items():
        up_to, above = _split(rate)
        c = (up_to * lo + above * hi) / 100.0
        out[f"levy_{name}_eur"] = c
        tot += c
    out["levies_eur"] = tot
    return out


def validate(cfg: dict) -> list[str]:
    tl = cfg.get("taxes_levies")
    if not tl or not tl.get("enabled"):
        return []
    errs = []
    if not tl.get("threshold_kwh", 0) > 0:
        errs.append("taxes_levies.threshold_kwh must be > 0")
    if not tl.get("rates"):
        errs.append("taxes_levies.rates is empty")
    for y, comps in (tl.get("rates") or {}).items():
        for name, rate in comps.items():
            try:
                a, b = _split(rate)
                ok = a >= 0 and b >= 0
            except (KeyError, TypeError, ValueError):
                ok = False
            if not ok:
                errs.append(f"taxes_levies.rates.{y}.{name}: need a number >= 0 or {{up_to, above}}")
    return errs
