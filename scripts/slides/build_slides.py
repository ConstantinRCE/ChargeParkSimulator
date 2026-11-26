"""Fill template slides 7-11 with ENBW_001 results and add 3 overview slides.

Source: results/sites/20261120-153341-dacd1a21 (batch of 20 Nov 2026, 25 sites, 2025).
"""
import copy, json, sys
import numpy as np, pandas as pd
from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_LABEL_POSITION
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.dml.color import RGBColor
from pptx.util import Pt, Emu
from pptx.oxml.ns import qn

SRC, OUT = sys.argv[1], sys.argv[2]
B = r"C:/Users/rvr/PycharmProjects/ChargeParkSimulator/results/sites/20261120-153341-dacd1a21/"
R = B + "ENBW_001/"
FLAG = RGBColor(0xE0, 0x00, 0x00)
U = 9144  # template "px" (1/100 inch) to EMU

# ------------------------------------------------------------------ data
ss = pd.read_csv(B + "sites_summary.csv")
cpo = pd.read_csv(B + "cpo_summary.csv")
site = ss[ss.site_id == "ENBW_001"].iloc[0]
mc = pd.read_csv(R + "mc_summary.csv")
qh = pd.read_parquet(R + "qh.parquet")
ses = pd.read_parquet(R + "sessions.parquet")
dem = pd.read_csv(R + "demand_resolved.csv")
cc = pd.read_parquet(R + "catalog_curves.parquet")

DAY = "2025-11-27"  # typical weekday (example_days.csv), reference run
d = qh[qh.timestamp.dt.strftime("%Y-%m-%d") == DAY].reset_index(drop=True)
d["kw"] = d.energy_kwh * 4
st, en = pd.to_datetime(ses.start), pd.to_datetime(ses.end)
day_sessions = int((st.dt.strftime("%Y-%m-%d") == DAY).sum())
excerpt = []
for hh in ["12:00", "12:15", "12:30", "12:45"]:
    a = pd.Timestamp(f"{DAY} {hh}"); b = a + pd.Timedelta(minutes=15)
    starts = int(((st >= a) & (st < b)).sum())
    occ = ((np.minimum(en, b) - np.maximum(st, a)).dt.total_seconds().clip(lower=0) / 60).sum()
    kwh = float(d.loc[d.timestamp == a, "energy_kwh"].iloc[0])
    excerpt.append([hh, starts, int(round(occ)), int(round(kwh))])

days = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
dem = dem.sort_values("month")
sess_day = (dem.sessions_used * days).sum() / 365
dur = (dem.sessions_used * days * dem.duration_used).sum() / (dem.sessions_used * days).sum()
import pandas as _pd
wb = _pd.read_excel(r"C:/Users/rvr/PycharmProjects/ChargeParkSimulator/data/sites/EV_charging_park_cost_model_populated.xlsx",
                    sheet_name="demand", engine="calamine")
wb = wb[wb.site_id == "ENBW_001"].sort_values("period")
ok = wb.period != 6
util_rep = (wb.utilization_pct[ok] * days[ok.values]).sum() / days[ok.values].sum()

grid_mwh = site.energy_mwh
eff = 0.95
dlv_mwh = grid_mwh * eff
peak = site.peak_15min_kw
flh = site.full_load_hours
q = lambda c: mc[c].quantile([.1, .5, .9]).values
gf_cap = mc.grid_fee_capacity_eur.median() if "grid_fee_capacity_eur" in mc else 32.5e3
gf_en = mc.grid_fee_energy_eur.median() if "grid_fee_energy_eur" in mc else 154.6e3
gf = site.grid_fee_eur
com = site.cost_eur
lev = site.levies_eur
oth = 0.0
tot = site.total_cost_eur
peak_p = q("peak_15min_kw") if "peak_15min_kw" in mc else [1388, 1455, 1561]
kwh_sess = ses.energy_kwh.mean()
da100 = (qh.energy_kwh * qh.da_price / 1000).sum()
peaks = cc[[c for c in cc.columns if c.startswith("soc_")]].max(axis=1)
pmin, pmax, pmed = peaks.min(), min(peaks.max(), 400), peaks.median()

# example interval for slide 10: highest DA price among intervals with > 50 kWh
cand = d[d.energy_kwh > 50]
ex_i = cand.da_price.idxmax()
ex = d.loc[ex_i]
ex_cost = ex.energy_kwh * ex.da_price / 1000

print(dict(sess_day=sess_day, dur=dur, util_rep=util_rep, grid_mwh=grid_mwh, peak=peak, flh=flh,
           gf_cap=gf_cap, gf_en=gf_en, gf=gf, com=com, lev=lev, tot=tot, peak_p=list(peak_p),
           kwh_sess=kwh_sess, da100=da100, pmin=pmin, pmax=pmax, pmed=pmed, day_kwh=d.energy_kwh.sum(),
           day_sessions=day_sessions, ex=(str(ex.timestamp), ex.energy_kwh, ex.da_price, ex_cost),
           util_model=ses.duration_min.sum() / (14 * 365 * 24 * 60)))
print(excerpt)

ct = lambda eur: eur / (dlv_mwh * 1000) * 100  # ct per delivered kWh


def k(x):  # EUR k with one decimal
    return f"{x/1e3:,.1f}"


# ------------------------------------------------------------------ helpers
def shp(slide, sid):
    for s in slide.shapes:
        if s.shape_id == sid:
            return s
    raise KeyError(sid)


def set_para(shape, pi, text, flag=None):
    """Replace paragraph text, keep the first run's formatting."""
    p = shape.text_frame.paragraphs[pi]
    runs = p.runs
    runs[0].text = text
    for r in runs[1:]:
        r._r.getparent().remove(r._r)
    if flag:
        add_flag(p, flag)


def set_runs(shape, pi, texts, flag=None):
    p = shape.text_frame.paragraphs[pi]
    runs = p.runs
    for r, t in zip(runs, texts):
        r.text = t
    for r in runs[len(texts):]:
        r._r.getparent().remove(r._r)
    if flag:
        add_flag(p, flag)


def add_flag(p, label):
    last = p.runs[-1]._r
    r = copy.deepcopy(last)
    p._p.insert(p._p.index(last) + 1, r)
    rPr = r.find(qn("a:rPr"))
    if rPr is None:
        rPr = etree.SubElement(r, qn("a:rPr")); r.insert(0, rPr)
    for f in rPr.findall(qn("a:solidFill")):
        rPr.remove(f)
    fill = etree.Element(qn("a:solidFill")); c = etree.SubElement(fill, qn("a:srgbClr")); c.set("val", "E00000")
    rPr.insert(0, fill)
    rPr.set("b", "1"); rPr.set("baseline", "30000")
    r.find(qn("a:t")).text = " " + label


def set_lines(shape, l1, l2):
    """Footnote: one paragraph, two lines separated by <a:br/>."""
    p = shape.text_frame.paragraphs[0]._p
    kids = [e for e in p if e.tag in (qn("a:r"), qn("a:br"))]
    br = next((i for i, e in enumerate(kids) if e.tag == qn("a:br")), None)
    first, second = kids[0], (kids[br + 1] if br is not None and br + 1 < len(kids) else None)
    first.find(qn("a:t")).text = l1
    if second is not None:
        second.find(qn("a:t")).text = l2
    for e in kids:
        if e is not first and e is not second and e.tag == qn("a:r"):
            p.remove(e)


def dup_para(shape, pi):
    p = shape.text_frame.paragraphs[pi]._p
    n = copy.deepcopy(p); p.addnext(n)


def cell(tbl, r, c, text, flag=None):
    tc = tbl.cell(r, c)
    p = tc.text_frame.paragraphs[0]
    if not p.runs:
        p.add_run()
    set_para(tc, 0, text, flag)


def bar_kw_chart(chart, cats, vals, name, peak_idx=None):
    cd = CategoryChartData(); cd.categories = cats; cd.add_series(name, vals)
    chart.replace_data(cd)
    if peak_idx is not None:
        x = chart._chartSpace
        for tag in ("c:dPt", "c:dLbl"):
            for e in x.iter(qn(tag)):
                e.find(qn("c:idx")).set("val", str(peak_idx))


prs = Presentation(SRC)
S = list(prs.slides)
s7, s8, s9, s10, s11, s12, s13, s14 = S

# ------------------------------------------------------------------ slide 7
set_para(shp(s7, 3), 0, "Grid tariffs, spot prices, charging utilisation and charging curves feed the cost model for the example site (EnBW, ENBW_001)")
f = shp(s7, 305)
set_para(f, 2, "14 charge points: 10× CCS 300 kW, 4× CCS 400 kW (4.6 MW installed)")
set_para(f, 3, "Grid: Stuttgart Netze, medium voltage; connection size not known", "F1")
set_para(f, 4, f"Charging Radar 2025: Ø {sess_day:.0f} sessions/day, Ø {dur:.0f} min, {util_rep:.1f}% plug utilisation", "F7")
set_para(shp(s7, 315), 1, "2025 average 89.3 EUR/MWh; 575 h (2,299 quarter hours) with negative prices")
f = shp(s7, 321)
set_para(f, 1, "Monthly sessions per day and plug-in time, DC only")
set_para(f, 2, "Full year 2025; June data gap filled, March kept although flagged high", "F7")
f = shp(s7, 323); set_para(f, 0, f"Ø {sess_day:.0f}"); set_para(f, 1, "sessions per day (after cleaning)", "F7")
f = shp(s7, 324); set_para(f, 0, f"{util_rep:.1f}%"); set_para(f, 1, "plug utilisation (reported)", "F7")
f = shp(s7, 328)
set_para(f, 0, "Fastned DC charging-curve databank (cars)")
set_para(f, 1, "133 curves, equal weight per curve (not market shares)", "F3")
set_para(f, 2, "Arrival SoC drawn from a Beta(2.5, 7) distribution", "F2")
f = shp(s7, 330); set_para(f, 0, f"{pmin:.0f} - {pmax:.0f} kW"); set_para(f, 1, "peak power range of the 133 curves (capped at 400 kW)")
f = shp(s7, 331); set_runs(f, 0, ["Start: 10 - 45%", "Goal: 80%"]); set_para(f, 1, "State of Charge (arrival P10 - P90)", "F2")
set_para(shp(s7, 36), 0, "Levies and taxes 2025: electricity tax, KWKG, offshore, § 19 surcharge, concession fee; metering not yet included", "F6")
set_para(shp(s7, 31), 0, "Source: Stuttgart Netze GmbH; Bundesnetzagentur/SMARD; Charging Radar; Fastned charging-curve databank; P3 analysis. Red F-numbers mark placeholders or open points, see the last slide.")

# ------------------------------------------------------------------ slide 8
f = shp(s8, 203)
set_para(f, 0, "Charging Radar monthly demand; sessions drawn synthetically (Poisson starts, lognormal plug-in time)", "F8")
set_para(f, 1, f"Ø {sess_day:.0f} sessions/day · Ø {dur:.0f} min/session · {util_rep:.1f}% utilisation", "F7")
t = shp(s8, 205).table
cell(t, 0, 0, "27 Nov")
for i, row in enumerate(excerpt, 1):
    for j, v in enumerate(row):
        cell(t, i, j, str(v))
f = shp(s8, 208)
set_runs(f, 0, ["133 Fastned curves with equal weight: ", f"peak {pmin:.0f} to {pmax:.0f} kW (median {pmed:.0f} kW)"], "F3")
set_para(f, 1, "Arrival SoC Beta(2.5, 7), P10 - P90 10 - 45%; charging to 80% SoC or until the plug-in time ends", "F2")
f = shp(s8, 211)
set_para(f, 0, "Charger efficiency 95%; no auxiliary or transformer losses", "F10")
set_para(f, 1, "Grid connection 2.3 MW (50% of installed), not binding", "F1")
dup_para(f, 1)
set_para(f, 2, "Arrival times: generic HPC hourly profile", "F4")
set_para(shp(s8, 213), 0, "SYNTHETIC 15-MIN LOAD PROFILE – TYPICAL WEEKDAY (27 NOV 2025)")
ch = shp(s8, 216).chart
cats = d.timestamp.dt.strftime("%H:%M").tolist()
bar_kw_chart(ch, cats, [round(v, 1) for v in d.kw], "Grid load (kW)", int(d.kw.idxmax()))
set_para(shp(s8, 217), 0, f"Typical weekday with {d.energy_kwh.sum()/1000:.1f} MWh grid import and {day_sessions} sessions (reference Monte Carlo run)")
f = shp(s8, 219); set_para(f, 0, f"~{grid_mwh/1000:.1f} GWh"); set_para(f, 1, "grid import per year")
f = shp(s8, 220); set_para(f, 0, f"{peak/1000:.2f} MW"); set_para(f, 1, "highest 15-min peak (P50)")
f = shp(s8, 221); set_para(f, 0, f"{kwh_sess:.1f} kWh"); set_para(f, 1, f"per session (Ø {sess_day:.0f} sessions/day)")
set_para(shp(s8, 34), 0, "Source: Charging Radar; Fastned charging-curve databank; P3 analysis. Annual values: P50 of 50 Monte Carlo runs; example day: reference run (closest to median total cost).")

# ------------------------------------------------------------------ slide 9
f = shp(s9, 204)
set_para(f, 1, "Medium voltage per site workbook; actual connection and metering to be confirmed", "F1")
set_para(f, 2, f"Tier < 2,500 h/a in all 50 runs, as utilisation hours are ~{flh:,.0f} h/a")
set_para(f, 3, "Annual demand charge on the highest 15-min peak + energy charge on all grid kWh; metering not yet included (EUR 0)", "F6")
f = shp(s9, 207); set_para(f, 1, f"{grid_mwh/1000:.2f} GWh/a"); set_para(f, 2, f"{grid_mwh*1000:,.0f} kWh (P50)")
f = shp(s9, 208); set_para(f, 1, f"{peak/1000:.3f} MW"); set_para(f, 2, f"{peak:,.0f} kW (highest 15-min, P50)")
f = shp(s9, 209); set_para(f, 1, f"~{flh:,.0f} h/a"); set_para(f, 2, f"{grid_mwh:,.0f} MWh ÷ {peak/1000:.3f} MW")
f = shp(s9, 218); set_para(f, 1, f"EUR {gf_en/1e3:.1f}k/a")
f = shp(s9, 219); set_para(f, 1, f"EUR {gf_cap/1e3:.1f}k/a")
sh_en = gf_en / (gf_en + gf_cap)
b1, b2 = shp(s9, 221), shp(s9, 222)
total_w = b1.width + b2.width
b1.width = int(total_w * sh_en); b2.left = b1.left + b1.width; b2.width = total_w - b1.width
set_runs(b1, 0, ["Energy", f"{sh_en*100:.0f}%"]); set_runs(b2, 0, ["Peak", f"{(1-sh_en)*100:.0f}%"])
f = shp(s9, 224)
set_para(f, 1, f"EUR {gf/1e3:.0f}k/a")
set_runs(f, 2, [f"{gf/(grid_mwh*1000)*100:.1f} ", "ct", "/kWh grid import"])
set_runs(f, 3, [f"{ct(gf):.1f} ", "ct", "/kWh delivered"])
set_para(shp(s9, 33), 0, "Source: Stuttgart Netze GmbH (tariff 2025 via site workbook); P3 analysis. Values: P50 of 50 Monte Carlo runs.")

# ------------------------------------------------------------------ slide 10
set_para(shp(s10, 3), 0, f"Commodity cost of EUR {com/1e3:.0f}k/a results from pricing every 15-minute interval of the load profile at the 2025 day-ahead price, with a placeholder PPA share.", "F5")
set_para(shp(s10, 202), 0, "LOAD PROFILE VS. DAY-AHEAD PRICE – TYPICAL WEEKDAY (27 NOV 2025)")
ch = shp(s10, 205).chart
cd = CategoryChartData(); cd.categories = cats
cd.add_series("Modelled grid energy (kWh per 15 min)", [round(v, 1) for v in d.energy_kwh])
cd.add_series("Day-ahead price DE/LU (EUR/MWh)", [round(v, 2) for v in d.da_price])
ch.replace_data(cd)
f = shp(s10, 211)
hh = pd.Timestamp(ex.timestamp).strftime("%H:%M")
set_runs(f, 0, [f"Example interval {hh}: ", f"{ex.energy_kwh:.0f} kWh × {ex.da_price:.2f} EUR/MWh = EUR {ex_cost:.2f} (at 100% day-ahead)"])
f = shp(s10, 214); set_para(f, 0, f"EUR {com/1e3:.0f}k/a")
set_para(f, 1, f"70% DA + 30% PPA placeholder (EUR {da100/1e3:.0f}k/a at 100% DA)", "F5")
f = shp(s10, 25)
set_lines(f, "Note: PPA share and price are placeholders; no ID prices, so the day-ahead part assumes a perfect forecast and no balancing cost. P50 of 50 Monte Carlo runs; 100% day-ahead value from the reference run.", "Source: Bundesnetzagentur SMARD, P3 analysis")

# ------------------------------------------------------------------ slide 11
set_para(shp(s11, 3), 0, f"Adding taxes and levies gives a total cost of EUR {tot/1e3:.0f}k/a ({ct(tot):.1f} ct/kWh delivered), split across Shell's four cost categories.")
f = shp(s11, 203); set_para(f, 0, f"EUR {tot/1e3:.0f}k/a"); set_runs(f, 1, [f"{ct(tot):.1f} ", "ct", "/kWh delivered"])
ch = shp(s11, 204).chart
cd = CategoryChartData(); cd.categories = ["Example site"]
for n, v in [("Commodity", com), ("Grid fees", gf), ("Levies / taxes", lev), ("Others", oth)]:
    cd.add_series(n, [round(v / 1e3, 2)])
ch.replace_data(cd)
t = shp(s11, 207).table
rows = [("70% day-ahead DE/LU 2025 per 15-min interval + 30% PPA at 70 EUR/MWh", com, "F5"),
        ("Stuttgart Netze 2025, MV, < 2,500 h/a: energy charge + annual demand charge", gf, None),
        ("Electricity tax 2.05, § 19 StromNEV 1.558 (0.05 above 1 GWh), offshore 0.816, CHP 0.277, concession fee 0.11 (ct/kWh)", lev, "F9"),
        ("Metering (MV, RLM): not yet included", oth, "F6")]
for i, (txt, v, fl) in enumerate(rows, 1):
    cell(t, i, 1, txt, fl)
    cell(t, i, 2, k(v))
    cell(t, i, 3, f"{v/tot*100:.0f}%" if v > 0 else "0%")
    cell(t, i, 4, f"{ct(v):.1f}")
cell(t, 5, 2, k(tot)); cell(t, 5, 3, "100%"); cell(t, 5, 4, f"{ct(tot):.1f}")
f = shp(s11, 208); set_para(f, 0, f"~EUR {tot/1e3:.0f}k/a")
f = shp(s11, 209); set_para(f, 0, f"~{ct(tot):.1f} ct/kWh"); set_para(f, 1, f"delivered ({tot/(grid_mwh*1000)*100:.1f} ct/kWh grid import)")
f = shp(s11, 210); set_para(f, 0, f"~{dlv_mwh/1000:.1f} GWh"); set_para(f, 1, f"delivered per year ({grid_mwh/1000:.2f} GWh grid import)")
f = shp(s11, 47)
set_lines(f, "Note: Values net of VAT; one-off grid-connection costs and on-site PV/BESS not included. Delivered = grid import x 95% charger efficiency. P50 of 50 Monte Carlo runs (P10 - P90 total: "
         f"EUR {site.total_cost_eur_p10/1e3:.0f}k - {site.total_cost_eur_p90/1e3:.0f}k).", "Source: SMARD day-ahead prices 2025; Stuttgart Netze tariff 2025; levy rates 2025 (team table); StromStG; P3 analysis")


# ------------------------------------------------------------------ new slides: common
def strip(slide, keep_ids):
    for s in list(slide.shapes):
        if s.shape_id not in keep_ids:
            if s.shape_type == 3 or s.shape_type == 7:  # chart / OLE: drop the relationship too
                gf_ = s._element
                for el in gf_.iter():
                    for att in (qn("r:id"), qn("r:embed")):
                        rid = el.get(att)
                        if rid and rid in slide.part.rels:
                            slide.part.drop_rel(rid)
            s._element.getparent().remove(s._element)


def clone(src_shape, slide):
    el = copy.deepcopy(src_shape._element)
    slide.shapes._spTree.append(el)
    return slide.shapes[-1]


def header(slide, template, text, x, y, w):
    h = clone(template, slide)
    h.left, h.top, h.width = int(x * U), int(y * U), int(w * U)
    set_para(h, 0, text)
    return h


def card(slide, template_kpi, x, y, w, h, title, body, flag=None):
    c = clone(template_kpi, slide)
    c.left, c.top, c.width, c.height = int(x * U), int(y * U), int(w * U), int(h * U)
    tf = c.text_frame
    tf.vertical_anchor = MSO_ANCHOR.TOP
    p0, p1 = tf.paragraphs[0], tf.paragraphs[1]
    p0.alignment = PP_ALIGN.LEFT; p1.alignment = PP_ALIGN.LEFT
    set_para(c, 0, title); set_para(c, 1, body, flag)
    for r in p0.runs: r.font.size = Pt(14)
    for r in p1.runs: r.font.size = Pt(10)
    return c


keep = {2, 3, 4, 5, 8, 10, 12, 14, 16, 38, 43, 47, 48, 51, 13}
hdr_src = shp(s11, 206)
kpi_src = shp(s11, 208)
tbl_src = shp(s11, 207)


def set_tracker(slide, label):
    set_para(shp(slide, 13), 0, label)


def style_chart_fonts(chart, size=8):
    txPr = chart._chartSpace.chart  # global font via chartSpace txPr
    chart.font.size = Pt(size); chart.font.name = "Montserrat"
    chart.font.color.rgb = RGBColor(0x33, 0x33, 0x33)


def resize_table(gframe, n_rows, col_w, total=True):
    tbl = gframe.table._tbl
    grid = tbl.tblGrid
    cols = grid.findall(qn("a:gridCol"))
    trs = tbl.findall(qn("a:tr"))
    # columns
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
        ext = c.find(".//" + qn("a16:colId")) if False else None
    # fix duplicate a16:colId values
    for i, c in enumerate(cols):
        for e in c.iter("{http://schemas.microsoft.com/office/drawing/2014/main}colId"):
            e.set("val", str(20000 + i))
    # rows: keep header, body template = row 1, total = last
    header_tr, body_tr, total_tr = trs[0], trs[1], trs[-1]
    for tr in trs[1:]:
        tbl.remove(tr)
    for i in range(n_rows - (2 if total else 1)):
        tbl.append(copy.deepcopy(body_tr))
    if total:
        tbl.append(total_tr)
    for tr in tbl.findall(qn("a:tr")):
        for e in tr.iter("{http://schemas.microsoft.com/office/drawing/2014/main}rowId"):
            e.getparent().getparent().getparent().remove(e.getparent().getparent())
    gframe.width = int(sum(col_w) * U)


def fill_row(tbl, r, values, flags=None, size=None, bold=None):
    for c, v in enumerate(values):
        fl = flags.get(c) if flags else None
        cell(tbl, r, c, v, fl)
        if size or bold is not None:
            for p in tbl.cell(r, c).text_frame.paragraphs:
                for run in p.runs:
                    if size: run.font.size = Pt(size)


def set_row_h(tbl, h):
    for tr in tbl._tbl.findall(qn("a:tr")):
        tr.set("h", str(int(h * U)))


# ------------------------------------------------------------------ slide 12: all sites
strip(s12, keep)
set_tracker(s12, "All 25 sites")
sites = ss.copy()
order = ["EnBW", "Aral Pulse", "Allego", "EWE Go", "Ionity"]
sites["cpo_o"] = sites.cpo.map({c: i for i, c in enumerate(order)})
sites = sites.sort_values(["cpo_o", "site_id"])
sites["e"] = sites.cost_eur / sites.energy_mwh
sites["g"] = sites.grid_fee_eur / sites.energy_mwh
sites["l"] = sites.levies_eur / sites.energy_mwh
gmin, gmax = sites.g.min(), sites.g.max()
tmin, tmax = sites.total_eur_mwh.min(), sites.total_eur_mwh.max()
small = sites[sites.n_chargers == 2]
big = sites[sites.energy_mwh > 1000]
set_para(shp(s12, 3), 0, f"Across the 25 sites, modelled 2025 cost ranges from {tmin:.0f} to {tmax:.0f} EUR/MWh; grid fees drive the spread, commodity and levies are nearly flat.")
header(s12, hdr_src, "TOTAL COST PER MWH GRID IMPORT BY SITE, 2025 (P50)", 58, 150, 850)
cd = CategoryChartData()
cd.categories = [f"{r.cpo} | {r.site_id.split('_')[1]}" for r in sites.itertuples()]
cd.add_series("Commodity", [round(v, 1) for v in sites.e])
cd.add_series("Grid fees", [round(v, 1) for v in sites.g])
cd.add_series("Levies / taxes", [round(v, 1) for v in sites.l])
gfm = s12.shapes.add_chart(XL_CHART_TYPE.COLUMN_STACKED, int(58 * U), int(184 * U), int(850 * U), int(445 * U), cd)
gfm.name = "Sites cost chart"
chc = gfm.chart
style_chart_fonts(chc, 8)
chc.has_legend = True; chc.legend.position = XL_LEGEND_POSITION.TOP; chc.legend.include_in_layout = False
chc.legend.font.size = Pt(9)
for ser, th in zip(chc.series, [MSO_THEME_COLOR.ACCENT_1, MSO_THEME_COLOR.ACCENT_5, MSO_THEME_COLOR.ACCENT_3]):
    ser.format.fill.solid(); ser.format.fill.fore_color.theme_color = th
chc.plots[0].gap_width = 40; chc.plots[0].overlap = 100
va = chc.value_axis; va.has_major_gridlines = True
va.major_gridlines.format.line.color.rgb = RGBColor(0xDF, 0xE2, 0xE6); va.format.line.fill.background()
va.tick_labels.font.size = Pt(8); va.has_title = False
va.tick_labels.number_format = "#,##0"; va.tick_labels.number_format_is_linked = False
ca = chc.category_axis; ca.tick_labels.font.size = Pt(7); ca.format.line.color.rgb = RGBColor(0x7F, 0x7F, 0x7F)
# total labels: invisible line series is not allowed on stacked bar via python-pptx; add text labels in category names instead
txPr = ca._element.get_or_add_txPr()
txPr.find(qn("a:bodyPr")).set("rot", "-5400000")
unit = clone(shp(s11, 205), s12); unit.left, unit.top, unit.width = int(58 * U), int(184 * U), int(300 * U)
set_para(unit, 0, "EUR per MWh grid import"); unit.text_frame.paragraphs[0].alignment = PP_ALIGN.LEFT
cx = 925; cw = 361
card(s12, kpi_src, cx, 150, cw, 150, f"Grid fees: {gmin:.0f} - {gmax:.0f} EUR/MWh",
     "All 25 sites stay below 2,500 full-load hours (low demand charge, high energy charge). Low utilisation and the DSO tariff level make grid fees the largest and most variable block.")
card(s12, kpi_src, cx, 310, cw, 150, f"Small sites: up to {small.total_eur_mwh.max():.0f} EUR/MWh",
     f"The 9 sites with 2 charge points range from {small.total_eur_mwh.min():.0f} to {small.total_eur_mwh.max():.0f} EUR/MWh; the 3 sites above 1 GWh from {big.total_eur_mwh.min():.0f} to {big.total_eur_mwh.max():.0f} EUR/MWh (also reduced § 19 rate).")
card(s12, kpi_src, cx, 470, cw, 159, "Grid cap matters at small sites",
     "The placeholder cap (50% of installed power) equals one charger at 2-point sites and lowers their cost by 18 - 84 EUR/MWh vs. no cap, with up to 16% of sessions curtailed. Real grid connection data is the most important missing input.", "F1")
f = shp(s12, 47)
set_lines(f, f"Note: P50 of 50 Monte Carlo runs per site; sessions are synthetic from Charging Radar monthly demand; commodity 70% day-ahead + 30% placeholder PPA; metering not included. Portfolio average {sites.total_cost_eur.sum()/sites.energy_mwh.sum():.0f} EUR/MWh.", "Source: Charging Radar; SMARD; DSO tariffs 2025 per site workbook; Fastned charging-curve databank; P3 analysis")

# ------------------------------------------------------------------ slide 13: CPO table
strip(s13, keep)
set_tracker(s13, "5 CPOs")
c = cpo.set_index("cpo").loc[order]
best, worst = c.eur_mwh_total.idxmin(), c.eur_mwh_total.idxmax()
set_para(shp(s13, 3), 0, f"At CPO level, modelled 2025 cost ranges from {c.eur_mwh_total.min():.0f} EUR/MWh ({best}) to {c.eur_mwh_total.max():.0f} EUR/MWh ({worst}); large, well-used sites pull the average down.")
header(s13, hdr_src, "COST PER CPO, SUM OVER 5 SITES EACH, 2025", 58, 150, 1228)
tg = clone(tbl_src, s13); tg.left, tg.top = int(58 * U), int(192 * U)
cols = [150, 120, 130, 150, 150, 150, 200, 178]
resize_table(tg, 7, cols)
tb = tg.table
fill_row(tb, 0, ["CPO", "Grid import GWh", "Peak sum MW", "Commodity EUR/MWh", "Grid fees EUR/MWh", "Levies EUR/MWh", "Total EUR/MWh P50 (P10 - P90)", "Total without cap EUR/MWh"])
for i, (name, r) in enumerate(c.iterrows(), 1):
    fill_row(tb, i, [f"■ {name}", f"{r.energy_mwh/1000:.2f}", f"{r.peak_15min_kw/1000:.1f}", f"{r.eur_mwh_energy:.0f}",
                     f"{r.eur_mwh_grid:.0f}", f"{r.eur_mwh_levies:.0f}",
                     f"{r.eur_mwh_total:.0f} ({r.eur_mwh_total_p10:.0f} - {r.eur_mwh_total_p90:.0f})", f"{r.eur_mwh_total_nocap:.0f}"])
E = ss.energy_mwh.sum()
fill_row(tb, 6, ["All 25 sites", f"{E/1000:.2f}", f"{ss.peak_15min_kw.sum()/1000:.1f}", f"{ss.cost_eur.sum()/E:.0f}", f"{ss.grid_fee_eur.sum()/E:.0f}",
                 f"{ss.levies_eur.sum()/E:.0f}", f"{ss.total_cost_eur.sum()/E:.0f}", f"{ss.total_cost_nocap_eur.sum()/E:.0f}"])
for c_ in range(8):
    for run in tb.cell(6, c_).text_frame.paragraphs[0].runs:
        run.font.size = Pt(10); run.font.bold = True
        run.font.color.theme_color = MSO_THEME_COLOR.ACCENT_1
# right-align numeric columns, keep CPO marker colour plain
for r_ in range(7):
    for c_ in range(1, 8):
        for p in tb.cell(r_, c_).text_frame.paragraphs:
            p.alignment = PP_ALIGN.RIGHT
set_row_h(tb, 40)
ky = 192 + 7 * 40 + 25
card(s13, kpi_src, 58, ky, 400, 140, "Commodity is almost the same for all",
     f"{c.eur_mwh_energy.min():.0f} - {c.eur_mwh_energy.max():.0f} EUR/MWh: every CPO buys at the same 2025 day-ahead curve with the same placeholder PPA. Load shape differences move it by a few EUR/MWh only.", "F5")
card(s13, kpi_src, 472, ky, 400, 140, "Grid fees separate the CPOs",
     f"{c.eur_mwh_grid.min():.0f} EUR/MWh ({c.eur_mwh_grid.idxmin()}) to {c.eur_mwh_grid.max():.0f} EUR/MWh ({c.eur_mwh_grid.idxmax()}). Sites with few sessions spread the annual demand charge over little energy.")
card(s13, kpi_src, 886, ky, 400, 140, "The selection drives the ranking",
     "Five sites per CPO is a sample, not the network. EnBW and Ionity include sites above 1 GWh; Allego and EWE Go are mostly small sites. Compare like-for-like site types before concluding.")
f = shp(s13, 47)
set_lines(f, "Note: per Monte Carlo run the cost of the 5 sites is summed, then P10 / P50 / P90 are taken; peak sum = sum of site peaks (not simultaneous). Same placeholders as on the site slides.", "Source: Charging Radar; SMARD; DSO tariffs 2025 per site workbook; Fastned charging-curve databank; P3 analysis")

# ------------------------------------------------------------------ slide 14: open points
strip(s14, keep)
set_tracker(s14, "Open points")
set_para(shp(s14, 3), 0, "Ten inputs are still placeholders or open; grid connection size and PPA terms move the result most.")
header(s14, hdr_src, "PLACEHOLDERS AND OPEN POINTS (RED F-NUMBERS IN THE DECK)", 58, 150, 1228)
tg = clone(tbl_src, s14); tg.left, tg.top = int(58 * U), int(190 * U)
resize_table(tg, 12, [55, 235, 530, 90, 318], total=False)
tb = tg.table
flags = [
    ("F1", "Grid connection size and voltage level", "50% of installed DC power (2.3 MW at ENBW_001); MV per workbook", "7, 8, 9, 12", "grid_connection_kw per site; confirm take-off level"),
    ("F2", "Arrival state of charge", "Beta(2.5, 7): P10 - P90 10 - 45%, target 80%", "7, 8", "Measured arrival SoC or energy per session"),
    ("F3", "Vehicle mix", "Equal weight per Fastned curve, not market shares; Fastned terms to check before client use", "7, 8", "Registration-based weights (brand, model)"),
    ("F4", "Arrival time profile", "Generic HPC hourly profile for all sites", "8", "Hourly arrival profile per CPO or site"),
    ("F5", "PPA share and price", "30% at 70 EUR/MWh, rest day-ahead (perfect forecast)", "10, 11, 13", "Actual sourcing per CPO, or 100% day-ahead"),
    ("F6", "Metering fee", "EUR 0 for 23 of 25 sites (template shows EUR 610/a for ENBW_001)", "7, 9, 11", "metering_fee_eur_a per site"),
    ("F7", "Demand data quality", "ENBW_001: June gap filled (2 -> 180 sessions/day), March kept (266/day); reported utilisation below sessions x duration in Jan - May", "7, 8", "Check charger count history and June 2025 data"),
    ("F8", "Synthetic sessions", "Poisson starts, lognormal plug-in time (cv 0.6, 5 - 240 min)", "8", "Session-level data, if available"),
    ("F9", "Taxes and levies", "Concession fee 0.11 ct/kWh (special contract), no exemptions", "11", "Confirm rates and exemptions"),
    ("F10", "Losses", "Charger efficiency 95% only; no auxiliary load or transformer losses", "8", "Typical auxiliary load and transformer loss"),
]
fill_row(tb, 0, ["#", "Item", "Value used now", "Slides", "Input needed"])
for i, row in enumerate(flags, 1):
    fill_row(tb, i, list(row), size=9)
    for run in tb.cell(i, 0).text_frame.paragraphs[0].runs:
        run.font.color.rgb = FLAG; run.font.bold = True
fill_row(tb, 11, ["", "Also open", "Late openings ENBW_002, EWEGO_004, EWEGO_005; gap months (data gap vs. closure); is 2025 the only year needed?", "-", "Confirmation"], size=9)
set_row_h(tb, 36)
set_row_h_first = tb._tbl.findall(qn("a:tr"))[0].set("h", str(int(30 * U)))
for r_ in range(12):
    for c_ in range(5):
        for p in tb.cell(r_, c_).text_frame.paragraphs:
            p.alignment = PP_ALIGN.CENTER if c_ == 3 else PP_ALIGN.LEFT
f = shp(s14, 47)
set_lines(f, "Note: batch results/sites/20261120-153341-dacd1a21 (run 20 Nov 2026). All values are modelled, not metered.", "Source: P3 analysis")

prs.save(OUT)
print("saved", OUT)
