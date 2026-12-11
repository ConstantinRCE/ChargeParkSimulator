"""Taxes and levies (Germany: Stromsteuer, Paragraph 19 StromNEV surcharge, offshore grid
levy, KWKG levy, concession fee; other countries: whatever config lists).

Rates per modeled year in config `taxes_levies.rates`, one entry per component:
  number                      ct/kWh on all energy (flat)
  {up_to, above}              ct/kWh: up_to on the first `threshold_kwh` per year per
                              metering point (one site = one metering point), above on the rest
  {bands: [[kwh, ct], ...]}   ct/kWh by consumption band: each pair = upper limit of the band
                              (kWh per year per metering point, cumulative) and its rate; the
                              last band has kWh null (no limit). E.g. a tiered energy tax.
  {fixed_eur_a: x}            EUR per year per metering point, independent of energy; may be
                              negative (e.g. a tax credit per connection)
Display names in `taxes_levies.labels` (name -> label). Energy is grid side (after charger
losses). VAT is not included (assumed recoverable).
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


def _banded(kwh: float, bands, scale: float) -> float:
    """EUR of a banded rate: band limits (kWh) x scale (metering points)."""
    eur, lo = 0.0, 0.0
    for up, ct in bands:
        hi = float("inf") if up is None else float(up) * scale
        if kwh > lo:
            eur += (min(kwh, hi) - lo) * float(ct) / 100.0
        lo = hi
    return eur


def component_eur(rate, energy_kwh: float, threshold_kwh: float, metering_points: float = 1.0) -> float:
    if isinstance(rate, dict) and "bands" in rate:
        return _banded(energy_kwh, rate["bands"], metering_points)
    if isinstance(rate, dict) and "fixed_eur_a" in rate:
        return float(rate["fixed_eur_a"]) * metering_points
    up_to, above = _split(rate)
    lo, hi = min(energy_kwh, threshold_kwh), max(energy_kwh - threshold_kwh, 0.0)
    return (up_to * lo + above * hi) / 100.0


def rate_text(rate, threshold_kwh: float) -> str:
    """One tax or levy as text, e.g. '1.558/0.050 ct/kWh (above 1 GWh)'."""
    if isinstance(rate, dict) and "bands" in rate:
        return "ct/kWh by band " + ", ".join(f"{c:g}" + ("" if u is None else f" to {u / 1e3:,.0f} MWh")
                                            for u, c in rate["bands"])
    if isinstance(rate, dict) and "fixed_eur_a" in rate:
        return f"{float(rate['fixed_eur_a']):,.2f} EUR a year"
    if isinstance(rate, dict):
        return f"{rate['up_to']}/{rate['above']} ct/kWh (above {threshold_kwh / 1e6:g} GWh)"
    return f"{rate} ct/kWh"


def levies(energy_kwh: float, cfg: dict, year: int) -> dict[str, float]:
    """EUR per component (levy_<name>_eur) and the total (levies_eur)."""
    tl = cfg["taxes_levies"]
    t, n = float(tl["threshold_kwh"]), float(tl.get("metering_points", 1))
    out, tot = {}, 0.0
    for name, rate in rates_for_year(cfg, year).items():
        c = component_eur(rate, energy_kwh, t, n)
        out[f"levy_{name}_eur"] = c
        tot += c
    out["levies_eur"] = tot
    return out


def label(cfg: dict, name: str) -> str:
    return ((cfg.get("taxes_levies") or {}).get("labels") or {}).get(name) or name.replace("_", " ")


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
                if isinstance(rate, dict) and "bands" in rate:
                    bd = rate["bands"]
                    ups = [u for u, _ in bd[:-1]]
                    ok = (len(bd) >= 1 and bd[-1][0] is None and all(u is not None for u in ups)
                          and ups == sorted(ups) and all(float(c) >= 0 for _, c in bd))
                elif isinstance(rate, dict) and "fixed_eur_a" in rate:
                    float(rate["fixed_eur_a"]); ok = True
                else:
                    a, b = _split(rate)
                    ok = a >= 0 and b >= 0
            except (KeyError, TypeError, ValueError, IndexError):
                ok = False
            if not ok:
                errs.append(f"taxes_levies.rates.{y}.{name}: need a number >= 0, {{up_to, above}}, "
                            "{bands: [[kWh, ct], ..., [null, ct]]} (limits rising) or {fixed_eur_a: x}")
    return errs
