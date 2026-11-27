"""Compare two site batches site by site and per CPO (P50 values).

    python scripts/compare_batches.py <batch A> <batch B> [--labels A,B] [--out DIR]

Typical use: synthetic sessions (A, `sites --synthetic-sessions`) against
metered sessions (B). Writes compare_sites.csv, compare_cpo.csv and
comparison.md to --out (default results/comparisons/<A id>_vs_<B id>/).
Only sites present in both batches are compared.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

SITE_COLS = [  # column, label, scale
    ("sessions_simulated", "sessions", 1),
    ("energy_mwh", "energy MWh", 1),
    ("kwh_session", "kWh per session", 1),
    ("peak_15min_kw", "peak 15-min kW", 1),
    ("full_load_hours", "full-load hours", 1),
    ("avg_cost_eur_mwh", "energy EUR/MWh", 1),
    ("grid_eur_mwh", "grid fees EUR/MWh", 1),
    ("levies_eur_mwh", "taxes+levies EUR/MWh", 1),
    ("total_eur_mwh", "total EUR/MWh", 1),
    ("total_cost_eur", "total kEUR", 1e-3),
]
CPO_COLS = [
    ("energy_mwh", "energy MWh", 1),
    ("eur_mwh_energy", "energy EUR/MWh", 1),
    ("eur_mwh_grid", "grid fees EUR/MWh", 1),
    ("eur_mwh_levies", "taxes+levies EUR/MWh", 1),
    ("eur_mwh_total", "total EUR/MWh", 1),
    ("total_cost_eur", "total kEUR", 1e-3),
]


def _sites(batch: Path) -> pd.DataFrame:
    s = pd.read_csv(batch / "sites_summary.csv").set_index("site_id")
    s["kwh_session"] = s["energy_mwh"] * 1000 / s["sessions_simulated"]
    s["grid_eur_mwh"] = s["grid_fee_eur"] / s["energy_mwh"]
    s["levies_eur_mwh"] = s["levies_eur"] / s["energy_mwh"]
    return s


def _table(a: pd.DataFrame, b: pd.DataFrame, cols, la: str, lb: str) -> pd.DataFrame:
    idx = a.index.intersection(b.index)
    out = {}
    for c, lab, k in cols:
        if c not in a or c not in b:
            continue
        va, vb = a.loc[idx, c] * k, b.loc[idx, c] * k
        out[(lab, la)] = va
        out[(lab, lb)] = vb
        out[(lab, "diff %")] = (vb / va - 1) * 100
    return pd.DataFrame(out, index=idx)


def _md(t: pd.DataFrame, la: str, lb: str, title: str) -> list[str]:
    labs = list(dict.fromkeys(l for l, _ in t.columns))
    L = [f"### {title}", "", "| | " + " | ".join(labs) + " |", "|---|" + "---:|" * len(labs)]
    for i, r in t.iterrows():
        cells = []
        for l in labs:
            va, vb, d = r[(l, la)], r[(l, lb)], r[(l, "diff %")]
            f = "{:,.0f}" if max(abs(va), abs(vb)) >= 100 else "{:,.1f}"
            cells.append(f"{f.format(va)} -> {f.format(vb)} ({d:+.0f} %)")
        L.append(f"| {i} | " + " | ".join(cells) + " |")
    return L + [""]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--labels", default="A,B")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    A, B = Path(args.a), Path(args.b)
    la, lb = [s.strip() for s in args.labels.split(",")]
    out = Path(args.out) if args.out else Path("results/comparisons") / f"{A.name}_vs_{B.name}"
    out.mkdir(parents=True, exist_ok=True)

    sa, sb = _sites(A), _sites(B)
    ts = _table(sa, sb, SITE_COLS, la, lb)
    ca = pd.read_csv(A / "cpo_summary.csv").set_index("cpo")
    cb = pd.read_csv(B / "cpo_summary.csv").set_index("cpo")
    tc = _table(ca, cb, CPO_COLS, la, lb)
    ts.to_csv(out / "compare_sites.csv")
    tc.to_csv(out / "compare_cpo.csv")
    L = [f"# {la} vs {lb}", "", f"- {la}: `{A}`", f"- {lb}: `{B}`",
         "- P50 over Monte Carlo runs; each cell: " + f"{la} -> {lb} (difference in %).", ""]
    L += _md(tc, la, lb, "Per CPO (sum over its sites)") + _md(ts, la, lb, "Per site")
    (out / "comparison.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))
    print(f"\nwritten to {out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
