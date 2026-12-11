"""Command line entry point.

  python -m chargepark run --sessions data/sessions_dummy.csv
  python -m chargepark run --sessions data/sessions_dummy.csv --k all --runs 20
  python -m chargepark run --sessions data/sessions_dummy.csv --synthetic-prices
  python -m chargepark run --sessions data/sessions_dummy.csv --plots
      (results go to <output.dir>/<run_id>/; plots: python -m chargepark.plots --run <dir>)
  python -m chargepark curves --elbow
  python -m chargepark compare-k --sessions data/sessions_dummy.csv --ks all,3,5,8,12
  python -m chargepark sites                       (all sites of sites.workbook)
  python -m chargepark sites --cpo Ionity,EnBW --runs 20
  python -m chargepark sites --quick               (10 runs per site, to results/quick/; for iterating)
  python -m chargepark sites --site ENBW_001 --workbook data/sites/other.xlsx
  python -m chargepark sensitivity                 (one-at-a-time, all sourcing strategies)
  python -m chargepark sensitivity --runs 10 --only grid_cap,da_price
  python -m chargepark years                       (latest batch priced in 2025 and 2026, Jan to Nov)
  python -m chargepark dashboard                   (interactive HTML of the latest sensitivity run)

A call without subcommand (python -m chargepark --sessions ...) means `run`.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .config import load_config
from .curves import load_curves
from .io import load_prices, load_sessions, synthetic_prices
from .montecarlo import compare_k, run_montecarlo
from .report import format_summary, plot_overview, summary_table, vehicle_info
from .representatives import build_representatives, elbow, plot_elbow, write_outputs
from .results import new_run_dir, write_results
from .vehicles import Catalog

COMMANDS = ("run", "curves", "compare-k", "sites", "sensitivity", "years", "dashboard", "check", "new-project")


def parse_k(s: str):
    return "all" if s == "all" else int(s)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="chargepark", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    def common(p, sessions=True):
        p.add_argument("--config", help="config YAML (default: config.yaml in the project root)")
        p.add_argument("--k", type=parse_k, help='representatives.k override (int or "all")')
        if sessions:
            p.add_argument("--sessions", required=True, help="sessions CSV")
            p.add_argument("--prices-da", help="DA price file (overrides prices.da.path)")
            p.add_argument("--prices-id", help="ID price file (overrides prices.id.path)")
            p.add_argument("--synthetic-prices", action="store_true",
                           help="use SYNTHETIC prices instead of the price files (pipeline testing only)")
            p.add_argument("--runs", type=int, help="Monte Carlo runs (overrides config)")
            p.add_argument("--out", help="output root directory (overrides output.dir)")

    r = sub.add_parser("run", help="Monte Carlo cost run")
    common(r)
    r.add_argument("--no-plot", action="store_true", help="skip overview.png")
    r.add_argument("--plots", action="store_true",
                   help="also write the full plot set (python -m chargepark.plots)")

    c = sub.add_parser("curves", help="build representative curves (and elbow analysis)")
    common(c, sessions=False)
    c.add_argument("--elbow", action="store_true", help="error metrics for k = 2..elbow_k_max")

    k = sub.add_parser("compare-k", help="compare simulation results across k")
    common(k)
    k.add_argument("--ks", default="all,3,5,8,12", help="comma-separated k values")

    st = sub.add_parser("sites", help="run every site of a site workbook (metered sessions where available, else synthetic)")
    common(st, sessions=False)
    st.add_argument("--workbook", help="site workbook (overrides sites.workbook)")
    st.add_argument("--cpo", help="comma-separated CPO names (default: all)")
    st.add_argument("--site", help="comma-separated site_ids (default: all)")
    st.add_argument("--runs", type=int, help="Monte Carlo runs per site (overrides config)")
    st.add_argument("--out", help="output root directory (overrides output.dir)")
    st.add_argument("--quick", action="store_true",
                    help="output.quick_runs runs per site, written to <output.dir>/quick (for iterating)")
    st.add_argument("--synthetic-sessions", action="store_true",
                    help="ignore sites.session_data: synthetic sessions for every site (comparisons)")
    st.add_argument("--synthetic-prices", action="store_true",
                    help="use SYNTHETIC prices (pipeline testing only)")

    se = sub.add_parser("sensitivity", help="one-at-a-time sensitivity over the site batch")
    common(se, sessions=False)
    se.add_argument("--runs", type=int, help="Monte Carlo runs per site (overrides sensitivity.runs)")
    se.add_argument("--cpo", help="comma-separated CPO names (default: all except sites.exclude_cpos)")
    se.add_argument("--only", help="comma-separated parameter names from sensitivity.parameters")
    se.add_argument("--out", help="output root directory (overrides output.dir)")
    se.add_argument("--quick", action="store_true",
                    help="output.quick_runs runs per site, written to <output.dir>/quick (for iterating)")

    yr = sub.add_parser("years", help="price the simulated load of a batch in the base and the compare year")
    yr.add_argument("--config", help="config YAML (default: config.yaml in the project root)")
    yr.add_argument("--batch", help="results/sites/<id> with per-site profiles (default: the latest)")
    yr.add_argument("--out", help="output root directory (default: <output.dir>/years)")

    ck = sub.add_parser("check", help="check all inputs of a project before a run (nothing is simulated)")
    ck.add_argument("--config", help="config YAML, e.g. projects/<name>/config.yaml (default: config.yaml)")

    npj = sub.add_parser("new-project", help="copy projects/_template to projects/<name> (new country or client)")
    npj.add_argument("name", help="folder name, e.g. netherlands")

    db = sub.add_parser("dashboard", help="interactive HTML from a sensitivity run")
    db.add_argument("--config", help="config YAML (default: config.yaml in the project root)")
    db.add_argument("--batch", help="results/sites/<id> with per-site run dirs (default: the latest)")
    db.add_argument("--sensitivity", help="results/sensitivity/<id> (default: the latest)")
    db.add_argument("--years", help="results/years/<id> (default: the latest for the batch, if any)")
    db.add_argument("--out", help="output HTML file (default: <batch dir>/dashboard.html)")
    db.add_argument("--no-ppa", action="store_true", help="leave the PPA strategies out (copy for PPA terms not yet confirmed)")
    return ap


def _sessions_and_prices(args, cfg):
    sessions, srep = load_sessions(args.sessions, cfg)
    print(srep)
    if srep.n_kept == 0:
        raise SystemExit("No valid sessions.")
    if args.synthetic_prices:
        if args.prices_da or args.prices_id:
            raise SystemExit("--synthetic-prices cannot be combined with price files.")
        prices, prep = synthetic_prices(srep.year, cfg)
    else:
        paths = {"da": args.prices_da, "id": args.prices_id}
        if not (paths["da"] or cfg["prices"]["da"]["path"]):
            print("No DA price file: set prices.da.path, pass --prices-da, "
                  "or use --synthetic-prices.", file=sys.stderr)
            raise SystemExit(2)
        prices, prep = load_prices(cfg, srep.year, paths)
    print(prep)
    return sessions, srep, prices, prep


def cmd_run(args, cfg) -> int:
    sessions, srep, prices, prep = _sessions_and_prices(args, cfg)
    rep = build_representatives(load_curves(cfg), cfg)
    vinfo = vehicle_info(rep, cfg)
    print(vinfo)

    catalog = Catalog.from_representatives(rep)
    t0 = time.time()
    res = run_montecarlo(sessions, srep.year, prices, cfg, catalog, args.runs)
    runtime = time.time() - t0

    # effective config of this run (CLI overrides applied)
    cfg["montecarlo"]["runs"] = len(res.runs)
    for prod, path in (("da", args.prices_da), ("id", args.prices_id)):
        if path:
            cfg["prices"][prod]["path"] = str(Path(path).resolve())
    inputs = {"sessions": str(Path(args.sessions).resolve()), "synthetic_prices": bool(prep.synthetic)}
    out = new_run_dir(args.out or cfg["output"]["dir"], cfg, inputs)
    write_results(out, res, sessions, srep.year, prices, cfg, catalog, rep, meta={
        **inputs, "price_source": prep.source(), "k": rep.k_label, "n_curves": len(rep.curves),
        "runtime_s": round(runtime, 1), "vehicles": vinfo,
        "sessions_read": srep.n_read, "sessions_dropped": srep.n_dropped})
    summary_table(res.runs).to_csv(out / "summary.csv")
    rep.table.to_csv(out / "vehicle_catalog.csv", index=False)
    if srep.n_dropped:
        srep.dropped_rows.to_csv(out / "dropped_sessions.csv", index=False)
    text = format_summary(res, cfg, srep, prep, runtime, vinfo)
    (out / "summary.txt").write_text(text + "\n", encoding="utf-8")
    print()
    print(text)
    if not args.no_plot:
        plot_overview(res, sessions, cfg, out / "overview.png", prep.synthetic)
    print(f"\nOutputs written to {out.resolve()}")
    if args.plots:
        from .plots.cli import run_plots
        run_plots(out)
    else:
        print(f'Plots: python -m chargepark.plots --run "{out}"')
    return 0


def cmd_curves(args, cfg) -> int:
    cs = load_curves(cfg)
    rep = build_representatives(cs, cfg)
    print("\n".join(rep.log))
    cols = ["cluster", "medoid_id", "brand", "model", "battery_kwh", "peak_kw", "weight",
            "cluster_size", "mae_kw", "t10_80_mad_min"]
    print(rep.table[cols].round(3).to_string(index=False))
    for p in write_outputs(rep, cfg):
        print(f"wrote {p}")
    if args.elbow:
        df = elbow(cs, cfg)
        out = Path(cfg["representatives"]["output_dir"])
        df.to_csv(out / "elbow.csv", index=False)
        plot_elbow(df, cfg, out / "elbow.png")
        print(df.round(3).to_string(index=False))
        print(f"wrote {out / 'elbow.csv'} and {out / 'elbow.png'}")
    return 0


def cmd_compare_k(args, cfg) -> int:
    sessions, srep, prices, prep = _sessions_and_prices(args, cfg)
    ks = [parse_k(x.strip()) for x in args.ks.split(",") if x.strip()]
    t0 = time.time()
    df = compare_k(sessions, srep.year, prices, cfg, ks, args.runs)
    out = Path(args.out or cfg["output"]["dir"])
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "compare_k.csv", index=False)
    runs = args.runs or cfg["montecarlo"]["runs"]
    print(f"\nk comparison, {runs} runs each, P50 over runs ({time.time() - t0:.0f} s); "
          f"prices: {prep.source()}")
    show = ["k", "n_types", "curve_mae_kw", "t10_80_mad_min", "energy_mwh", "energy_dev_pct",
            "energy_lost_mwh", "energy_lost_dev_mwh", "eur_mwh", "eur_mwh_dev"]
    print(df[show].round(3).to_string(index=False))
    print(f"wrote {out / 'compare_k.csv'}")
    return 0


def _quick(args, cfg) -> None:
    """--quick: few runs and a separate output root, so quick runs never become the
    'latest' batch that the dashboard picks by default."""
    if getattr(args, "quick", False):
        args.runs = args.runs or cfg["output"]["quick_runs"]
        args.out = args.out or str(Path(cfg["output"]["dir"]) / "quick")


def cmd_sites(args, cfg) -> int:
    from .batch import run_sites
    _quick(args, cfg)
    split = lambda x: [v.strip() for v in x.split(",") if v.strip()] if x else None
    run_sites(cfg, workbook=args.workbook, cpos=split(args.cpo), site_ids=split(args.site),
              runs=args.runs, out_root=args.out, synthetic=args.synthetic_prices,
              synthetic_sessions=args.synthetic_sessions)
    return 0


def cmd_sensitivity(args, cfg) -> int:
    from .sensitivity import run_sensitivity
    _quick(args, cfg)
    split = lambda x: [v.strip() for v in x.split(",") if v.strip()] if x else None
    run_sensitivity(cfg, runs=args.runs, cpos=split(args.cpo), only=split(args.only), out_root=args.out)
    return 0


def cmd_years(args, cfg) -> int:
    from .dashboard import latest_batch
    from .yearcompare import run_years
    batch = Path(args.batch) if args.batch else latest_batch(Path(cfg["output"]["dir"]) / cfg["sites"]["output_subdir"])
    run_years(cfg, batch, args.out)
    return 0


def cmd_dashboard(args, cfg) -> int:
    from .dashboard import build_dashboard
    print(f"wrote {build_dashboard(cfg, args.batch, args.sensitivity, args.out, years=args.years, no_ppa=args.no_ppa).resolve()}")
    return 0


def new_project(name: str) -> int:
    """projects/<name>/ from projects/_template/ (config, empty site workbook, tariff CSV)."""
    import re
    import shutil
    root = Path(__file__).resolve().parents[2] / "projects"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
        print("Project name: letters, digits, - and _ only", file=sys.stderr)
        return 1
    dst = root / name
    if dst.exists():
        print(f"{dst} exists already; nothing changed", file=sys.stderr)
        return 1
    shutil.copytree(root / "_template", dst, ignore=shutil.ignore_patterns("README.md"))
    for sub_dir in ("prices", "sessions"):
        (dst / sub_dir).mkdir()
    rel = dst.relative_to(root.parent).as_posix()
    print(f"Created {rel}/: config.yaml, site_workbook.xlsx, grid_tariffs.csv, prices/, sessions/.\n"
          f"Next: fill in the inputs (docs/new_country.md), then\n"
          f"  python -m chargepark check --config {rel}/config.yaml")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in COMMANDS and argv[0] not in ("-h", "--help"):
        argv = ["run"] + argv
    args = build_parser().parse_args(argv)
    overrides = {"representatives": {"k": args.k}} if getattr(args, "k", None) is not None else None
    if args.command == "new-project":
        return new_project(args.name)
    if args.command == "check":
        from .check import run_check
        import yaml

        from .config import ConfigError
        try:
            cfg = load_config(args.config, overrides)
        except (ConfigError, FileNotFoundError, KeyError, ValueError, yaml.YAMLError) as e:
            print(f"ERROR  config: {e}\n\n1 error(s). Fix the config before running.")
            return 1
        return run_check(cfg)
    cfg = load_config(args.config, overrides)
    try:
        return {"run": cmd_run, "curves": cmd_curves, "compare-k": cmd_compare_k,
                "sites": cmd_sites, "sensitivity": cmd_sensitivity, "years": cmd_years,
                "dashboard": cmd_dashboard}[args.command](args, cfg)
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            return 1
        return int(e.code or 0)


if __name__ == "__main__":
    sys.exit(main())
