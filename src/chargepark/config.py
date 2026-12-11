"""Load and validate config.yaml."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

LM_MODES = {"equal_share": 0, "proportional": 1, "fifo": 2}
PROCUREMENT_MODES = ("da_only", "forecast", "fixed_split")
MODES_NEEDING_ID = ("forecast", "fixed_split")

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config.yaml"


class ConfigError(ValueError):
    pass


def deep_merge(base: dict, override: dict) -> dict:
    """Return a copy of base with override merged in (dicts merged recursively,
    everything else replaced)."""
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path: str | Path | None = None, overrides: dict | None = None) -> dict[str, Any]:
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if overrides:
        cfg = deep_merge(cfg, overrides)
    validate_config(cfg)
    # relative data paths are relative to the config file's directory
    base = path.resolve().parent

    def absolute(p):
        return p if (p is None or Path(p).is_absolute()) else str(base / p)

    for prod in ("da", "id"):
        cfg["prices"][prod]["path"] = absolute(cfg["prices"][prod]["path"])
    for src in ("fastned", "evkx"):
        cfg["curves"][src]["dir"] = absolute(cfg["curves"][src]["dir"])
    r = cfg["representatives"]
    r["output_dir"] = absolute(r["output_dir"])
    r["weights_csv"] = absolute(r["weights_csv"])
    cfg["output"]["dir"] = absolute(cfg["output"]["dir"])
    cfg["vehicles"]["departure_file"] = absolute(cfg["vehicles"].get("departure_file"))
    if "sites" in cfg:
        cfg["sites"]["workbook"] = absolute(cfg["sites"]["workbook"])
        cfg["sites"]["use_case_file"] = absolute(cfg["sites"].get("use_case_file"))
        sd = cfg["sites"].get("session_data")
        if sd and sd.get("files"):
            sd["files"] = [absolute(f) for f in sd["files"]]
    sc = cfg.get("sourcing")
    if sc and sc.get("pv_profile"):
        sc["pv_profile"] = absolute(sc["pv_profile"])
    if "dashboard" in cfg:
        for k in ("map", "coordinates"):
            cfg["dashboard"][k] = absolute(cfg["dashboard"].get(k))
        ex = cfg["dashboard"].get("export")
        if ex and ex.get("template"):
            ex["template"] = absolute(ex["template"])
        fo = cfg["dashboard"].get("fonts")
        if fo and fo.get("files"):
            fo["files"] = {w: absolute(f) for w, f in fo["files"].items()}
    return cfg


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ConfigError(msg)


def validate_config(cfg: dict) -> None:
    site = cfg["site"]
    _require(site["charger_kw"] > 0, "site.charger_kw must be > 0")
    _require(site["grid_cap_kw"] > 0, "site.grid_cap_kw must be > 0")
    _require(0 < site["charger_efficiency"] <= 1, "site.charger_efficiency must be in (0, 1]")
    _require(site["lm_mode"] in LM_MODES, f"site.lm_mode must be one of {list(LM_MODES)}")

    s = cfg["sessions"]
    _require(s["max_duration_min"] is None or s["max_duration_min"] > 0,
             "sessions.max_duration_min must be null or > 0")

    v = cfg["vehicles"]
    _require(0 < v["target_soc"] <= 1, "vehicles.target_soc must be in (0, 1]")
    _require(v["arrival_soc_beta"]["a"] > 0 and v["arrival_soc_beta"]["b"] > 0,
             "vehicles.arrival_soc_beta a and b must be > 0")
    prof = v.get("soc_profile", "single")
    _require(prof == "single" or prof in v.get("soc_profiles", {}),
             "vehicles.soc_profile must be single or a key of vehicles.soc_profiles")
    for name, by_use in v.get("soc_profiles", {}).items():
        for use, p in by_use.items():
            b = p["arrival_soc_beta"]
            _require(b["a"] > 0 and b["b"] > 0 and 0 < p["target_soc"] <= 1,
                     f"vehicles.soc_profiles.{name}.{use}: need a, b > 0 and target_soc in (0, 1]")
            if "continue_share" in p:
                _require(0 <= p["continue_share"] <= 1 and p["target_soc"] <= p.get("continue_target_soc", 0) <= 1,
                         f"vehicles.soc_profiles.{name}.{use}: need continue_share in [0, 1] and "
                         "continue_target_soc in [target_soc, 1]")
    _require(0 < v["vehicle_efficiency"] <= 1, "vehicles.vehicle_efficiency must be in (0, 1]")
    td = v["temperature_derating"]
    _require(len(td["monthly_factor"]) == 12, "temperature_derating.monthly_factor needs 12 values")
    _require(all(0 < x <= 1.5 for x in td["monthly_factor"]),
             "temperature_derating.monthly_factor values must be in (0, 1.5]")

    p = cfg["procurement"]
    _require(p["mode"] in PROCUREMENT_MODES, f"procurement.mode must be one of {PROCUREMENT_MODES}")
    _require(0 <= p["share_ppa"] <= 1, "procurement.share_ppa must be in [0, 1]")
    if p["mode"] == "fixed_split":
        tot = p["share_ppa"] + p["share_da"] + p["share_id"]
        _require(abs(tot - 1) < 1e-9, f"fixed_split shares must sum to 1 (got {tot})")

    pr = cfg["prices"]
    _require(pr["max_fill_steps"] >= 0, "prices.max_fill_steps must be >= 0")
    for prod in ("da", "id"):
        _require(isinstance(pr.get(prod), dict), f"prices.{prod} must be a mapping")
        for key in ("path", "variable", "timestamp", "timestamps_tz"):
            _require(key in pr[prod], f"prices.{prod}.{key} is missing")

    r = cfg["representatives"]
    _require(r["k"] == "all" or (isinstance(r["k"], int) and r["k"] >= 1),
             'representatives.k must be a positive int or "all"')
    _require(r["battery_weight"] >= 0, "representatives.battery_weight must be >= 0")
    _require(isinstance(r["feature_soc_step"], int) and 100 % r["feature_soc_step"] == 0,
             "representatives.feature_soc_step must divide 100")
    _require(int(r["n_init"]) >= 1, "representatives.n_init must be >= 1")
    _require(r["default_weight"] >= 0, "representatives.default_weight must be >= 0")
    _require(len(cfg["curves"]["fastned"]["categories"]) > 0, "curves.fastned.categories is empty")

    mc = cfg["montecarlo"]
    _require(int(mc["runs"]) >= 1, "montecarlo.runs must be >= 1")

    gf = cfg.get("grid_fees")
    if gf and gf.get("enabled"):
        from .gridfees import validate as validate_gf
        errs = validate_gf(gf)
        _require(not errs, "; ".join(errs))

    from .sourcing import validate as validate_src
    errs = validate_src(cfg)
    _require(not errs, "; ".join(errs))

    from .levies import validate as validate_tl
    errs = validate_tl(cfg)
    _require(not errs, "; ".join(errs))

    st = cfg.get("sites")
    if st:
        g = st["grid_connection"]
        _require(int(g["outlets_per_cabinet"]) >= 1, "sites.grid_connection.outlets_per_cabinet must be >= 1")
        _require(any(int(x["min_cabinets"]) <= 1 for x in g["factors"]),
                 "sites.grid_connection.factors needs a step with min_cabinets 1")
        for x in g["factors"]:
            _require(0 < float(x["factor"]) <= 1, "sites.grid_connection.factors: factor must be in (0, 1]")
        _require(st.get("grid_cap_scale", 1.0) > 0, "sites.grid_cap_scale must be > 0")
        gf = st.get("grid_connection_factor_all")
        _require(gf is None or 0 < gf <= 1, "sites.grid_connection_factor_all must be null or in (0, 1]")
        dl = st.get("dlm_fraction")
        _require(dl is None or 0 < dl <= 1,
                 "sites.dlm_fraction must be null or in (0, 1] (load management never above the connection)")
        _require(st.get("demand_scale", 1.0) >= 0, "sites.demand_scale must be >= 0")
        _require(int(st.get("metering_points", 1)) >= 1, "sites.metering_points must be >= 1")
        mf = st.get("metering_fee_eur_a")
        _require(mf is None or mf >= 0, "sites.metering_fee_eur_a must be null or >= 0")
        d = st["demand"]
        _require(0 <= d["gap_threshold"] < 1, "sites.demand.gap_threshold must be in [0, 1)")
        _require(d["high_flag_threshold"] > 1, "sites.demand.high_flag_threshold must be > 1")
        _require(d["missing_month"] in ("not_open", "fill"),
                 "sites.demand.missing_month must be not_open or fill")
        du = st["duration"]
        _require(du["cv"] >= 0 and 0 < du["min_min"] < du["max_min"] <= 1440,
                 "sites.duration: need cv >= 0 and 0 < min_min < max_min <= 1440")
        _require(st["chargers"]["choice"] in ("fastest_free", "random_free"),
                 "sites.chargers.choice must be fastest_free or random_free")
        _require(st["chargers"]["max_wait_min"] >= 0, "sites.chargers.max_wait_min must be >= 0")
        prof = st["default_arrival_profile"]
        _require(len(prof) == 24 and min(prof) >= 0 and sum(prof) > 0,
                 "sites.default_arrival_profile needs 24 values >= 0 with a positive sum")
