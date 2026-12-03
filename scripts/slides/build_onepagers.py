"""Build one one-pager per site plus 3 overview slides (sites, CPOs, open points).

Per site, every number on the one-pager comes from that site's reference run (the Monte
Carlo run whose total cost per MWh is closest to the median, as on the dashboard), so all parts add up; the P10-P90
range of the total is given in the footnote. Cost = baseline sourcing strategy of the
batch (`sourcing.baseline`, day-ahead plus supplier fee), as on the dashboard. Red F
numbers follow the dashboard's assumptions register (F1 to F11).

usage: python scripts/slides/build_onepagers.py base_op.pptx tpl_slides7_11.pptx tpl_charts_dir out.pptx
           --batch results/sites/<id> [--cpo EnBW --cpo "Aral Pulse"]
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
    # commodity = baseline sourcing strategy (day-ahead incl. supplier fee), as on the dashboard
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
    mtag = ", metered" if metered else ""
    rows = [["Input 2025", "Value used"],
            ["Sessions/day", (f"Ø {D['sess_open_day']:.1f}{mtag} ({D['n_open']} months open)", None if metered else "F8")],
            ["Plug-in time", f"Ø {D['dur']:.0f} min{mtag}"],
            ["Utilisation (CR)", (f"{D['util']:.1f}%" + (" (reference only)" if metered else ""),
                                  "F7" if (D["notes"] and not metered) else None)],
            ["Demand data", (notes if notes else ("CPO session list, no gaps" if metered else "no gaps or flags"),
                             "F7" if notes else None)],
            ["Arrival SoC", (f"{SOC_Q[0]:.0f} - {SOC_Q[1]:.0f}% (P10 - P90), " + (f"to {SOC_T:.0f}%" if STOP else "no stop"), "F2")],
            ["Curves", (f"{meta.get('n_curves', 133)} Fastned, {D['pmin']:.0f} - {D['pmax']:.0f} kW", "F3")],
            ["Arrival profile", ("metered start times", None) if metered else ("generic HPC profile", "F4")],
            ["Tariff < 2,500 h", f"{D['gfc']['lp_below_eur_per_kw_a']:.2f} EUR/kW; {D['gfc']['ap_below_ct_per_kwh']:.2f} ct/kWh"],
            ["Tariff ≥ 2,500 h", f"{D['gfc']['lp_above_eur_per_kw_a']:.2f} EUR/kW; {D['gfc']['ap_above_ct_per_kwh']:.2f} ct/kWh"],
            ["Metering", (f"EUR {met_cfg:,.0f}/a" if met_cfg else "EUR 0 (missing)", None if met_cfg else "F6")],
            ["Sourcing", (f"Day-ahead + fee {FEE:g} EUR/MWh", "F5")]]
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
            [("■ Commodity", "F5"), k(com), f"{com/tot*100:.0f}%", f"{ctd(com):.1f}"],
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
        what = "Session times metered (CPO list), energy per session modelled. "
        src = f"Source: {s.cpo} session list {YEAR}; SMARD day-ahead {YEAR}; {wrow.dso_name} tariff {YEAR}; Fastned charging curves; P3 analysis"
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
    # baseline strategy totals (day-ahead incl. supplier fee); grid fees and levies do not depend on it
    sites["tot"] = sites[f"src_{STRAT}_eur_mwh_total"]
    sites["g"] = sites.grid_fee_eur / sites.energy_mwh
    sites["l"] = sites.levies_eur / sites.energy_mwh
    sites["e"] = sites.tot - sites.g - sites.l
    sites["tot_eur"] = sites.tot * sites.energy_mwh
    sites["nocap"] = sites.total_eur_mwh_nocap + (sites.tot - sites.total_eur_mwh)
    small = sites[sites.n_chargers == 2]; big = sites[sites.energy_mwh > 1000]
    who = " and ".join(ORDER)
    sess_txt = "metered sessions" if ALL_METERED else "metered or synthetic sessions (see one-pagers)"
    src_txt = "CPO session lists" if ALL_METERED else "CPO session lists; Charging Radar"
    set_para(shp(s12, 3), 0, f"Across the {N_SITES} {who} sites, modelled {YEAR} cost ranges from {sites.tot.min():.0f} to "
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
    set_lines(shp(s12, 47), f"Note: P50 of {META0['runs']} Monte Carlo runs per site (one-pagers show the reference run, so values can differ slightly); {sess_txt}; "
                            f"commodity = day-ahead {YEAR} + supplier fee {FEE:g} EUR/MWh, no PPA. Average over these sites {sites.tot_eur.sum()/sites.energy_mwh.sum():.0f} EUR/MWh.",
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
         f"{c_.en.min():.0f} - {c_.en.max():.0f} EUR/MWh: every CPO buys at the same {YEAR} day-ahead curve with the same supplier fee. "
         "Load shape differences move it by a few EUR/MWh only.", "F5")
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
    fill_txt = ("Metered days of other months used for " + ", ".join(
        f"{sid_} {span_(g.month)}" for sid_, g in rb.groupby("site_id", sort=False))) if len(rb) else ""
    over_txt = "; ".join(f"{r.site_id}: {int(r.sessions_over_capacity):,} sessions above {int(r.n_chargers)} CP at once" for r in over.itertuples())
    flags = [
        ("F1", "Grid connection size", f"{CAP_TXT} of installed DC power by use case for the {N_SITES} sites (agreed assumption)",
         "None (agreed)"),
        ("F2", "Arrival state of charge", f"Beta({_beta['a']:g}, {_beta['b']:g}): P10 - P90 {SOC_Q[0]:.0f} - {SOC_Q[1]:.0f}%, "
         + (f"target {SOC_T:.0f}%" if STOP else "no stop: departure from plug-in time (upper limit)"),
         "Measured arrival SoC or energy per session"),
        ("F3", "Vehicle mix", "Equal weight per Fastned curve, not market shares; Fastned terms to check before client use",
         "Registration-based weights (brand, model)"),
        ("F4", "Arrival time profile", (f"Not used here: all {N_SITES} sites have metered start times" if n_syn == 0
                                        else f"Generic HPC hourly profile for the {n_syn} sites without session lists"),
         "Hourly arrival profile for sites without session lists" if n_syn or waiting else "None"),
        ("F5", "Sourcing prices", f"Day-ahead {YEAR} + supplier fee {FEE:g} EUR/MWh, no PPA; hedge strategies on the dashboard",
         "Actual hedge prices and supplier handling fee"),
        ("F6", "Metering fee", f"EUR 0 for {n_met0} of {N_SITES} sites (no value in the workbook)", "metering_fee_eur_a per site; metering points"),
        ("F7", "Demand data quality", ("; ".join(x for x in (fill_txt, over_txt) if x) or "No gaps in the session lists")
         + ("" if n_syn == 0 else "; Charging Radar gap rules for synthetic sites"), "Charger count history"),
        ("F8", "Synthetic sessions", (f"Not used here: all {N_SITES} sites have metered session lists" if n_syn == 0
                                      else f"{n_syn} sites from monthly Charging Radar data (Poisson starts, lognormal plug-in time)"),
         "Session lists" + (f" for {', '.join(waiting)}" if waiting else "") if n_syn or waiting else "None"),
        ("F9", "Taxes and levies", f"{YEAR} rates, {lev_up:.3f} ct/kWh up to 1 GWh; no exemptions, VAT excluded",
         "Confirm rates, concession fee category, exemptions"),
        ("F10", "DSO per site", f"From the site address, {YEAR} price sheet, medium voltage; checked in public sources where unclear",
         "Confirm DSO and voltage level"),
        ("F11", "Losses", f"Charger efficiency {EFF:.0%} only; no auxiliary load or transformer losses", "Typical auxiliary load and transformer loss"),
    ]
    if others:
        flags.append(("", "Next", f"One-pagers for {', '.join(others)} to follow" + (" when their session lists arrive" if waiting else ""),
                      "Session lists" if waiting else "None"))
    n_open = sum(1 for f_ in flags if f_[0] and not f_[2].startswith("Not used here"))
    set_para(shp(s14, 3), 0, f"{n_open} inputs are assumptions or still open; the grid connection size (F1) is an agreed assumption.")
    rows = [["#", "Item", "Value used now", "Input needed"]] + [list(f_) for f_ in flags]
    g = table_from(SRC["ctable"], s14, 58, 190, [55, 245, 560, 368], rows, 34, size=9)
    tb = g.table
    for r_ in range(len(rows)):
        for c2 in range(4):
            tb.cell(r_, c2).text_frame.paragraphs[0].alignment = PP_ALIGN.LEFT
        if r_:
            for run in tb.cell(r_, 0).text_frame.paragraphs[0].runs:
                run.font.color.rgb = RED; run.font.bold = True
    times = ("session start and plug-in times are metered" if ALL_METERED
             else "session times metered where a session list exists, synthetic otherwise")
    set_lines(shp(s14, 47), f"Note: batch results/sites/{BATCH_ID}. Energy per session, load and cost are modelled; {times}. "
                            "F10 and F11 apply to all sites and are not marked on each one-pager.",
              "Source: P3 analysis")


for i, sid in enumerate(ss.site_id):
    D = site_data(sid)
    one_pager(SL[i], D)
    print("done", sid)
overview(SL[25], SL[26], SL[27])
# drop the unused one-pager slides (the base deck has 25)
sldIdLst = prs.slides._sldIdLst
for sl in SL[N_SITES:25]:
    for sldId in list(sldIdLst):
        if prs.part.related_part(sldId.rId) is sl.part:
            prs.part.drop_rel(sldId.rId); sldIdLst.remove(sldId)
prs.save(OUT)
print("saved", OUT, f"({len(prs.slides)} slides)")
