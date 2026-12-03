"""Subset Montserrat (P3 slide font, SIL Open Font License) to the characters the
dashboard uses and write WOFF files to data/fonts/; the dashboard embeds them so
the shared HTML file shows the same font on machines without Montserrat.

    python scripts/build_fonts.py [--src <folder with Montserrat-*.ttf>]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from fontTools import subset

ROOT = Path(__file__).resolve().parents[1]
WEIGHTS = {400: "Regular", 600: "SemiBold", 700: "Bold"}
UNICODES = "U+0020-017F,U+2000-206F,U+20AC,U+2122,U+2190-21FF,U+2200-22FF,U+25A0-25FF"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=None, help="default: Windows font folders")
    a = ap.parse_args()
    out = ROOT / "data/fonts"
    out.mkdir(parents=True, exist_ok=True)
    for w, name in WEIGHTS.items():
        dirs = [Path(a.src)] if a.src else [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
                                             Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Fonts"))]
        src = next((d / f"Montserrat-{name}.ttf" for d in dirs if (d / f"Montserrat-{name}.ttf").exists()), None)
        if src is None:
            raise SystemExit(f"Montserrat-{name}.ttf not found in {', '.join(map(str, dirs))}")
        dst = out / f"montserrat-{w}.woff"
        opts = subset.Options()
        opts.flavor = "woff"
        opts.layout_features = ["kern", "liga", "tnum", "lnum"]
        opts.name_IDs = ["*"]                       # keeps copyright and licence (OFL) in the font
        f = subset.load_font(str(src), opts)
        s = subset.Subsetter(opts)
        s.populate(unicodes=subset.parse_unicodes(UNICODES))
        s.subset(f)
        subset.save_font(f, str(dst), opts)
        print(f"{dst.relative_to(ROOT)}: {dst.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
