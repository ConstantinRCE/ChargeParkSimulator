"""Build one one-pager per site (25) plus 3 overview slides.

Data: results/sites/20261120-153341-dacd1a21 (batch run 20 Nov 2026, 2025, 50 MC runs per site).
Per site, every number on the one-pager comes from that site's reference run (the Monte
Carlo run whose total cost is closest to the median), so all parts add up; the P10-P90
range of the total is given in the footnote.

usage: python build_op.py base_op.pptx tpl_slides7_11.pptx tpl_charts_dir out.pptx
"""
import copy, json, re, sys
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

BASE, TPL, CHARTS, OUT = sys.argv[1:5]
ROOT = r"C:/Users/rvr/PycharmProjects/ChargeParkSimulator/"
B = ROOT + "results/sites/20261120-153341-dacd1a21/"
WB = ROOT + "data/sites/EV_charging_park_cost_model_populated.xlsx"
U = 9144
RED = RGBColor(0xE0, 0x00, 0x00)
DAYS = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
ORDER = ["EnBW", "Aral Pulse", "Allego", "EWE Go", "Ionity"]
EFF = 0.95

ss = pd.read_csv(B + "sites_summary.csv")
cpo = pd.read_csv(B + "cpo_summary.csv")
dflags = pd.read_csv(B + "demand_flags.csv")
issues = open(B + "input_issues.txt", encoding="utf8").read().splitlines()
wbs = pd.read_excel(WB, sheet_name="sites", engine="calamine")
wbd = pd.read_excel(WB, sheet_name="demand", engine="calamine")
ss["o"] = ss.cpo.map({c: i for i, c in enumerate(ORDER)})
ss = ss.sort_values(["o", "site_id"]).reset_index(drop=True)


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
    wd = daily[(daily.index.dayofweek < 5) & ~daily.index.isin(hol)]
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
    # demand / data flags (F7)
    fl = dflags[dflags.site_id == sid]
    notes = []
    for st_, lab in (("not_open", "closed"), ("gap_filled", "gap filled"), ("high", "high, kept")):
        ms = [MONTHS[m - 1] for m in fl[fl.status == st_].month]
        if ms:
            notes.append(f"{', '.join(ms)}: {lab}")
    iss = [l for l in issues if l.startswith(sid + ":")]
    if iss:
        notes.append("util. mismatch")
    return dict(sid=sid, meta=meta, cfg=cfg, ref=ref, d=d, day=day, n_day=n_day, sess_open_day=sess_open_day, dur=dur,
                util=util, wrow=wrow, ckw=ckw, pmin=peaks.min(), pmax=peaks.max(), gfc=gfc, s=s, notes=notes,
                mc=mc, kwh_sess=ses.energy_kwh.mean(), n_open=int(open_m.sum()))


def k(x):
    return f"{x/1e3:,.1f}"


# ------------------------------------------------------------------ one-pager
def one_pager(slide, D):
    strip(slide, KEEP)
    sid, s, ref, cfg, wrow, meta = D["sid"], D["s"], D["ref"], D["cfg"], D["wrow"], D["meta"]
    grid_kwh = ref.energy_mwh * 1000
    dlv_kwh = grid_kwh * EFF
    com, gcap, gen, met, lev = ref.cost_eur, ref.grid_fee_capacity_eur, ref.grid_fee_energy_eur, ref.grid_fee_metering_eur, ref.levies_eur
    gf = gcap + gen
    tot = com + gf + lev + met
    ctd = lambda e: e / dlv_kwh * 100
    above = bool(ref.tariff_above_threshold)
    lp = D["gfc"]["lp_above_eur_per_kw_a"] if above else D["gfc"]["lp_below_eur_per_kw_a"]
    ap = D["gfc"]["ap_above_ct_per_kwh"] if above else D["gfc"]["ap_below_ct_per_kwh"]
    cap_ph = "PLACEHOLDER" in meta["grid_cap_source"]
    ppa = cfg["procurement"]; ppa_ph = "PLACEHOLDER" in meta["ppa_source"]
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
    cap_txt = f"Grid connection: {meta['grid_cap_kw']:,.0f} kW" + (" (50% of installed)" if cap_ph else "")
    text(slide, xA, 278, wA, 92, [
        (str(wrow.site_name), dict(bold=True, size=10, theme=MSO_THEME_COLOR.ACCENT_1, after=1)),
        (f"{wrow.postcode} {wrow.city} | CPO: {s.cpo}", dict(size=8, after=0)),
        (f"{int(s.n_chargers)} CP ({mix} kW), {s.installed_kw:,.0f} kW installed", dict(size=8, after=0)),
        (f"DSO: {wrow.dso_name}, {'MV' if str(wrow.voltage_level).upper() in ('MS', 'MV') else str(wrow.voltage_level)}", dict(size=8, after=0)),
        (cap_txt, dict(size=8, flag="F1" if cap_ph else None)),
    ])
    met_cfg = D["gfc"]["metering_fee_eur_a"]
    notes = "; ".join(D["notes"])
    rows = [["Input 2025", "Value used"],
            ["Sessions/day", (f"Ø {D['sess_open_day']:.1f} ({D['n_open']} months open)", "F8")],
            ["Plug-in time", f"Ø {D['dur']:.0f} min"],
            ["Utilisation (CR)", (f"{D['util']:.1f}%", "F7" if D["notes"] else None)],
            ["Demand data", (notes if notes else "no gaps or flags", "F7" if notes else None)],
            ["Arrival SoC", ("10 - 45% (P10 - P90), to 80%", "F2")],
            ["Curves", (f"133 Fastned, {D['pmin']:.0f} - {D['pmax']:.0f} kW", "F3")],
            ["Arrival profile", ("generic HPC profile", "F4")],
            ["Tariff < 2,500 h", f"{D['gfc']['lp_below_eur_per_kw_a']:.2f} EUR/kW; {D['gfc']['ap_below_ct_per_kwh']:.2f} ct/kWh"],
            ["Tariff ≥ 2,500 h", f"{D['gfc']['lp_above_eur_per_kw_a']:.2f} EUR/kW; {D['gfc']['ap_above_ct_per_kwh']:.2f} ct/kWh"],
            ["Metering", (f"EUR {met_cfg:,.0f}/a" if met_cfg else "EUR 0 (missing)", None if met_cfg else "F6")],
            ["Sourcing", (f"{ppa['share_ppa']*100:.0f}% PPA at {ppa['ppa_price_eur_mwh']:.0f} EUR/MWh", "F5" if ppa_ph else None)]]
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
            [("■ Commodity", "F5" if ppa_ph else None), k(com), f"{com/tot*100:.0f}%", f"{ctd(com):.1f}"],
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
    lv = "Electricity tax 2.05, § 19 StromNEV 1.558 (0.05 above 1 GWh), offshore 0.816, CHP 0.277, concession 0.11 ct/kWh"
    text(slide, xC + 140, 418, wC - 140, 58, [(lv, dict(size=7, color=RGBColor(0x59, 0x59, 0x59)))])

    header(slide, "GRID FEES 2025", xC, 484, wC)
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
    used = ["F1 grid connection" if cap_ph else None, "F2 arrival SoC", "F3 vehicle mix", "F4 arrival profile",
            "F5 PPA" if ppa_ph else None, None if met_cfg else "F6 metering", "F7 demand data" if D["notes"] else None,
            "F8 synthetic sessions", "F9 levies to confirm"]
    a, b = set_lines(f, f"Note: red F = placeholder or open point (last slide). Modelled values of the reference Monte Carlo run (total closest to the median of 50; "
                        f"P10 - P90 total EUR {s.total_cost_eur_p10/1e3:,.1f}k - {s.total_cost_eur_p90/1e3:,.1f}k). Delivered = grid import x 95%.",
                     f"Source: Charging Radar; SMARD day-ahead 2025; {wrow.dso_name} tariff 2025; Fastned charging curves; P3 analysis")


# ------------------------------------------------------------------ overview slides (from first draft)
def card(slide, x, y, w, h, title, body, flag=None):
    c = clone(SRC["kpi"], slide, x, y, w, h)
    tf = c.text_frame; tf.vertical_anchor = MSO_ANCHOR.TOP
    for p in tf.paragraphs: p.alignment = PP_ALIGN.LEFT
    set_para(c, 0, title); set_para(c, 1, body, flag)
    for r in tf.paragraphs[0].runs: r.font.size = Pt(14)
    for r in tf.paragraphs[1].runs: r.font.size = Pt(10)


def overview(s12, s13, s14):
    for sl, lab in ((s12, "All 25 sites"), (s13, "5 CPOs"), (s14, "Open points")):
        strip(sl, KEEP); set_para(shp(sl, 13), 0, lab)
    sites = ss.copy()
    sites["e"] = sites.cost_eur / sites.energy_mwh
    sites["g"] = sites.grid_fee_eur / sites.energy_mwh
    sites["l"] = sites.levies_eur / sites.energy_mwh
    small = sites[sites.n_chargers == 2]; big = sites[sites.energy_mwh > 1000]
    set_para(shp(s12, 3), 0, f"Across the 25 sites, modelled 2025 cost ranges from {sites.total_eur_mwh.min():.0f} to {sites.total_eur_mwh.max():.0f} EUR/MWh; grid fees drive the spread, commodity and levies are nearly flat.")
    header(s12, "TOTAL COST PER MWH GRID IMPORT BY SITE, 2025 (P50)", 58, 150, 850)
    cd = CategoryChartData()
    cd.categories = [f"{r.cpo} | {r.site_id.split('_')[1]}" for r in sites.itertuples()]
    cd.add_series("Commodity", sites.e.round(1).tolist())
    cd.add_series("Grid fees", sites.g.round(1).tolist())
    cd.add_series("Levies / taxes", sites.l.round(1).tolist())
    g = s12.shapes.add_chart(XL_CHART_TYPE.COLUMN_STACKED, int(58 * U), int(184 * U), int(850 * U), int(445 * U), cd)
    c = g.chart
    c.font.size = Pt(8); c.font.name = "Montserrat"; c.font.color.rgb = RGBColor(0x33, 0x33, 0x33)
    c.has_legend = True; c.legend.position = XL_LEGEND_POSITION.TOP; c.legend.include_in_layout = False; c.legend.font.size = Pt(9)
    for ser, th in zip(c.series, [MSO_THEME_COLOR.ACCENT_1, MSO_THEME_COLOR.ACCENT_5, MSO_THEME_COLOR.ACCENT_3]):
        ser.format.fill.solid(); ser.format.fill.fore_color.theme_color = th
    c.plots[0].gap_width = 40; c.plots[0].overlap = 100
    va = c.value_axis; va.major_gridlines.format.line.color.rgb = RGBColor(0xDF, 0xE2, 0xE6); va.format.line.fill.background()
    va.tick_labels.number_format = "#,##0"; va.tick_labels.number_format_is_linked = False
    ca = c.category_axis; ca.tick_labels.font.size = Pt(7); ca.format.line.color.rgb = RGBColor(0x7F, 0x7F, 0x7F)
    ca._element.get_or_add_txPr().find(qn("a:bodyPr")).set("rot", "-5400000")
    u = clone(SRC["unit"], s12, 58, 184, 300, 24); set_para(u, 0, "EUR per MWh grid import")
    card(s12, 925, 150, 361, 150, f"Grid fees: {sites.g.min():.0f} - {sites.g.max():.0f} EUR/MWh",
         "All 25 sites stay below 2,500 full-load hours (low demand charge, high energy charge). Low utilisation and the DSO tariff level make grid fees the largest and most variable block.")
    card(s12, 925, 310, 361, 150, f"Small sites: up to {small.total_eur_mwh.max():.0f} EUR/MWh",
         f"The 9 sites with 2 charge points range from {small.total_eur_mwh.min():.0f} to {small.total_eur_mwh.max():.0f} EUR/MWh; the 3 sites above 1 GWh from {big.total_eur_mwh.min():.0f} to {big.total_eur_mwh.max():.0f} EUR/MWh (also reduced § 19 rate).")
    card(s12, 925, 470, 361, 159, "Grid cap matters at small sites",
         "The placeholder cap (50% of installed power) equals one charger at 2-point sites and lowers their cost by 18 - 84 EUR/MWh vs. no cap, with up to 16% of sessions curtailed. Real grid connection data is the most important missing input.", "F1")
    set_lines(shp(s12, 47), f"Note: P50 of 50 Monte Carlo runs per site (one-pagers show the reference run, so values can differ slightly); sessions synthetic; commodity 70% day-ahead + 30% placeholder PPA. Portfolio average {sites.total_cost_eur.sum()/sites.energy_mwh.sum():.0f} EUR/MWh.",
              "Source: Charging Radar; SMARD; DSO tariffs 2025 per site workbook; Fastned charging-curve databank; P3 analysis")

    c_ = cpo.set_index("cpo").loc[ORDER]
    set_para(shp(s13, 3), 0, f"At CPO level, modelled 2025 cost ranges from {c_.eur_mwh_total.min():.0f} EUR/MWh ({c_.eur_mwh_total.idxmin()}) to {c_.eur_mwh_total.max():.0f} EUR/MWh ({c_.eur_mwh_total.idxmax()}); large, well-used sites pull the average down.")
    header(s13, "COST PER CPO, SUM OVER 5 SITES EACH, 2025", 58, 150, 1228)
    E = ss.energy_mwh.sum()
    rows = [["CPO", "Grid import GWh", "Peak sum MW", "Commodity EUR/MWh", "Grid fees EUR/MWh", "Levies EUR/MWh", "Total EUR/MWh P50 (P10 - P90)", "Total without cap EUR/MWh"]]
    for n, r in c_.iterrows():
        rows.append([f"■ {n}", f"{r.energy_mwh/1000:.2f}", f"{r.peak_15min_kw/1000:.1f}", f"{r.eur_mwh_energy:.0f}", f"{r.eur_mwh_grid:.0f}",
                     f"{r.eur_mwh_levies:.0f}", f"{r.eur_mwh_total:.0f} ({r.eur_mwh_total_p10:.0f} - {r.eur_mwh_total_p90:.0f})", f"{r.eur_mwh_total_nocap:.0f}"])
    rows.append(["All 25 sites", f"{E/1000:.2f}", f"{ss.peak_15min_kw.sum()/1000:.1f}", f"{ss.cost_eur.sum()/E:.0f}", f"{ss.grid_fee_eur.sum()/E:.0f}",
                 f"{ss.levies_eur.sum()/E:.0f}", f"{ss.total_cost_eur.sum()/E:.0f}", f"{ss.total_cost_nocap_eur.sum()/E:.0f}"])
    g = table_from(SRC["ctable"], s13, 58, 192, [150, 120, 130, 150, 150, 150, 200, 178], rows, 40, size=10)
    tb = g.table
    for r_ in range(7):
        for c2 in range(1, 8):
            tb.cell(r_, c2).text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
    for c2 in range(8):
        for run in tb.cell(6, c2).text_frame.paragraphs[0].runs:
            run.font.bold = True; run.font.color.theme_color = MSO_THEME_COLOR.ACCENT_1
    ky = 192 + 7 * 40 + 25
    card(s13, 58, ky, 400, 140, "Commodity is almost the same for all",
         f"{c_.eur_mwh_energy.min():.0f} - {c_.eur_mwh_energy.max():.0f} EUR/MWh: every CPO buys at the same 2025 day-ahead curve with the same placeholder PPA. Load shape differences move it by a few EUR/MWh only.", "F5")
    card(s13, 472, ky, 400, 140, "Grid fees separate the CPOs",
         f"{c_.eur_mwh_grid.min():.0f} EUR/MWh ({c_.eur_mwh_grid.idxmin()}) to {c_.eur_mwh_grid.max():.0f} EUR/MWh ({c_.eur_mwh_grid.idxmax()}). Sites with few sessions spread the annual demand charge over little energy.")
    card(s13, 886, ky, 400, 140, "The selection drives the ranking",
         "Five sites per CPO is a sample, not the network. EnBW and Ionity include sites above 1 GWh; Allego and EWE Go are mostly small sites. Compare like-for-like site types before concluding.")
    set_lines(shp(s13, 47), "Note: per Monte Carlo run the cost of the 5 sites is summed, then P10 / P50 / P90 are taken; peak sum = sum of site peaks (not simultaneous). Same placeholders as on the one-pagers.",
              "Source: Charging Radar; SMARD; DSO tariffs 2025 per site workbook; Fastned charging-curve databank; P3 analysis")

    set_para(shp(s14, 3), 0, "Ten inputs are still placeholders or open; grid connection size and PPA terms move the result most.")
    header(s14, "PLACEHOLDERS AND OPEN POINTS (RED F-NUMBERS ON THE ONE-PAGERS)", 58, 150, 1228)
    n_met0 = int((ss.site_id.map(lambda x: yaml.safe_load(open(B + x + '/config_snapshot.yaml', encoding='utf8'))['grid_fees']['metering_fee_eur_a']) == 0).sum())
    flags = [
        ("F1", "Grid connection size and voltage level", "50% of installed DC power for all 25 sites; voltage level per workbook", "grid_connection_kw per site; confirm take-off level"),
        ("F2", "Arrival state of charge", "Beta(2.5, 7): P10 - P90 10 - 45%, target 80%", "Measured arrival SoC or energy per session"),
        ("F3", "Vehicle mix", "Equal weight per Fastned curve, not market shares; Fastned terms to check before client use", "Registration-based weights (brand, model)"),
        ("F4", "Arrival time profile", "Generic HPC hourly profile for all sites", "Hourly arrival profile per CPO or site"),
        ("F5", "PPA share and price", "30% at 70 EUR/MWh, rest day-ahead (perfect forecast)", "Actual sourcing per CPO, or 100% day-ahead"),
        ("F6", "Metering fee", f"EUR 0 for {n_met0} of 25 sites (no value in the workbook)", "metering_fee_eur_a per site"),
        ("F7", "Demand data quality", "Months with gaps (filled), not open or flagged high; utilisation inconsistencies; details on each one-pager", "Confirm gaps vs. closures, charger count history"),
        ("F8", "Synthetic sessions", "Poisson starts, lognormal plug-in time (cv 0.6, 5 - 240 min) from monthly Charging Radar data", "Session-level data, if available"),
        ("F9", "Taxes and levies", "Concession fee 0.11 ct/kWh (special contract), no exemptions", "Confirm rates and exemptions"),
        ("F10", "Losses", "Charger efficiency 95% only; no auxiliary load or transformer losses", "Typical auxiliary load and transformer loss"),
        ("", "Also open", "Late openings ENBW_002, EWEGO_004, EWEGO_005; is 2025 the only year needed?", "Confirmation"),
    ]
    rows = [["#", "Item", "Value used now", "Input needed"]] + [list(f) for f in flags]
    g = table_from(SRC["ctable"], s14, 58, 190, [55, 245, 560, 368], rows, 36, size=9)
    tb = g.table
    for r_ in range(len(rows)):
        for c2 in range(4):
            tb.cell(r_, c2).text_frame.paragraphs[0].alignment = PP_ALIGN.LEFT
        if r_:
            for run in tb.cell(r_, 0).text_frame.paragraphs[0].runs:
                run.font.color.rgb = RED; run.font.bold = True
    set_lines(shp(s14, 47), "Note: batch results/sites/20261120-153341-dacd1a21 (run 20 Nov 2026). All values are modelled, not metered. F10 applies to all sites and is not marked on each one-pager.",
              "Source: P3 analysis")


for i, sid in enumerate(ss.site_id):
    D = site_data(sid)
    one_pager(SL[i], D)
    print("done", sid)
overview(SL[25], SL[26], SL[27])
prs.save(OUT)
print("saved", OUT)
