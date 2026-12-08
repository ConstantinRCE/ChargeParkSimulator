"""Build one one-pager per site plus overview slides (sites, CPOs, open points) and, with
--sensitivity / --years, 3 sensitivity slides and a price year (2025 vs 2026) and hedging slide.

Per site, every number on the one-pager comes from that site's reference run (the Monte
Carlo run whose total cost per MWh is closest to the median, as on the dashboard), so all parts add up; the P10-P90
range of the total is given in the footnote. Cost = baseline sourcing strategy of the
batch (`sourcing.baseline`, day-ahead plus supplier service fee), as on the dashboard. Red F
numbers follow the dashboard's assumptions register (F1 to F11).

usage: python scripts/slides/build_onepagers.py base_op.pptx tpl_slides7_11.pptx tpl_charts_dir out.pptx
           --batch results/sites/<id> [--cpo EnBW --cpo "Aral Pulse"]
           [--sensitivity results/sensitivity/<id>] [--years results/years/<id>] [--date 12/8/2026]
(build inputs in results/slides/_build/: base_op.pptx, base.pptx, charts/)
"""
import argparse, copy, json, re, sys
from pathlib import Path
import numpy as np, pandas as pd, yaml
from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.dml.color import RGBColor
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Pt

ap_ = argparse.ArgumentParser()
ap_.add_argument("base"); ap_.add_argument("tpl"); ap_.add_argument("charts"); ap_.add_argument("out")
ap_.add_argument("--batch", required=True, help="results/sites/<batch id>")
ap_.add_argument("--cpo", action="append", help="CPOs to include, in slide order (default: all in the batch)")
ap_.add_argument("--sensitivity", help="results/sensitivity/<id>: adds 3 sensitivity slides")
ap_.add_argument("--years", help="results/years/<id>: adds the price year and hedging slide")
ap_.add_argument("--date", help="date shown in the footer, e.g. 12/8/2026 (default: as in the template)")
A_ = ap_.parse_args()
BASE, TPL, CHARTS, OUT = A_.base, A_.tpl, A_.charts, A_.out
B = str(Path(A_.batch).resolve()) + "/"
BATCH_ID = Path(B).name
U = 9144
RED = RGBColor(0xE0, 0x00, 0x00)
LEVIES = RGBColor(0x8A, 0x8A, 0x94)   # style.LEVIES: statutory, cannot be hedged
DAYS = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()

ss = pd.read_csv(B + "sites_summary.csv")
cpo = pd.read_csv(B + "cpo_summary.csv")
dflags = pd.read_csv(B + "demand_flags.csv")
issues = open(B + "input_issues.txt", encoding="utf8").read().splitlines()
ORDER = A_.cpo or sorted(ss.cpo.unique())
missing = set(ORDER) - set(ss.cpo)
assert not missing, f"CPOs not in the batch: {missing}"
ss = ss[ss.cpo.isin(ORDER)].copy()
ss["o"] = ss.cpo.map({c: i for i, c in enumerate(ORDER)})
ss = ss.sort_values(["o", "site_id"]).reset_index(drop=True)
META0 = json.load(open(B + ss.site_id[0] + "/run_meta.json"))
CFG0 = yaml.safe_load(open(B + ss.site_id[0] + "/config_snapshot.yaml", encoding="utf8"))
WB = META0["workbook"]
wbs = pd.read_excel(WB, sheet_name="sites", engine="calamine")
wbd = pd.read_excel(WB, sheet_name="demand", engine="calamine")
EFF = CFG0["site"]["charger_efficiency"]
STRAT = CFG0["sourcing"]["baseline"]                       # cost basis, as on the dashboard
FEE = CFG0["sourcing"]["handling_fee_eur_mwh"]
CAP_BY = CFG0["sites"].get("grid_cap_fraction_by_use_case") or {}
CAP_FRAC = CFG0["sites"]["grid_cap_fraction_of_installed"]        # sites without a use case
CAP_TXT = " / ".join(f"{v:.0%} {k}" for k, v in CAP_BY.items()) if CAP_BY else f"{CAP_FRAC:.0%}"
YEAR = META0["year"]
LEV = CFG0["taxes_levies"]["rates"][YEAR]
_beta = CFG0["vehicles"]["arrival_soc_beta"]
SOC_Q = np.quantile(np.random.default_rng(0).beta(_beta["a"], _beta["b"], 200_000), [0.1, 0.9]) * 100
SOC_T = CFG0["vehicles"]["target_soc"] * 100
STOP = SOC_T < 100                                         # False: vehicles charge for their plug-in time (base case)
N_SITES, N_CPO = len(ss), len(ORDER)
ALL_METERED = bool((ss.session_source == "metered").all())
# levy text from the config: "Electricity tax 2.05, Paragraph 19 StromNEV 1.558 (0.05 above 1 GWh), ..."
_LN = dict(electricity_tax="Electricity tax", stromnev19="§ 19 StromNEV", offshore="offshore", kwkg="CHP", concession="concession")
LEV_TXT = ", ".join(f"{_LN.get(k_, k_)} {v['up_to']:g} ({v['above']:g} above {CFG0['taxes_levies']['threshold_kwh']/1e6:g} GWh)"
                    if isinstance(v, dict) else f"{_LN.get(k_, k_)} {v:g}" for k_, v in LEV.items()) + " ct/kWh"
LOST_VAL = CFG0.get("sensitivity", {}).get("lost_energy_value_eur_mwh", 0) or 0   # F12
SENS = None
if A_.sensitivity:
    _S = Path(A_.sensitivity)
    SENS = dict(id=_S.name, buckets=pd.read_csv(_S / "sensitivity_buckets.csv"), table=pd.read_csv(_S / "sensitivity.csv"),
                runs=int(pd.read_csv(_S / "batches" / "base" / "mc_runs_all.csv").groupby("site_id").size().max()))
YRS = None
if A_.years:
    _Y = Path(A_.years)
    _ym = json.load(open(_Y / "run_meta.json"))
    _fees = pd.read_csv(Path(_ym["grid_fees_file"]) if Path(_ym["grid_fees_file"]).is_absolute()
                        else Path(__file__).resolve().parents[2] / _ym["grid_fees_file"])
    YRS = dict(id=_Y.name, meta=_ym, ent=pd.read_csv(_Y / "entities.csv"), kpis=pd.read_csv(_Y / "portfolio_kpis.csv"),
               quarters=pd.read_csv(_Y / "prices_quarters.csv"), months=pd.read_csv(_Y / "prices_monthly.csv"),
               fee_counts={})
    _meth = _fees.set_index("dso_name").method.reindex(
        wbs[wbs.site_id.isin(pd.read_csv(B + "sites_summary.csv").site_id)].dso_name.unique())
    YRS["fee_counts"] = dict(sheet=int((_meth == "price_sheet").sum()), derived=int((_meth != "price_sheet").sum()))


# ------------------------------------------------------------------ text helpers
def set_para(shape, pi, text, flag=None, tf=None):
    tf = tf or shape.text_frame
    p = tf.paragraphs[pi]
    if not p.runs:
        p.add_run()
    p.runs[0].text = text
    for r in p.runs[1:]:
        r._r.getparent().remove(r._r)
    for br in p._p.findall(qn("a:br")):
        p._p.remove(br)
    if flag:
        add_flag(p, flag)


def add_flag(p, label):
    last = p.runs[-1]._r
    r = copy.deepcopy(last)
    p._p.insert(p._p.index(last) + 1, r)
    rPr = r.find(qn("a:rPr"))
    if rPr is None:
        rPr = etree.Element(qn("a:rPr")); r.insert(0, rPr)
    for f in rPr.findall(qn("a:solidFill")):
        rPr.remove(f)
    fill = etree.Element(qn("a:solidFill")); etree.SubElement(fill, qn("a:srgbClr")).set("val", "E00000")
    rPr.insert(0, fill); rPr.set("b", "1"); rPr.set("baseline", "30000")
    r.find(qn("a:t")).text = " " + label


def set_lines(shape, l1, l2):
    p = shape.text_frame.paragraphs[0]._p
    kids = [e for e in p if e.tag in (qn("a:r"), qn("a:br"))]
    br = next((i for i, e in enumerate(kids) if e.tag == qn("a:br")), None)
    first, second = kids[0], (kids[br + 1] if br is not None else None)
    first.find(qn("a:t")).text = l1
    if second is not None:
        second.find(qn("a:t")).text = l2
    for e in kids:
        if e is not first and e is not second and e.tag == qn("a:r"):
            p.remove(e)
    return first, second


def ensure_paras(shape, n):
    tf = shape.text_frame
    while len(tf.paragraphs) < n:
        tf.paragraphs[-1]._p.addnext(copy.deepcopy(tf.paragraphs[-1]._p))
    while len(tf.paragraphs) > n:
        tf.paragraphs[-1]._p.getparent().remove(tf.paragraphs[-1]._p)


def font(shape_or_cell, size=None, bold=None, color=None, theme=None):
    for p in shape_or_cell.text_frame.paragraphs:
        for r in p.runs:
            if size: r.font.size = Pt(size)
            if bold is not None and not (r._r.find(qn("a:rPr")) is not None and r._r.find(qn("a:rPr")).get("baseline")):
                r.font.bold = bold
            if color is not None and r.text and not r.text.startswith(" F"):
                r.font.color.rgb = color
            if theme is not None and r.text and not r.text.startswith(" F"):
                r.font.color.theme_color = theme


# ------------------------------------------------------------------ shape helpers
def shp(slide, sid):
    for s in slide.shapes:
        if s.shape_id == sid:
            return s
    raise KeyError(sid)


def strip(slide, keep_ids):
    for s in list(slide.shapes):
        if s.shape_id not in keep_ids:
            for el in s._element.iter():
                for att in (qn("r:id"), qn("r:embed")):
                    rid = el.get(att)
                    if rid and rid in slide.part.rels:
                        slide.part.drop_rel(rid)
            s._element.getparent().remove(s._element)


def clone(src, slide, x, y, w=None, h=None):
    el = copy.deepcopy(src._element)
    slide.shapes._spTree.append(el)
    sh = slide.shapes[-1]
    el.xpath("./*[1]/p:cNvPr")[0].set("id", str(max(s.shape_id for s in slide.shapes) + 1))
    sh.left, sh.top = int(x * U), int(y * U)
    if w: sh.width = int(w * U)
    if h: sh.height = int(h * U)
    return sh


def box(slide, x, y, w, h, fill=None, line=None):
    b = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(x * U), int(y * U), int(w * U), int(h * U))
    if fill: b.fill.solid(); b.fill.fore_color.rgb = fill
    else: b.fill.background()
    if line: b.line.color.rgb = line; b.line.width = Pt(0.75)
    else: b.line.fill.background()
    b.shadow.inherit = False
    return b


def text(slide, x, y, w, h, paras, size=10, color=RGBColor(0x33, 0x33, 0x33), anchor=MSO_ANCHOR.TOP, align=PP_ALIGN.LEFT):
    """paras: list of (text, dict(bold, size, color, flag, bullet))"""
    tb = slide.shapes.add_textbox(int(x * U), int(y * U), int(w * U), int(h * U))
    tf = tb.text_frame; tf.word_wrap = True; tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Pt(3); tf.margin_top = tf.margin_bottom = Pt(2)
    for i, (t, o) in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = o.get("align", align)
        p.space_after = Pt(o.get("after", 2))
        r = p.add_run(); r.text = t
        r.font.size = Pt(o.get("size", size)); r.font.name = "Montserrat"
        r.font.bold = o.get("bold", False)
        if "theme" in o: r.font.color.theme_color = o["theme"]
        else: r.font.color.rgb = o.get("color", color)
        if o.get("flag"):
            add_flag(p, o["flag"])
    return tb


# ------------------------------------------------------------------ chart helpers
TPL_XML = {n: open(f"{CHARTS}/{n}.xml", "rb").read() for n in ("chart2", "chart3", "chart4")}


def chart_from_template(slide, name, x, y, w, h, cd):
    gf = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, int(x * U), int(y * U), int(w * U), int(h * U), cd)
    cp = gf.chart_part
    rid = cp._element.find(qn("c:externalData")).get(qn("r:id"))
    new = parse_xml(TPL_XML[name])
    new.find(qn("c:externalData")).set(qn("r:id"), rid)
    cp._element = new
    ch = cp.chart
    ch.replace_data(cd)
    return gf, ch


# ------------------------------------------------------------------ open template, collect style sources
tpl = Presentation(TPL)
T7, T8, T9, T10, T11 = list(tpl.slides)
SRC = dict(header=shp(T8, 202), unit=shp(T8, 215), tag=shp(T8, 214), kpi=shp(T8, 219), tile=shp(T9, 207),
           bar_e=shp(T9, 221), bar_p=shp(T9, 222), result=shp(T9, 224), total=shp(T11, 203),
           ctable=shp(T11, 207), xtable=shp(T8, 205))

prs = Presentation(BASE)
SL = list(prs.slides)
assert len(SL) == 28, len(SL)
assert N_SITES <= 25, N_SITES
KEEP = {2, 3, 4, 5, 8, 10, 12, 14, 16, 38, 43, 47, 48, 51, 13}


def header(slide, t, x, y, w):
    h = clone(SRC["header"], slide, x, y, w, 30)
    set_para(h, 0, t)
    return h


def table_from(src, slide, x, y, col_w, rows, row_h, size=9, header_row=True):
    """Clone a template table, resize to len(rows) x len(col_w), fill with text."""
    g = clone(src, slide, x, y)
    tbl = g.table._tbl
    grid = tbl.tblGrid
    cols = grid.findall(qn("a:gridCol"))
    trs = tbl.findall(qn("a:tr"))
    while len(cols) < len(col_w):
        grid.append(copy.deepcopy(cols[-1]))
        for tr in trs:
            tcs = tr.findall(qn("a:tc")); tcs[-1].addnext(copy.deepcopy(tcs[-1]))
        cols = grid.findall(qn("a:gridCol"))
    while len(cols) > len(col_w):
        grid.remove(cols[-1])
        for tr in trs:
            tr.remove(tr.findall(qn("a:tc"))[-1])
        cols = grid.findall(qn("a:gridCol"))
    for i, (c, w) in enumerate(zip(cols, col_w)):
        c.set("w", str(int(w * U)))
        for e in c.iter("{http://schemas.microsoft.com/office/drawing/2014/main}colId"):
            e.set("val", str(20000 + i))
    head, body = trs[0], trs[1]
    for tr in trs:
        tbl.remove(tr)
    n_body = len(rows) - (1 if header_row else 0)
    if header_row:
        tbl.append(head)
    for _ in range(n_body):
        tbl.append(copy.deepcopy(body))
    for tr in tbl.findall(qn("a:tr")):
        tr.set("h", str(int(row_h * U)))
        for e in list(tr.iter("{http://schemas.microsoft.com/office/drawing/2014/main}rowId")):
            ext = e.getparent(); lst = ext.getparent(); lst.getparent().remove(lst)
    g.width = int(sum(col_w) * U)
    t = g.table
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            flag = None
            if isinstance(v, tuple):
                v, flag = v
            cell = t.cell(r, c)
            p = cell.text_frame.paragraphs[0]
            set_para(None, 0, v, flag, tf=cell.text_frame)
            for rr in p.runs:
                rr.font.size = Pt(size)
            cell.margin_top = cell.margin_bottom = Pt(1)
    return g


# ------------------------------------------------------------------ per-site data
def site_data(sid):
    R = B + sid + "/"
    meta = json.load(open(R + "run_meta.json"))
    cfg = yaml.safe_load(open(R + "config_snapshot.yaml", encoding="utf8"))
    mc = pd.read_csv(R + "mc_summary.csv")
    ref = mc[mc.run == meta["reference_run"]].iloc[0]
    qh = pd.read_parquet(R + "qh.parquet")
    ses = pd.read_parquet(R + "sessions.parquet")
    ex = pd.read_csv(R + "example_days.csv").set_index("rule")
    dem = pd.read_csv(R + "demand_resolved.csv").sort_values("month")
    cc = pd.read_parquet(R + "catalog_curves.parquet")
    daily = qh.groupby(qh.timestamp.dt.normalize()).energy_kwh.sum()
    hol = pd.to_datetime(["2025-01-01", "2025-04-18", "2025-04-21", "2025-05-01", "2025-05-29", "2025-06-09",
                          "2025-10-03", "2025-12-24", "2025-12-25", "2025-12-26", "2025-12-31"])
    wd = daily[(daily.index.day_of_week < 5) & ~daily.index.isin(hol)]
    day = (wd - wd.mean()).abs().idxmin().strftime("%Y-%m-%d")
    d = qh[qh.timestamp.dt.strftime("%Y-%m-%d") == day].reset_index(drop=True)
    st = pd.to_datetime(ses.start)
    n_day = int((st.dt.strftime("%Y-%m-%d") == day).sum())
    open_m = dem.status != "not_open"
    sess_open_day = (dem.sessions_used * DAYS)[open_m].sum() / DAYS[open_m.values].sum()
    dur = (dem.sessions_used * DAYS * dem.duration_used.fillna(0)).sum() / max((dem.sessions_used * DAYS).sum(), 1)
    w = wbd[wbd.site_id == sid].set_index("period")
    valid = [m for m, s in zip(dem.month, dem.status) if s in ("ok", "high")]
    util = np.average(w.loc[valid, "utilization_pct"], weights=DAYS[np.array(valid) - 1]) if valid else np.nan
    wrow = wbs[wbs.site_id == sid].iloc[0]
    ckw = cfg["site"]["charger_kw"]
    peaks = np.minimum(cc[[c for c in cc.columns if c.startswith("soc_")]].max(axis=1), ckw)
    gfc = cfg["grid_fees"]
    s = ss[ss.site_id == sid].iloc[0]
    metered = meta.get("session_source") == "metered"
    # demand / data flags (F7): gap-filled, replaced, closed or high months (metered: rebuilt from other months' days)
    fl = dflags[dflags.site_id == sid]
    notes = []
    for st_, lab in (("not_open", "closed"), ("gap_filled", "gap filled"), ("high", "high, kept"),
                     ("replaced", "replaced")):
        g = fl[fl.status == st_]
        if metered and "filled_from" in fl and st_ in ("gap_filled", "replaced"):
            for src_, gg in g.groupby("filled_from", sort=False):   # metered: days of other months
                m_ = sorted(gg.month)
                span = (f"{MONTHS[m_[0] - 1]}-{MONTHS[m_[-1] - 1]}" if len(m_) > 1 and m_[-1] - m_[0] == len(m_) - 1
                        else ", ".join(MONTHS[m - 1] for m in m_))
                notes.append(f"{span}: "
                             f"{lab} with recorded days of {src_.replace(' and ', '/')}")
        elif len(g):
            notes.append(f"{', '.join(MONTHS[m - 1] for m in g.month)}: {lab}")
    iss = [l for l in issues if l.startswith(sid + ":")]
    if iss and not metered:
        notes.append("util. mismatch")
    n_over = int(s.get("sessions_over_capacity", 0) or 0)
    if n_over:
        notes.append(f"{n_over:,} sessions > {int(s.n_chargers)} CP at once")
    return dict(sid=sid, meta=meta, cfg=cfg, ref=ref, d=d, day=day, n_day=n_day, sess_open_day=sess_open_day, dur=dur,
                util=util, wrow=wrow, ckw=ckw, pmin=peaks.min(), pmax=peaks.max(), gfc=gfc, s=s, notes=notes,
                mc=mc, kwh_sess=ses.energy_kwh.mean(), n_open=int(open_m.sum()), metered=metered)


def k(x):
    return f"{x/1e3:,.1f}"


# ------------------------------------------------------------------ one-pager
def one_pager(slide, D):
    strip(slide, KEEP)
    sid, s, ref, cfg, wrow, meta = D["sid"], D["s"], D["ref"], D["cfg"], D["wrow"], D["meta"]
    grid_kwh = ref.energy_mwh * 1000
    dlv_kwh = grid_kwh * EFF
    # commodity = baseline sourcing strategy (day-ahead incl. supplier service fee), as on the dashboard
    com, gcap, gen, met, lev = (ref[f"src_{STRAT}_energy_eur"], ref.grid_fee_capacity_eur, ref.grid_fee_energy_eur,
                                ref.grid_fee_metering_eur, ref.levies_eur)
    gf = gcap + gen
    tot = com + gf + lev + met
    assert abs(tot - ref[f"src_{STRAT}_total_eur"]) < 1, (sid, tot, ref[f"src_{STRAT}_total_eur"])
    ctd = lambda e: e / dlv_kwh * 100
    above = bool(ref.tariff_above_threshold)
    lp = D["gfc"]["lp_above_eur_per_kw_a"] if above else D["gfc"]["lp_below_eur_per_kw_a"]
    ap = D["gfc"]["ap_above_ct_per_kwh"] if above else D["gfc"]["ap_below_ct_per_kwh"]
    cap_ph = any(k in meta["grid_cap_source"] for k in ("ASSUMPTION", "PLACEHOLDER"))   # PLACEHOLDER: batches before 2026-12-03
    metered = D["metered"]
    place = str(wrow.city)
    shares = dict(Commodity=com / tot, Grid=gf / tot, Levies=lev / tot)
    big = max(shares, key=shares.get)
    bigtxt = {"Commodity": "commodity is", "Grid": "grid fees are", "Levies": "taxes and levies are"}[big]

    set_para(shp(slide, 13), 0, "Site one-pager")
    set_para(shp(slide, 3), 0, f"{sid} {place} ({s.cpo}): EUR {tot/1e3:,.0f}k/a or {ctd(tot):.1f} ct/kWh delivered; "
                               f"{bigtxt} the largest block at {shares[big]*100:.0f}% of cost")

    # ---------------- column A: site & inputs
    xA, wA = 58, 300
    header(slide, "SITE & INPUTS", xA, 150, wA)
    ph = box(slide, xA, 184, wA, 90, fill=RGBColor(0xE7, 0xE9, 0xEC))
    ph.text_frame.text = "Site photo to be added"
    ph.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
    r = ph.text_frame.paragraphs[0].runs[0]; r.font.size = Pt(9); r.font.name = "Montserrat"; r.font.color.rgb = RGBColor(0x7F, 0x7F, 0x7F)
    mix = str(wrow.charger_mix).replace(";", ", ").replace("x", "× ")
    cap_txt = f"Grid connection: {meta['grid_cap_kw']:,.0f} kW" + (f" ({meta['grid_cap_kw'] / meta['installed_kw']:.0%} of installed)" if cap_ph else "")
    text(slide, xA, 278, wA, 92, [
        (str(wrow.site_name), dict(bold=True, size=10, theme=MSO_THEME_COLOR.ACCENT_1, after=1)),
        (f"{str(wrow.postcode).split('.')[0].zfill(5)} {wrow.city} | CPO: {s.cpo}", dict(size=8, after=0)),
        (f"{int(s.n_chargers)} CP ({mix} kW), {s.installed_kw:,.0f} kW installed", dict(size=8, after=0)),
        (f"DSO: {wrow.dso_name}, {'MV' if str(wrow.voltage_level).upper() in ('MS', 'MV') else str(wrow.voltage_level)}", dict(size=8, after=0)),
        (cap_txt, dict(size=8, flag="F1" if cap_ph else None)),
    ])
    met_cfg = D["gfc"]["metering_fee_eur_a"]
    notes = "; ".join(D["notes"])
    mtag = ""
    rows = [["Input 2025", "Value used"],
            ["Sessions/day", (f"Ø {D['sess_open_day']:.1f}{mtag} ({D['n_open']} months open)", None if metered else "F8")],
            ["Plug-in time", f"Ø {D['dur']:.0f} min{mtag}"],
            ["Utilisation (CR)", (f"{D['util']:.1f}%" + (" (reference only)" if metered else ""),
                                  "F7" if (D["notes"] and not metered) else None)],
            ["Demand data", (notes if notes else ("Session list, no gaps" if metered else "no gaps or flags"),
                             "F7" if notes else None)],
            ["Arrival SoC", (f"{SOC_Q[0]:.0f} - {SOC_Q[1]:.0f}% (P10 - P90), " + (f"to {SOC_T:.0f}%" if STOP else "no stop"), "F2")],
            ["Curves", (f"{meta.get('n_curves', 133)} Fastned, {D['pmin']:.0f} - {D['pmax']:.0f} kW", "F3")],
            ["Arrival profile", ("recorded start times", None) if metered else ("generic HPC profile", "F4")],
            ["Tariff < 2,500 h", f"{D['gfc']['lp_below_eur_per_kw_a']:.2f} EUR/kW; {D['gfc']['ap_below_ct_per_kwh']:.2f} ct/kWh"],
            ["Tariff ≥ 2,500 h", f"{D['gfc']['lp_above_eur_per_kw_a']:.2f} EUR/kW; {D['gfc']['ap_above_ct_per_kwh']:.2f} ct/kWh"],
            ["Metering", (f"EUR {met_cfg:,.0f}/a" if met_cfg else "EUR 0 (missing)", None if met_cfg else "F6")],
            ["Sourcing", (f"Day-ahead + fee {FEE:g} EUR/MWh", "F13")]]
    table_from(SRC["xtable"], slide, xA, 374, [100, 200], rows, 19, size=8)

    # ---------------- column B: load profile & annual load
    d = D["d"]
    xB, wB = 372, 500
    dd = pd.Timestamp(D["day"]).strftime("%d %b %Y").upper()
    header(slide, f"LOAD PROFILE – {dd} (AVG. WEEKDAY)", xB, 150, wB)
    u = clone(SRC["unit"], slide, xB, 182, wB, 20)
    set_para(u, 0, f"Grid load in kW, 15-min average | {d.energy_kwh.sum()/1000:.2f} MWh, {D['n_day']} session{'s' if D['n_day'] != 1 else ''} on this day")
    tg = clone(SRC["tag"], slide, xB + wB - 118, 182, 118, 20)
    cats = d.timestamp.dt.strftime("%H:%M").tolist()
    kw = (d.energy_kwh * 4).round(1).tolist()
    cd = CategoryChartData(); cd.categories = cats; cd.add_series("Grid load (kW)", kw)
    gfr, ch = chart_from_template(slide, "chart2", xB, 200, wB, 150, cd)
    pk = int(np.argmax(kw))
    for tag in ("c:dPt", "c:dLbl"):
        for e in ch._chartSpace.iter(qn(tag)):
            e.find(qn("c:idx")).set("val", str(pk))
    u2 = clone(SRC["unit"], slide, xB, 352, wB, 20)
    set_para(u2, 0, "Grid energy in kWh per 15 min (bars) vs. day-ahead price in EUR/MWh (line)")
    cd = CategoryChartData(); cd.categories = cats
    cd.add_series("Modelled grid energy (kWh per 15 min)", d.energy_kwh.round(1).tolist())
    cd.add_series("Day-ahead price DE/LU (EUR/MWh)", d.da_price.round(2).tolist())
    gfr2, ch2 = chart_from_template(slide, "chart3", xB, 368, wB, 182, cd)
    if d.da_price.min() < 0:
        for m in ch2._chartSpace.iter(qn("c:min")):
            m.getparent().remove(m)
    for lg in ch2._chartSpace.iter(qn("c:legend")):
        lg.getparent().remove(lg)
    header(slide, "ANNUAL LOAD 2025 (MODELLED)", xB, 556, wB)
    tw = (wB - 3 * 6) / 4
    kpis = [(f"{ref.energy_mwh/1000:.2f} GWh" if ref.energy_mwh >= 1000 else f"{ref.energy_mwh:,.0f} MWh", "grid import"),
            (f"{ref.peak_15min_kw:,.0f} kW", "15-min peak"),
            (f"{ref.full_load_hours:,.0f} h", "full-load hours"),
            (f"{ref.mean_session_kwh:.1f} kWh", "per session")]
    for i, (v, l) in enumerate(kpis):
        t = clone(SRC["kpi"], slide, xB + i * (tw + 6), 590, tw, 78)
        set_para(t, 0, v); set_para(t, 1, l)
        for r in t.text_frame.paragraphs[0].runs: r.font.size = Pt(13)
        for r in t.text_frame.paragraphs[1].runs: r.font.size = Pt(8)

    # ---------------- column C: cost & grid fees
    xC, wC = 886, 400
    header(slide, "TOTAL COST 2025", xC, 150, wC)
    cd = CategoryChartData(); cd.categories = [sid]
    for n, v in [("Commodity", com), ("Grid fees", gf), ("Levies / taxes", lev), ("Others", met)]:
        cd.add_series(n, [round(v / 1e3, 1)])
    gfr3, ch3 = chart_from_template(slide, "chart4", xC, 186, 128, 290, cd)
    lv_ser = ch3.plots[0].series[2]; lv_ser.format.fill.solid(); lv_ser.format.fill.fore_color.rgb = LEVIES
    for p in ch3._chartSpace.iter(qn("a:defRPr")):
        if p.get("sz") == "1000": p.set("sz", "900")
    for e in ch3._chartSpace.iter(qn("c:showSerName")):
        e.set("val", "0")
    fmt = "0.0" if tot < 20e3 else "0"
    for e in ch3._chartSpace.iter(qn("c:numFmt")):
        if e.getparent().tag == qn("c:dLbls"):
            e.set("formatCode", fmt)
    for dl in ch3._chartSpace.iter(qn("c:dLbls")):
        for bp in dl.iter(qn("a:bodyPr")):
            bp.set("wrap", "none")
    for e in ch3._chartSpace.iter(qn("c:gapWidth")):
        e.set("val", "15")
    for e in list(ch3._chartSpace.iter("{http://schemas.microsoft.com/office/drawing/2012/chart}layout")):
        e.getparent().remove(e)
    t = clone(SRC["total"], slide, xC + 140, 184, wC - 140, 46)
    set_para(t, 0, f"EUR {tot/1e3:,.1f}k/a"); set_para(t, 1, f"{ctd(tot):.1f} ct/kWh delivered")
    for r in t.text_frame.paragraphs[0].runs: r.font.size = Pt(16)
    for r in t.text_frame.paragraphs[1].runs: r.font.size = Pt(10)
    rows = [["Category", "EUR k/a", "Share", "ct/kWh"],
            [("■ Commodity", "F13"), k(com), f"{com/tot*100:.0f}%", f"{ctd(com):.1f}"],
            ["■ Grid fees", k(gf), f"{gf/tot*100:.0f}%", f"{ctd(gf):.1f}"],
            [("■ Levies", "F9"), k(lev), f"{lev/tot*100:.0f}%", f"{ctd(lev):.1f}"],
            [("■ Others", None if met else "F6"), k(met), f"{met/tot*100:.0f}%", f"{ctd(met):.2f}"],
            ["Total", k(tot), "100%", f"{ctd(tot):.1f}"]]
    g = table_from(SRC["ctable"], slide, xC + 140, 236, [104, 52, 48, 56], rows, 30, size=8)
    tb = g.table
    # restore the total row look (last row of template = total style)
    tot_tr = copy.deepcopy(SRC["ctable"].table._tbl.findall(qn("a:tr"))[-1])
    for e in list(tot_tr.iter("{http://schemas.microsoft.com/office/drawing/2014/main}rowId")):
        ext = e.getparent(); lst = ext.getparent(); lst.getparent().remove(lst)
    trs = tb._tbl.findall(qn("a:tr"))
    tcs_src = tot_tr.findall(qn("a:tc"))
    keep_tcs = [tcs_src[0], tcs_src[2], tcs_src[3], tcs_src[4]]
    for tc in tot_tr.findall(qn("a:tc")):
        tot_tr.remove(tc)
    for tc in keep_tcs:
        tot_tr.append(tc)
    tot_tr.set("h", trs[-1].get("h"))
    trs[-1].addprevious(tot_tr); tb._tbl.remove(trs[-1])
    for c, v in enumerate(rows[-1]):
        set_para(None, 0, v, tf=tb.cell(5, c).text_frame)
        for r in tb.cell(5, c).text_frame.paragraphs[0].runs: r.font.size = Pt(8)
    text(slide, xC + 140, 418, wC - 140, 58, [(LEV_TXT, dict(size=7, color=RGBColor(0x59, 0x59, 0x59)))])

    header(slide, f"GRID FEES {YEAR}", xC, 484, wC)
    tier = "≥ 2,500 h/a" if above else "< 2,500 h/a"
    allr = D['mc'].tariff_above_threshold.mean()
    text(slide, xC, 518, 246, 92, [
        (f"Energy {ref.energy_mwh:,.0f} MWh × {ap:.2f} ct = EUR {gen/1e3:,.1f}k", dict(size=8, after=3)),
        (f"Demand {ref.peak_15min_kw:,.0f} kW × {lp:.2f} EUR/kW = EUR {gcap/1e3:,.1f}k", dict(size=8, after=3)),
        (f"Tier {tier}: {ref.full_load_hours:,.0f} full-load hours" + (" (all runs)" if allr in (0, 1) else f" ({allr*100:.0f}% of runs above)"), dict(size=8)),
    ])
    rs = clone(SRC["result"], slide, xC + 250, 518, wC - 250, 92)
    ensure_paras(rs, 3)
    set_para(rs, 0, "GRID FEES"); set_para(rs, 1, f"EUR {gf/1e3:,.1f}k/a")
    set_para(rs, 2, f"{ctd(gf):.1f} ct/kWh delivered")
    for i, sz in enumerate([8, 13, 8]):
        for r in rs.text_frame.paragraphs[i].runs: r.font.size = Pt(sz)
    she = gen / gf
    be = clone(SRC["bar_e"], slide, xC, 620, wC * she, 46)
    bp = clone(SRC["bar_p"], slide, xC + wC * she, 620, wC * (1 - she), 46)
    p0 = be.text_frame.paragraphs[0]; p0.runs[0].text = "Energy " if she > .2 else ""; p0.runs[1].text = f"{she*100:.0f}%"
    p0 = bp.text_frame.paragraphs[0]; p0.runs[0].text = "Demand " if she < .8 else ""; p0.runs[1].text = f"{(1-she)*100:.0f}%"
    for b_ in (be, bp):
        for r in b_.text_frame.paragraphs[0].runs: r.font.size = Pt(9)
        b_.text_frame.paragraphs[0]._p.findall(qn("a:br")) and [b_.text_frame.paragraphs[0]._p.remove(x) for x in b_.text_frame.paragraphs[0]._p.findall(qn("a:br"))]

    # ---------------- footnote
    f = shp(slide, 47)
    n_runs = len(D["mc"])
    p10, p90 = s[f"src_{STRAT}_eur_mwh_total_p10"], s[f"src_{STRAT}_eur_mwh_total_p90"]
    if metered:
        what = "Session times from the session list, energy modelled. "
        src = f"Source: Charging Radar session list {YEAR}; SMARD day-ahead {YEAR}; {wrow.dso_name} tariff {YEAR}; Fastned charging curves; P3 analysis"
    else:
        what = "Sessions synthetic (monthly Charging Radar data). "
        src = f"Source: Charging Radar; SMARD day-ahead {YEAR}; {wrow.dso_name} tariff {YEAR}; Fastned charging curves; P3 analysis"
    a, b = set_lines(f, f"Note: red F = open point (last slide). {what}Reference run = total cost per MWh closest to median of {n_runs} "
                        f"(P10 - P90 {p10:.0f} - {p90:.0f} EUR/MWh). Delivered = grid import x {EFF:.0%}.",
                     src)


# ------------------------------------------------------------------ overview slides (from first draft)
def card(slide, x, y, w, h, title, body, flag=None):
    c = clone(SRC["kpi"], slide, x, y, w, h)
    tf = c.text_frame; tf.vertical_anchor = MSO_ANCHOR.TOP
    for p in tf.paragraphs: p.alignment = PP_ALIGN.LEFT
    set_para(c, 0, title); set_para(c, 1, body, flag)
    for r in tf.paragraphs[0].runs: r.font.size = Pt(14)
    for r in tf.paragraphs[1].runs: r.font.size = Pt(10)


def overview(s12, s13, s14):
    for sl, lab in ((s12, f"All {N_SITES} sites"), (s13, f"{N_CPO} CPOs"), (s14, "Open points")):
        strip(sl, KEEP); set_para(shp(sl, 13), 0, lab)
    sites = ss.copy()
    # baseline strategy totals (day-ahead incl. supplier service fee); grid fees and levies do not depend on it
    sites["tot"] = sites[f"src_{STRAT}_eur_mwh_total"]
    sites["g"] = sites.grid_fee_eur / sites.energy_mwh
    sites["l"] = sites.levies_eur / sites.energy_mwh
    sites["e"] = sites.tot - sites.g - sites.l
    sites["tot_eur"] = sites.tot * sites.energy_mwh
    sites["nocap"] = sites.total_eur_mwh_nocap + (sites.tot - sites.total_eur_mwh)
    small = sites[sites.n_chargers == 2]; big = sites[sites.energy_mwh > 1000]
    who = f"sites of {N_CPO} CPOs" if N_CPO > 2 else " and ".join(ORDER) + " sites"
    sess_txt = "sessions from session lists" if ALL_METERED else "metered or synthetic sessions (see one-pagers)"
    src_txt = "Charging Radar session lists" if ALL_METERED else "Charging Radar session lists and monthly data"
    set_para(shp(s12, 3), 0, f"Across the {N_SITES} {who}, modelled {YEAR} cost ranges from {sites.tot.min():.0f} to "
                             f"{sites.tot.max():.0f} EUR/MWh; grid fees drive the spread, commodity and levies are nearly flat.")
    header(s12, f"TOTAL COST PER MWH GRID IMPORT BY SITE, {YEAR} (P50)", 58, 150, 850)
    cd = CategoryChartData()
    cd.categories = [f"{r.cpo} | {r.site_id.split('_')[1]}" for r in sites.itertuples()]
    cd.add_series("Commodity", sites.e.round(1).tolist())
    cd.add_series("Grid fees", sites.g.round(1).tolist())
    cd.add_series("Levies / taxes", sites.l.round(1).tolist())
    g = s12.shapes.add_chart(XL_CHART_TYPE.COLUMN_STACKED, int(58 * U), int(184 * U), int(850 * U), int(445 * U), cd)
    c = g.chart
    c.font.size = Pt(8); c.font.name = "Montserrat"; c.font.color.rgb = RGBColor(0x33, 0x33, 0x33)
    c.has_legend = True; c.legend.position = XL_LEGEND_POSITION.TOP; c.legend.include_in_layout = False; c.legend.font.size = Pt(9)
    for ser, th in zip(c.series, [MSO_THEME_COLOR.ACCENT_1, MSO_THEME_COLOR.ACCENT_5, None]):
        ser.format.fill.solid()
        if th is None: ser.format.fill.fore_color.rgb = LEVIES       # taxes and levies always grey
        else: ser.format.fill.fore_color.theme_color = th
    c.plots[0].gap_width = 40; c.plots[0].overlap = 100
    va = c.value_axis; va.major_gridlines.format.line.color.rgb = RGBColor(0xDF, 0xE2, 0xE6); va.format.line.fill.background()
    va.tick_labels.number_format = "#,##0"; va.tick_labels.number_format_is_linked = False
    ca = c.category_axis; ca.tick_labels.font.size = Pt(7); ca.format.line.color.rgb = RGBColor(0x7F, 0x7F, 0x7F)
    ca._element.get_or_add_txPr().find(qn("a:bodyPr")).set("rot", "-5400000")
    u = clone(SRC["unit"], s12, 58, 184, 300, 24); set_para(u, 0, "EUR per MWh grid import")
    n_above = int((sites.tariff_above_2500h_share_runs > 0).sum())
    tier = (f"All {N_SITES} sites stay below 2,500 full-load hours (low demand charge, high energy charge)." if n_above == 0
            else f"{N_SITES - n_above} of {N_SITES} sites stay below 2,500 full-load hours (low demand charge, high energy charge).")
    card(s12, 925, 150, 361, 150, f"Grid fees: {sites.g.min():.0f} - {sites.g.max():.0f} EUR/MWh",
         f"{tier} Low utilisation and the DSO tariff level make grid fees the largest and most variable block.")
    if len(small):
        if len(big) > 1:
            big_txt = f"; the {len(big)} sites above 1 GWh from {big.tot.min():.0f} to {big.tot.max():.0f} EUR/MWh (also reduced § 19 rate)"
        elif len(big) == 1:
            big_txt = f"; the one site above 1 GWh ({big.site_id.iloc[0]}) {big.tot.iloc[0]:.0f} EUR/MWh (also reduced § 19 rate)"
        else:
            big_txt = ""
        card(s12, 925, 310, 361, 150, f"Small sites: up to {small.tot.max():.0f} EUR/MWh",
             f"The {len(small)} sites with 2 charge points range from {small.tot.min():.0f} to {small.tot.max():.0f} EUR/MWh{big_txt}.")
        dcap = small.nocap - small.tot
        card(s12, 925, 470, 361, 159, "Grid cap matters at small sites",
             f"The assumed cap ({CAP_TXT} of installed power by use case) is below 2 chargers at full power at 2-point sites and lowers their cost by "
             f"{dcap.min():.0f} - {dcap.max():.0f} EUR/MWh vs. no cap, with up to {small.sessions_curtailed_pct.max():.1f}% of sessions slowed down. "
             "The connection size is an agreed assumption for every site.", "F1")
    set_lines(shp(s12, 47), f"Note: P50 of {META0['runs']} runs per site (one-pagers: reference run, can differ slightly); {sess_txt}; "
                            f"commodity = day-ahead {YEAR} + supplier service fee {FEE:g} EUR/MWh, no PPA. Average over these sites {sites.tot_eur.sum()/sites.energy_mwh.sum():.0f} EUR/MWh.",
              f"Source: {src_txt}; SMARD; DSO tariffs {YEAR} per site workbook; Fastned charging-curve databank; P3 analysis")

    c_ = cpo.set_index("cpo").loc[ORDER].copy()
    c_["tot"] = c_[f"src_{STRAT}_eur_mwh_total"]
    c_["en"] = c_[f"src_{STRAT}_eur_mwh_energy"]
    c_["nocap"] = c_.eur_mwh_total_nocap + (c_.tot - c_.eur_mwh_total)
    if N_CPO > 1:
        lead = (f"At CPO level, modelled {YEAR} cost ranges from {c_.tot.min():.0f} EUR/MWh ({c_.tot.idxmin()}) to "
                f"{c_.tot.max():.0f} EUR/MWh ({c_.tot.idxmax()}); large, well-used sites pull the average down.")
    else:
        lead = f"{ORDER[0]}: modelled {YEAR} cost {c_.tot.iloc[0]:.0f} EUR/MWh over its sites."
    set_para(shp(s13, 3), 0, lead)
    header(s13, f"COST PER CPO, SUM OVER ITS SITES, {YEAR}", 58, 150, 1228)
    E = sites.energy_mwh.sum()
    rows = [["CPO", "Grid import GWh", "Peak sum MW", "Commodity EUR/MWh", "Grid fees EUR/MWh", "Levies EUR/MWh",
             "Total EUR/MWh P50 (P10 - P90)", "Total without cap EUR/MWh"]]
    for n, r in c_.iterrows():
        rows.append([f"■ {n}", f"{r.energy_mwh/1000:.2f}", f"{r.peak_15min_kw/1000:.1f}", f"{r.en:.0f}", f"{r.eur_mwh_grid:.0f}",
                     f"{r.eur_mwh_levies:.0f}",
                     f"{r.tot:.0f} ({r[f'src_{STRAT}_eur_mwh_total_p10']:.0f} - {r[f'src_{STRAT}_eur_mwh_total_p90']:.0f})",
                     f"{r.nocap:.0f}"])
    rows.append([f"All {N_SITES} sites", f"{E/1000:.2f}", f"{sites.peak_15min_kw.sum()/1000:.1f}", f"{(sites.e*sites.energy_mwh).sum()/E:.0f}",
                 f"{sites.grid_fee_eur.sum()/E:.0f}", f"{sites.levies_eur.sum()/E:.0f}", f"{sites.tot_eur.sum()/E:.0f}",
                 f"{(sites.nocap*sites.energy_mwh).sum()/E:.0f}"])
    g = table_from(SRC["ctable"], s13, 58, 192, [150, 120, 130, 150, 150, 150, 200, 178], rows, 40, size=10)
    tb = g.table
    for r_ in range(len(rows)):
        for c2 in range(1, 8):
            tb.cell(r_, c2).text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
    for c2 in range(8):
        for run in tb.cell(len(rows) - 1, c2).text_frame.paragraphs[0].runs:
            run.font.bold = True; run.font.color.theme_color = MSO_THEME_COLOR.ACCENT_1
    ky = 192 + len(rows) * 40 + 25
    card(s13, 58, ky, 400, 140, "Commodity is almost the same for all",
         f"{c_.en.min():.0f} - {c_.en.max():.0f} EUR/MWh: every CPO buys at the same {YEAR} day-ahead curve with the same supplier service fee. "
         "Load shape differences move it by a few EUR/MWh only.", "F13")
    card(s13, 472, ky, 400, 140, "Grid fees separate the CPOs" if N_CPO > 1 else "Grid fees vary by site",
         (f"{c_.eur_mwh_grid.min():.0f} EUR/MWh ({c_.eur_mwh_grid.idxmin()}) to {c_.eur_mwh_grid.max():.0f} EUR/MWh ({c_.eur_mwh_grid.idxmax()}). "
          if N_CPO > 1 else "") + "Sites with few sessions spread the annual demand charge over little energy.")
    mix = "; ".join(f"{n}: {int((sites[sites.cpo == n].energy_mwh > 1000).sum())} above 1 GWh, "
                    f"{int((sites[sites.cpo == n].n_chargers == 2).sum())} with 2 CP" for n in ORDER)
    card(s13, 886, ky, 400, 140, "The selection drives the ranking",
         f"A few sites per CPO is a sample, not the network ({mix}). Compare like-for-like site types before concluding.")
    set_lines(shp(s13, 47), "Note: per Monte Carlo run the cost of the CPO's sites is summed, then P10 / P50 / P90 are taken; peak sum = sum of site "
                            "peaks (not simultaneous). Same placeholders as on the one-pagers.",
              f"Source: {src_txt}; SMARD; DSO tariffs {YEAR} per site workbook; Fastned charging-curve databank; P3 analysis")

    header(s14, "PLACEHOLDERS AND OPEN POINTS (RED F-NUMBERS ON THE ONE-PAGERS, SAME AS THE DASHBOARD)", 58, 150, 1228)
    snap = {x: yaml.safe_load(open(B + x + "/config_snapshot.yaml", encoding="utf8")) for x in sites.site_id}
    n_met0 = sum(1 for x in sites.site_id if not snap[x]["grid_fees"]["metering_fee_eur_a"])
    n_syn = int((sites.session_source != "metered").sum())
    over = sites[sites.sessions_over_capacity > 0] if "sessions_over_capacity" in sites else sites.iloc[0:0]
    all_s = pd.read_csv(B + "sites_summary.csv")
    others = sorted(set(all_s.cpo) - set(ORDER))
    waiting = sorted(set(all_s[all_s.session_source != "metered"].cpo) - set(ORDER))   # CPOs still without session lists
    lev_up = sum(v["up_to"] if isinstance(v, dict) else v for v in LEV.values())
    rb = dflags[dflags.site_id.isin(sites.site_id) & dflags.status.isin(["gap_filled", "replaced"])]
    def span_(ms):
        ms = sorted(ms)
        return (f"{MONTHS[ms[0] - 1]}-{MONTHS[ms[-1] - 1]}" if len(ms) > 1 and ms[-1] - ms[0] == len(ms) - 1
                else "/".join(MONTHS[m - 1] for m in ms))
    n_rb = rb.site_id.nunique()
    fill_txt = (f"{n_rb} sites have months rebuilt from recorded days of neighbouring months (gaps, months before opening; "
                "see the one-pagers)") if len(rb) else ""
    over_txt = (f"{', '.join(over.site_id)}: more sessions at once than modelled chargers on some days" if len(over) else "")
    SRCF = CFG0["sourcing"]
    fwd = SRCF["forward"]["prices_eur_mwh"]
    ppa_ = next((v["ppa_price_eur_mwh"] for v in SRCF["strategies"].values() if v.get("ppa_share")), None)
    seas = next((v["hedge_ratio"] for k_, v in SRCF["strategies"].items() if k_ != STRAT and any(v["hedge_ratio"])), [0] * 4)
    flags = [
        ("F1", "Grid connection size", f"{CAP_TXT} of installed DC power by use case (agreed assumption)", "None (agreed)"),
        ("F2", "Battery level on arrival", f"Beta({_beta['a']:g}, {_beta['b']:g}): P10 - P90 {SOC_Q[0]:.0f} - {SOC_Q[1]:.0f}%, "
         + (f"target {SOC_T:.0f}%" if STOP else "no stop: departure from plug-in time"), "Measured arrival level or energy per session"),
        ("F3", "Vehicle mix", "Equal weight per Fastned charging curve, not market shares", "Registration-based weights (brand, model)"),
    ]
    if n_syn:
        flags.append(("F4", "Arrival time profile", f"Generic fast-charging hourly profile for the {n_syn} sites without session lists",
                      "Hourly arrival profile per operator or site"))
    flags += [
        ("F5", f"Hedge and PPA prices {YEAR}", f"Peak forwards {' / '.join(f'{fwd[q]:.0f}' for q in ('Q1', 'Q2', 'Q3', 'Q4'))} EUR/MWh (Q1 to Q4, "
         f"Cal-{str(YEAR)[2:]} peak traded in {YEAR - 1})" + (f"; PV-PPA {ppa_:.2f} EUR/MWh" if ppa_ else ""), "Actual hedge prices and fixing dates"),
        ("F6", "Metering fee", f"EUR 0 for {n_met0} of {N_SITES} sites (no value in the workbook)", "Metering fee per site; number of metering points"),
        ("F7", "Demand data gaps", "; ".join(x for x in (fill_txt, over_txt) if x) or "No gaps in the session lists",
         "Confirm gaps vs. closures and charger count changes"),
    ]
    if n_syn:
        flags.append(("F8", "Modelled sessions", f"{n_syn} sites from monthly Charging Radar data", "Session lists" + (f" for {', '.join(waiting)}" if waiting else "")))
    flags += [
        ("F9", f"Taxes and levies {YEAR}", f"{lev_up:.3f} ct/kWh up to 1 GWh; no exemptions, VAT excluded", "Confirm rates, concession fee category, exemptions"),
        ("F10", "Grid operator per site", f"From the site address, {YEAR} price sheet, medium voltage", "Confirm operator and voltage level"),
        ("F11", "Losses", f"Charger efficiency {EFF:.0%} only; no auxiliary load or transformer losses", "Typical auxiliary load and transformer loss"),
        ("F12", "Value of energy not delivered", f"{LOST_VAL:,.0f} EUR/MWh lost charging margin; used only to weigh the grid connection size",
         "Margin per MWh charged, or an agreed value"),
        ("F13", "Supplier and trading terms", f"Supplier service fee {FEE:g} EUR/MWh on all energy; transaction cost {SRCF['transaction_cost_eur_mwh']:g} EUR/MWh hedged; "
         "surplus sold back at day-ahead", "Supplier offer: service fee, base fee, sell-back terms"),
        ("F14", "Hedge shares and PPA terms", f"Share of the expected peak-hour energy per quarter, seasonal {' / '.join(f'{x:.0%}' for x in seas)} "
         "(Q1 to Q4); solar PPA pay as produced", "Confirm the hedge share basis"),
    ]
    if YRS is not None:
        ya, yc = YRS["meta"]["years"]
        fq = YRS["quarters"].set_index(["year", "quarter"]).forward_eur_mwh
        fc = YRS["fee_counts"]
        flags += [
            ("F15", f"Taxes and levies {yc}", f"Published {yc} rates, {sum(v['up_to'] if isinstance(v, dict) else v for v in YRS['meta']['levy_rates'][str(yc)].values()):.3f} "
             "ct/kWh up to 1 GWh", f"Team table of the {yc} rates"),
            ("F16", f"Grid tariffs {yc}", f"{fc['sheet']} operators from their {yc} price sheets, {fc['derived']} from the BNetzA monitoring list",
             f"{yc} price sheets of the remaining operators"),
            ("F17", f"Demand in {yc}", f"Modelled {ya} load shifted {YRS['meta']['shift_days']} days; no {yc} session lists", "None (agreed)"),
            ("F18", f"Hedge and PPA prices {yc}", f"Peak forwards {' / '.join(f'{fq[(yc, q)]:.0f}' for q in ('Q1', 'Q2', 'Q3', 'Q4'))} EUR/MWh "
             f"(Cal-{str(yc)[2:]} peak, EEX quarterly factors); PPA {YRS['meta']['sourcing_compare_year']['ppa_price_eur_mwh']:.2f} EUR/MWh",
             "Actual hedge prices and fixing dates"),
        ]
    if others:
        flags.append(("", "Next", f"One-pagers for {', '.join(others)} to follow" + (" when their session lists arrive" if waiting else ""),
                      "Session lists" if waiting else "None"))
    n_open = sum(1 for f_ in flags if f_[0] and not f_[3].startswith("None"))
    set_para(shp(s14, 3), 0, f"{n_open} inputs are assumptions or still open; the grid connection size (F1)"
                             + (" and the demand in the price year comparison (F17) are" if YRS is not None else " is") + " agreed.")
    rows = [["#", "Item", "Value used now", "Input needed"]] + [list(f_) for f_ in flags]
    rh = 34 if len(rows) <= 13 else 26
    g = table_from(SRC["ctable"], s14, 58, 190, [55, 245, 600, 328], rows, rh, size=9 if rh == 34 else 8)
    tb = g.table
    for r_ in range(len(rows)):
        for c2 in range(4):
            tb.cell(r_, c2).text_frame.paragraphs[0].alignment = PP_ALIGN.LEFT
        if r_:
            for run in tb.cell(r_, 0).text_frame.paragraphs[0].runs:
                run.font.color.rgb = RED; run.font.bold = True
    times = ("session times from the session lists" if ALL_METERED
             else "session times from session lists where one exists, synthetic otherwise")
    set_lines(shp(s14, 47), f"Note: batch {BATCH_ID}. Energy per session, load and cost modelled; {times}. "
                            "F10, F11 apply to all sites; F12 to F18 are on the sensitivity and price year slides.",
              "Source: P3 analysis")


# ------------------------------------------------------------------ sensitivity and price year slides
GREEN, BLUE, NAVY, PURPLE, PINK = (RGBColor.from_string(c) for c in ("005B4C", "0000FF", "00002C", "6544FE", "FF7F69"))
NOTE = RGBColor(0x59, 0x59, 0x59)


def new_slide_like(src):
    """Empty copy of a raw overview slide: master elements only (title, tabs, footer, footnote)."""
    s = prs.slides.add_slide(src.slide_layout)
    for ph in list(s.placeholders):
        ph._element.getparent().remove(ph._element)
    for sh in src.shapes:
        if sh.shape_id not in KEEP:
            continue
        el = copy.deepcopy(sh._element)
        for e in el.iter():
            for att in (qn("r:id"), qn("r:embed"), qn("r:link")):
                rid = e.get(att)
                if rid:
                    rel = src.part.rels[rid]
                    e.set(att, s.part.relate_to(rel.target_ref, rel.reltype, is_external=True) if rel.is_external
                          else s.part.relate_to(rel._target, rel.reltype))
        s.shapes._spTree.append(el)
    return s


def section(slide, label, step):
    """Tab label and active flow step: step 'sens' lights up 'Sensitivities and Implications'."""
    strip(slide, KEEP)
    set_para(shp(slide, 13), 0, label)
    if step == "sens":
        shp(slide, 38).left = shp(slide, 12).left     # dim 'Cost calculation' instead of 'Sensitivities'


def chart(slide, kind, x, y, w, h, cats, series, fmt='0.0', labels=True, legend=True, gap=50, overlap=None, label_size=8,
          axis_fmt="#,##0", cat_size=8):
    """Native chart; series = [(name, values, RGBColor)]."""
    cd = CategoryChartData(); cd.categories = cats
    for n, v, _ in series:
        cd.add_series(n, [None if (v_ is None or (isinstance(v_, float) and np.isnan(v_))) else round(float(v_), 2) for v_ in v])
    g = slide.shapes.add_chart(kind, int(x * U), int(y * U), int(w * U), int(h * U), cd)
    c = g.chart
    c.font.size = Pt(8); c.font.name = "Montserrat"; c.font.color.rgb = RGBColor(0x33, 0x33, 0x33)
    c.has_legend = legend and len(series) > 1
    if c.has_legend:
        c.legend.position = XL_LEGEND_POSITION.TOP; c.legend.include_in_layout = False; c.legend.font.size = Pt(8)
    for ser, (_, _, col) in zip(c.series, series):
        ser.format.fill.solid(); ser.format.fill.fore_color.rgb = col
        ser.invert_if_negative = False
    inside = kind == XL_CHART_TYPE.COLUMN_STACKED
    pl = c.plots[0]
    pl.gap_width = gap
    if overlap is not None:
        pl.overlap = overlap
    if labels:
        pl.has_data_labels = True
        dl = pl.data_labels; dl.number_format = fmt; dl.number_format_is_linked = False; dl.font.size = Pt(label_size)
        if inside:                                     # labels sit on the bars: white on dark fills
            for ser, (_, _, col) in zip(c.series, series):
                sdl = ser.data_labels; sdl.number_format = fmt; sdl.number_format_is_linked = False
                sdl.font.size = Pt(label_size)
                sdl.show_value = True
                sdl.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF) if col in (BLUE, NAVY, PURPLE, GREEN, LEVIES) else RGBColor(0x33, 0x33, 0x33)
    va = c.value_axis
    va.major_gridlines.format.line.color.rgb = RGBColor(0xDF, 0xE2, 0xE6); va.format.line.fill.background()
    va.tick_labels.number_format = axis_fmt; va.tick_labels.number_format_is_linked = False
    ca = c.category_axis; ca.tick_labels.font.size = Pt(cat_size); ca.format.line.color.rgb = RGBColor(0x7F, 0x7F, 0x7F)
    from pptx.enum.chart import XL_TICK_LABEL_POSITION
    ca.tick_label_position = XL_TICK_LABEL_POSITION.LOW     # category labels stay outside negative bars
    return c


def unit(slide, x, y, w, t):
    u = clone(SRC["unit"], slide, x, y, w, 20); set_para(u, 0, t)


def sgn(v, d=1):
    return f"{v:+.{d}f}"


def share_txt(v):
    return "base" if v == "as configured" else f"{float(v):.0%}"


def sens_slides(sA, sB, sC):
    bk = SENS["buckets"]
    allb = bk[(bk.level == "ALL")].copy()
    base = allb[allb.base_case].iloc[0]
    BASE_T = base.total_eur_mwh
    NAMES = dict(da_price="Day-ahead price level", grid_cap="Grid connection size", utilization="Sessions per site",
                 metering_fee="Metering fee per site", metering_points="Metering points per site", soc="Battery level on arrival")
    def val_txt(p, v):
        if p == "da_price": return f"{float(v) - 1:+.0%}"
        if p == "utilization": return f"{float(v) - 1:+.0%}"
        if p == "grid_cap": return f"{float(v):.0%} of installed"
        if p == "metering_fee": return f"EUR {float(v):,.0f}/a"
        if p == "metering_points": return f"{int(float(v))}"
        if p == "soc": return "published level" if "published" in str(v) else str(v)
        return str(v)
    rows = []
    _sc = Path(__file__).resolve().parents[2] / "config.yaml"     # sensitivity runs keep no config snapshot
    variants = {q["name"] for q in yaml.safe_load(open(_sc, encoding="utf8")).get("sensitivity", {}).get("parameters", [])
                if q.get("variant_of")}
    for p, g in allb[~allb.base_case & ~allb.parameter.isin(variants)].groupby("parameter", sort=False):
        g = g.copy()
        try:
            g["num"] = g.value.astype(float); g = g.sort_values("num")
        except ValueError:
            pass
        lo, hi = g.iloc[0], g.iloc[-1]
        rows.append(dict(p=p, lo=lo.delta_vs_base_eur_mwh if len(g) > 1 else np.nan, hi=hi.delta_vs_base_eur_mwh,
                         lo_v=val_txt(p, lo.value) if len(g) > 1 else "", hi_v=val_txt(p, hi.value)))
    R = pd.DataFrame(rows)
    R["span"] = np.nanmax(np.abs(R[["lo", "hi"]].values), axis=1)
    R = R.sort_values("span").reset_index(drop=True)            # bar charts draw bottom-up: largest on top
    top = R.iloc[-1]

    # ---------------- A: overview tornado
    section(sA, "Sensitivity overview", "sens")
    set_para(shp(sA, 3), 0, f"{NAMES[top.p]} is the largest lever: {top.lo_v} / {top.hi_v} moves the portfolio by "
                            f"{sgn(top.lo, 0)} / {sgn(top.hi, 0)} EUR/MWh; every other input stays within ±{R.span.iloc[:-1].max():.0f} EUR/MWh")
    header(sA, f"CHANGE IN TOTAL COST VS. BASE CASE ({BASE_T:.0f} EUR/MWH), ALL {N_SITES} SITES, {YEAR}, ONE INPUT AT A TIME", 58, 150, 850)
    cats = [f"{NAMES[r.p]}: " + (f"{r.lo_v} / {r.hi_v}" if isinstance(r.lo_v, str) and r.lo_v else r.hi_v) for r in R.itertuples()]
    c = chart(sA, XL_CHART_TYPE.BAR_CLUSTERED, 58, 200, 850, 430, cats,
              [("Higher (or alternative) setting", R.hi.tolist(), PINK), ("Lower setting", R.lo.tolist(), BLUE)],
              fmt='+0.0;-0.0', overlap=100, gap=45, cat_size=8)
    unit(sA, 58, 184, 400, "EUR per MWh grid import, change vs. base case")
    gc = R.set_index("p")
    def card_for(p):
        r = gc.loc[p]
        return r
    ut, cap, da = card_for("utilization"), card_for("grid_cap"), card_for("da_price")
    com_share = (base.commodity_eur + base.service_fee_eur) / base.total_eur
    _dp = SENS["table"]; _dp = _dp[(_dp.cpo == "ALL") & (_dp.parameter == "da_price") & (_dp.strategy != STRAT)].delta_vs_base_eur_mwh.abs()
    card(sA, 925, 150, 361, 155, f"Price level: {sgn(da.lo, 0)} / {sgn(da.hi, 0)} EUR/MWh",
         f"Commodity is {com_share:.0%} of the cost, so a {da.lo_v} / {da.hi_v} day-ahead level moves the total by about "
         f"{da.hi / BASE_T:.0%}. With the hedging strategies the swing is {_dp.min():.0f} to {_dp.max():.0f} EUR/MWh.")
    card(sA, 925, 315, 361, 155, f"Sessions: {sgn(ut.lo, 1)} / {sgn(ut.hi, 1)} EUR/MWh",
         f"Fewer sessions ({ut.lo_v}) spread the annual demand charge and metering over less energy; "
         f"more sessions ({ut.hi_v}) dilute them. Total cost in EUR rises with the energy.")
    card(sA, 925, 480, 361, 150, f"Grid connection: {sgn(cap.lo, 1)} / {sgn(cap.hi, 1)} EUR/MWh",
         f"A smaller connection lowers the demand charge but leaves energy undelivered; the trade-off is on the next slide.", "F1")
    set_lines(shp(sA, 47), f"Note: P50 of {SENS['runs']} runs per site and scenario, day-ahead only, {YEAR}; one input at a time. "
                           "Metering base = workbook values (mostly EUR 0, F6). Battery level: published arrival level.",
              f"Source: sensitivity run {SENS['id']}; Charging Radar session lists; SMARD; DSO tariffs {YEAR}; P3 analysis")

    # ---------------- B: grid connection size
    section(sB, "Grid connection size", "sens")
    uc = pd.read_csv(CFG0["sites"]["use_case_file"] if Path(CFG0["sites"]["use_case_file"]).is_absolute()
                     else Path(__file__).resolve().parents[2] / CFG0["sites"]["use_case_file"]).set_index("site_id").use_case
    sb = bk[(bk.level == "site") & (bk.parameter == "grid_cap") & ~bk.base_case].copy()
    sb["uc"] = sb.id.map(uc)
    shares = sorted(sb.value.astype(float).unique())
    UCS = [u_ for u_ in ("highway", "urban", "destination") if u_ in set(sb.uc)]
    nd = {u_: [] for u_ in UCS}
    for v in shares:
        g = sb[sb.value.astype(float) == v]
        for u_ in UCS:
            gg = g[g.uc == u_]
            nd[u_].append(gg.energy_not_delivered_mwh.sum() / (gg.grid_energy_mwh.sum() + gg.energy_not_delivered_mwh.sum()) * 100)
    header(sB, "ENERGY NOT DELIVERED BY USE CASE", 58, 150, 600)
    unit(sB, 58, 184, 600, "% of demanded energy, same connection share for every site")
    chart(sB, XL_CHART_TYPE.COLUMN_CLUSTERED, 58, 204, 600, 310, [f"{v:.0%}" for v in shares],
          [(f"{u_.capitalize()} ({(uc == u_).sum()} sites, base {CAP_BY.get(u_, CAP_FRAC):.0%})", nd[u_], col)
           for u_, col in zip(UCS, (NAVY, BLUE, PURPLE))], fmt='0.0', gap=60, label_size=7)
    ab = allb[allb.parameter == "grid_cap"].copy()
    ab["num"] = ab.value.map(lambda v: -1 if v == "as configured" else float(v)); ab = ab.sort_values("num")
    base_incl = base.total_incl_lost_energy_eur / base.grid_energy_mwh
    ab["d_el"] = ab.total_eur_mwh - BASE_T
    ab["d_incl"] = ab.total_incl_lost_energy_eur / ab.grid_energy_mwh - base_incl
    header(sB, f"CHANGE IN TOTAL COST VS. BASE CASE, ALL {N_SITES} SITES", 686, 150, 600)
    unit(sB, 686, 184, 600, "EUR per MWh grid import; base = share by use case")
    abn = ab[ab.value != "as configured"]
    chart(sB, XL_CHART_TYPE.COLUMN_CLUSTERED, 686, 204, 600, 310, [share_txt(v) for v in abn.value],
          [("Electricity cost only", abn.d_el.tolist(), BLUE),
           (f"Incl. energy not delivered at {LOST_VAL:,.0f} EUR/MWh", abn.d_incl.tolist(), PINK)], fmt='+0.0;-0.0', gap=60, label_size=7)
    small = abn.iloc[0]
    best = abn.loc[abn.d_incl.idxmin()]
    hw = nd["highway"][shares.index(0.5)] if "highway" in nd and 0.5 in shares else np.nan
    de = nd["destination"][shares.index(0.5)] if "destination" in nd and 0.5 in shares else np.nan
    set_para(shp(sB, 3), 0, f"A smaller grid connection is cheaper per MWh, but at {float(small.value):.0%} of installed power "
                            f"{small.energy_not_delivered_pct:.1f}% of the energy is not delivered; the base by use case keeps it at "
                            f"{base.energy_not_delivered_pct:.1f}%")
    card(sB, 58, 530, 400, 140, "Electricity cost alone favours small",
         f"{float(small.value):.0%} of installed saves {-small.d_el:.0f} EUR/MWh vs. the base: a lower peak means a lower demand charge. "
         "Energy not delivered is not counted in this view.")
    if best.value == small.value:
        card(sB, 472, 530, 400, 140, "Even valuing lost charging, smaller stays cheaper",
             f"At {LOST_VAL:,.0f} EUR/MWh lost margin, {float(small.value):.0%} is still {sgn(small.d_incl, 1)} EUR/MWh vs. the base. "
             f"The size is a service-level choice: how much energy not delivered is acceptable.", "F12")
    else:
        card(sB, 472, 530, 400, 140, f"Valuing lost charging: lowest at {share_txt(best.value)}",
             f"At {LOST_VAL:,.0f} EUR/MWh lost margin, {float(small.value):.0%} is {sgn(small.d_incl, 1)} EUR/MWh vs. the base and the "
             f"lowest total is at {share_txt(best.value)} ({sgn(best.d_incl, 1)}).", "F12")
    card(sB, 886, 530, 400, 140, "Use case matters more at small sites",
         f"At 50% of installed, highway sites lose {hw:.2f}% and destination sites {de:.2f}%: few chargers mean "
         "simultaneous sessions hit the limit more often.", "F1")
    set_lines(shp(sB, 47), f"Note: one connection share for every site per scenario; base = {CAP_TXT} of installed (F1). "
                           f"Not delivered = demand above the connection limit. Day-ahead only, {YEAR}.",
              f"Source: sensitivity run {SENS['id']}; P3 analysis")

    # ---------------- C: sessions and price level
    section(sC, "Sessions and price level", "sens")
    ub = allb[allb.parameter == "utilization"].copy()
    ub["num"] = ub.value.astype(float); ub = ub.sort_values("num")
    m = ub.grid_energy_mwh
    comps = [("Commodity and supplier service fee", (ub.commodity_eur + ub.service_fee_eur) / m, BLUE),
             ("Grid fees: energy charge and metering", (ub.grid_fees_eur - ub.grid_capacity_charge_eur) / m, PINK),
             ("Grid fees: demand charge", ub.grid_capacity_charge_eur / m, NAVY),
             ("Taxes and levies", ub.levies_eur / m, LEVIES)]
    header(sC, f"COST PER MWH BY SESSION VOLUME, ALL {N_SITES} SITES", 58, 150, 600)
    unit(sC, 58, 184, 600, "EUR per MWh grid import; sessions as % of the base case")
    chart(sC, XL_CHART_TYPE.COLUMN_STACKED, 58, 204, 600, 310, [f"{v:.0%}" for v in ub.num],
          [(n, v.tolist(), col) for n, v, col in comps], fmt='0', gap=55, overlap=100, label_size=8)
    tab = SENS["table"]
    dp = tab[(tab.cpo == "ALL") & (tab.parameter == "da_price")].copy()
    LBL = {k_: v["label"] for k_, v in CFG0["sourcing"]["strategies"].items()}
    strat = [k_ for k_ in CFG0["sourcing"]["strategies"] if k_ in set(dp.strategy)]
    lo_d = [dp[(dp.strategy == s_) & (dp.value.astype(float) < 1)].delta_vs_base_eur_mwh.iloc[0] for s_ in strat]
    hi_d = [dp[(dp.strategy == s_) & (dp.value.astype(float) > 1)].delta_vs_base_eur_mwh.iloc[0] for s_ in strat]
    lo_v, hi_v = sorted(dp.value.astype(float).unique())[0], sorted(dp.value.astype(float).unique())[-1]
    header(sC, f"DAY-AHEAD PRICE {lo_v - 1:+.0%} / {hi_v - 1:+.0%}: CHANGE BY SOURCING STRATEGY", 686, 150, 600)
    unit(sC, 686, 184, 600, "EUR per MWh grid import, change vs. each strategy's base case")
    chart(sC, XL_CHART_TYPE.BAR_CLUSTERED, 686, 204, 600, 310, [LBL[s_] for s_ in strat][::-1],
          [(f"Day-ahead {hi_v - 1:+.0%}", hi_d[::-1], PINK), (f"Day-ahead {lo_v - 1:+.0%}", lo_d[::-1], BLUE)],
          fmt='+0.0;-0.0', overlap=100, gap=40, label_size=7, cat_size=7)
    u0, u1 = ub.iloc[0], ub.iloc[-1]
    cap_pm = (ub.grid_capacity_charge_eur / m).tolist()
    damp = 1 - min(abs(h) for h in hi_d) / abs(hi_d[0])
    set_para(shp(sC, 3), 0, f"More sessions lower the cost per MWh ({u0.total_eur_mwh:.0f} to {u1.total_eur_mwh:.0f} EUR/MWh) by spreading the demand "
                            f"charge; hedging cuts the exposure to the day-ahead level by up to {damp:.0%}")
    card(sC, 58, 530, 400, 140, "Demand charge is the fixed block",
         f"Per MWh it falls from {cap_pm[0]:.0f} to {cap_pm[-1]:.0f} EUR/MWh between {u0.num:.0%} and {u1.num:.0%} sessions; "
         "commodity, energy charge and levies per MWh barely move.")
    card(sC, 472, 530, 400, 140, f"Day-ahead only carries the full price risk",
         f"{sgn(lo_d[0], 1)} / {sgn(hi_d[0], 1)} EUR/MWh for {lo_v - 1:+.0%} / {hi_v - 1:+.0%}. Hedged and PPA volumes are fixed in price, "
         f"so the strategies move by {min(abs(h) for h in hi_d[1:]):.0f} to {max(abs(h) for h in hi_d[1:]):.0f} EUR/MWh.", "F14")
    hb = pd.read_csv(B + "portfolio_kpis.csv")
    hb = hb[hb.portfolio == "ALL"].set_index("strategy")
    card(sC, 886, 530, 400, 140, "Insurance has a price in a normal year",
         f"In {YEAR} the hedges cost {hb.delta_eur_mwh.drop(STRAT).min():+.1f} to {hb.delta_eur_mwh.drop(STRAT).max():+.1f} EUR/MWh vs. day-ahead only "
         "at the base price level; the value shows when prices rise.", "F5")
    set_lines(shp(sC, 47), f"Note: P50 of {SENS['runs']} runs per site; sessions thinned or copied. Day-ahead level scales every {YEAR} price, "
                           f"forward and PPA prices unchanged (F5, F14). Supplier service fee {FEE:g} EUR/MWh (F13).",
              f"Source: sensitivity run {SENS['id']}; SMARD; EEX via sourcing workbook; P3 analysis")


def year_slide(sD):
    section(sD, "Price year", "sens")
    ya, yc = YRS["meta"]["years"]
    win = YRS["meta"]["window"]
    mo = YRS["months"]
    pv = mo.pivot(index="month", columns="year", values="da_base_eur_mwh")
    hrs = mo.pivot(index="month", columns="year", values="hours")
    avg = {y: (pv[y] * hrs[y]).sum() / hrs[y].sum() for y in (ya, yc)}
    last_m = int(win["end"][:2])
    header(sD, f"DAY-AHEAD BASE PRICE BY MONTH", 58, 150, 400)
    unit(sD, 58, 184, 400, "EUR/MWh, DE/LU, monthly average")
    chart(sD, XL_CHART_TYPE.COLUMN_CLUSTERED, 58, 204, 400, 310, [MONTHS[m_ - 1] for m_ in pv.index],
          [(str(ya), pv[ya].tolist(), PURPLE), (str(yc), pv[yc].tolist(), BLUE)], labels=False, gap=40, cat_size=7)
    E = YRS["ent"]
    e = E[(E.entity == "ALL") & (E.strategy == "spot")].set_index("year")
    blk = pd.DataFrame({"Commodity and supplier service fee": (e.commodity_eur + e.service_fee_eur) / e.energy_mwh,
                        "Grid fees": e.grid_fee_eur / e.energy_mwh, "Taxes and levies": e.levies_eur / e.energy_mwh})
    tot = blk.sum(axis=1)
    header(sD, f"TOTAL COST, ALL {N_SITES} SITES, DAY-AHEAD ONLY", 472, 150, 400)
    unit(sD, 472, 184, 400, f"EUR per MWh grid import, Jan to {MONTHS[last_m - 1]}")
    chart(sD, XL_CHART_TYPE.COLUMN_STACKED, 472, 204, 250, 310, [str(ya), str(yc)],
          [(n, blk[n].loc[[ya, yc]].tolist(), col) for n, col in zip(blk.columns, (BLUE, PINK, LEVIES))],
          fmt='0.0', overlap=100, gap=45)
    d = blk.loc[yc] - blk.loc[ya]
    text(sD, 730, 230, 142, 260, [
        (f"{tot[ya]:.1f} to {tot[yc]:.1f}", dict(bold=True, size=13, theme=MSO_THEME_COLOR.ACCENT_1, after=0)),
        (f"{sgn(tot[yc] - tot[ya])} EUR/MWh", dict(bold=True, size=11, after=8)),
        (f"Commodity {sgn(d.iloc[0])}", dict(size=9, color=BLUE, after=2)),
        (f"Grid fees {sgn(d.iloc[1])}", dict(size=9, color=PINK, after=2)),
        (f"Levies {sgn(d.iloc[2])}", dict(size=9, color=LEVIES, after=2, flag="F15")),
    ])
    K = YRS["kpis"]; K = K[(K.portfolio == "ALL") & (K.strategy != "spot")]
    strat = [s_ for s_ in CFG0["sourcing"]["strategies"] if s_ in set(K.strategy)]
    LBL = {k_: v["label"] for k_, v in CFG0["sourcing"]["strategies"].items()}
    dv = {y: [round(K[(K.year == y) & (K.strategy == s_)].delta_eur_mwh.iloc[0], 1) + 0.0 for s_ in strat] for y in (ya, yc)}
    header(sD, "HEDGING: COST VS. DAY-AHEAD ONLY", 886, 150, 400)
    unit(sD, 886, 184, 400, "EUR per MWh grid import, all sites; < 0 = saving")
    chart(sD, XL_CHART_TYPE.BAR_CLUSTERED, 886, 204, 400, 310, [LBL[s_] for s_ in strat][::-1],
          [(str(yc), dv[yc][::-1], BLUE), (str(ya), dv[ya][::-1], PURPLE)], fmt='+0.0;-0.0;0.0', gap=40, label_size=7, cat_size=7)
    q = YRS["quarters"].set_index(["year", "quarter"])
    q4 = q.loc[(yc, "Q4")]
    h2 = {y: (pv[y].loc[7:last_m] * hrs[y].loc[7:last_m]).sum() / hrs[y].loc[7:last_m].sum() for y in (ya, yc)}
    set_para(shp(sD, 3), 0, f"Day-ahead prices {yc} averaged {avg[yc]:.0f} vs. {avg[ya]:.0f} EUR/MWh in {ya} (Jan to {MONTHS[last_m - 1]}); total cost rose "
                            f"{tot[yc] - tot[ya]:.0f} EUR/MWh and every hedging strategy would have paid off in {yc}")
    card(sD, 58, 530, 400, 140, f"Spot prices: second half of {yc} far higher",
         f"Jul to {MONTHS[last_m - 1]} {h2[yc]:.0f} vs. {h2[ya]:.0f} EUR/MWh in {ya}; {MONTHS[last_m - 1]} {yc} {pv[yc].loc[last_m]:.0f} EUR/MWh. "
         f"First half {yc} close to {ya}.")
    card(sD, 472, 530, 400, 140, f"Lower grid fees offset {-d.iloc[1] / d.iloc[0]:.0%} of the commodity rise",
         f"Grid fees {sgn(d.iloc[1])} EUR/MWh with the federal subsidy on transmission fees; levies {sgn(d.iloc[2])}. "
         f"Commodity {sgn(d.iloc[0])} drives the increase.", "F16")
    best_i = int(np.argmin(dv[yc]))
    card(sD, 886, 530, 400, 140, f"Hedges: up to {sgn(max(dv[ya]), 1)} EUR/MWh in {ya}, {sgn(dv[yc][best_i], 1)} in {yc}",
         f"Forwards for {yc} were bought in {ya} ({q4.forward_eur_mwh:.0f} EUR/MWh Q4 peak) while Q4 {yc} peak day-ahead was "
         f"{q4.da_peak_eur_mwh:.0f} so far. Best: {LBL[strat[best_i]]}.", "F18")
    set_lines(shp(sD, 47), f"Note: same load both years ({ya} shifted {YRS['meta']['shift_days']} days, F17), 1 Jan to {int(win['end'][3:])} {MONTHS[last_m - 1]}; "
                           f"prices, tariffs (F16), levies (F15) and hedge prices (F18) of each year. Mean of {YRS['meta']['runs']} runs, excl. VAT.",
              f"Source: SMARD / Energy-Charts day-ahead {ya} and {yc}; DSO price sheets and BNetzA monitoring {yc}; year comparison {YRS['id']}; P3 analysis")


EXTRA = []
if SENS is not None:
    EXTRA += [new_slide_like(SL[27]) for _ in range(3)]
if YRS is not None:
    EXTRA.append(new_slide_like(SL[27]))

for i, sid in enumerate(ss.site_id):
    D = site_data(sid)
    one_pager(SL[i], D)
    print("done", sid)
overview(SL[25], SL[26], SL[27])
if SENS is not None:
    sens_slides(*EXTRA[:3])
if YRS is not None:
    year_slide(EXTRA[-1])
# new slides go before the open points slide
_ids = prs.slides._sldIdLst
_op = next(x for x in _ids if prs.part.related_part(x.rId) is SL[27].part)
for sl in EXTRA:
    x = next(x for x in _ids if prs.part.related_part(x.rId) is sl.part)
    _ids.remove(x); _op.addprevious(x)
if A_.date:
    for sl in prs.slides:
        for sh in sl.shapes:
            if sh.shape_id == 4 and sh.has_text_frame:
                set_para(sh, 0, A_.date)
# drop the unused one-pager slides (the base deck has 25)
sldIdLst = prs.slides._sldIdLst
for sl in SL[N_SITES:25]:
    for sldId in list(sldIdLst):
        if prs.part.related_part(sldId.rId) is sl.part:
            prs.part.drop_rel(sldId.rId); sldIdLst.remove(sldId)
prs.save(OUT)
print("saved", OUT, f"({len(prs.slides)} slides)")
