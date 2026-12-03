import copy
import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from chargepark.metered import (_minutes, load_session_data, metered_monthly, metered_sessions,
                                read_session_file)
from chargepark.sites import resolve_demand, workbook_from_frames
from test_sites import site_frames

ROOT = Path(__file__).resolve().parents[1]


def raw(rows):
    """rows: (YYYY-MM-DD HH:MM, duration min)"""
    return pd.DataFrame({"start": pd.to_datetime([r[0] for r in rows]),
                         "duration_min": [float(r[1]) for r in rows]})


def site(cfg, mix="1x300;1x150"):
    return workbook_from_frames(site_frames(mix=mix)).sites.loc["S1"]


def test_minutes_parsing():
    assert _minutes(dt.time(1, 30)) == 90
    assert _minutes(dt.timedelta(days=1, minutes=5)) == 1445
    assert _minutes(0.5) == 720


def test_fastest_free_charger_and_over_capacity(cfg):
    cfg = no_fill(cfg)
    r = raw([("2025-03-01 10:00", 30), ("2025-03-01 10:05", 30), ("2025-03-01 10:10", 30),
             ("2025-03-01 11:00", 20)])
    s, rep = metered_sessions(site(cfg), r, "f.xlsx", 2025, cfg, "S1")
    assert list(s["charger_kw"]) == [300, 150, 300, 300]     # 3rd: both busy -> first free (300)
    assert rep.over_capacity == 1 and rep.kept == 4 and rep.lost == 0
    assert (s["wait_min"] == 0).all()
    assert s["start"].iloc[1] == pd.Timestamp("2025-03-01 10:05")   # real start times kept


def test_clip_and_outside_year(cfg):
    cfg = no_fill(cfg)
    r = raw([("2024-12-31 23:00", 30), ("2025-06-01 08:00", 2000), ("2025-12-31 23:50", 60)])
    s, rep = metered_sessions(site(cfg), r, "f.xlsx", 2025, cfg, "S1")
    assert rep.outside_year == 1 and rep.clipped_long == 1 and rep.kept == 2
    assert s["duration_min"].max() == cfg["sites"]["session_data"]["max_duration_min"]
    assert bool(s["wrapped"].iloc[-1])


def test_demand_scale_on_metered(cfg):
    c = no_fill(cfg)
    c["sites"]["demand_scale"] = 2.0
    r = raw([(f"2025-05-{d:02d} 12:00", 30) for d in range(1, 29)] * 20)
    s, rep = metered_sessions(site(c, "60x300"), r, "f.xlsx", 2025, c, "S1")
    assert rep.scaled_from == 560 and 1000 < rep.kept < 1250 and rep.lost == 0
    assert (s["start"].dt.month == 5).all() and (s["start"].dt.hour == 12).all()


def test_copies_queue_for_a_free_charger(cfg):
    c = no_fill(cfg)
    c["sites"]["demand_scale"] = 2.0
    r = raw([(f"2025-05-{d:02d} 12:00", 30) for d in range(1, 29)] * 2)    # 2 recorded per day, 2 chargers
    s, rep = metered_sessions(site(c, "2x300"), r, "f.xlsx", 2025, c, "S1")
    assert rep.over_capacity == 0                         # recorded sessions fit
    assert rep.lost > 0 and rep.kept == len(s) < 112      # copies on a full charger are lost (wait > 15 min)
    t0 = s["start"].astype("int64") // 60_000_000_000
    t1 = s["end"].astype("int64") // 60_000_000_000
    for _, g in s.assign(a=t0, b=t1).groupby("charger_id"):  # one session at a time per charger
        assert (g["a"].to_numpy()[1:] >= g["b"].to_numpy()[:-1]).all()


def no_fill(cfg):
    c = copy.deepcopy(cfg)
    c["sites"]["session_data"]["fill_gaps"] = False
    c["sites"]["session_data"]["replace_months"] = {}
    c["sites"]["session_data"]["fill_empty_months"] = False
    return c


def test_monthly_table(cfg):
    cfg = no_fill(cfg)
    wb = workbook_from_frames(site_frames())
    sd = resolve_demand("S1", wb.demand, 2025, cfg)
    r = raw([("2025-01-10 10:00", 30)] * 31 + [("2025-03-10 10:00", 60)])
    s, _ = metered_sessions(site(cfg, "40x300"), r, "f.xlsx", 2025, cfg, "S1")
    m = metered_monthly(s, sd.monthly, 2025).set_index("month")
    assert m.loc[1, "sessions_used"] == pytest.approx(1.0) and m.loc[1, "sessions_in"] == 20.0
    assert m.loc[2, "status"] == "not_open" and m.loc[3, "duration_used"] == 60


def daily(months, per_day, hour=10, dur=30):
    """per_day sessions on every day of the given months of 2025."""
    rows = []
    for m in months:
        for day in pd.date_range(f"2025-{m:02d}-01", periods=pd.Timestamp(f"2025-{m:02d}-01").days_in_month):
            rows += [(f"{day:%Y-%m-%d} {hour:02d}:{k:02d}", dur) for k in range(per_day)]
    return rows


def test_gap_month_filled_from_neighbour_days(cfg):
    c = copy.deepcopy(cfg)
    c["sites"]["session_data"]["fill_gaps"] = True
    c["sites"]["session_data"]["replace_months"] = {}
    r = raw(daily([m for m in range(1, 13) if m != 6], 10) + daily([6], 1, hour=3, dur=99))
    s, rep = metered_sessions(site(c, "40x300"), r, "f.xlsx", 2025, c, "S1")
    m = rep.months.set_index("month")
    assert m.loc[6, "status"] == "gap_filled" and m.loc[6, "filled_from"] == "May and Jul"
    assert m.loc[6, "sessions_metered"] == pytest.approx(1.0) and (m.drop(6)["status"] == "ok").all()
    jun = s[s["start"].dt.month == 6]
    assert len(jun) == 300 and (jun["start"].dt.hour == 10).all() and (jun["duration_min"] == 30).all()
    t = metered_monthly(s, None, 2025, rep.months).set_index("month")
    assert t.loc[6, "sessions_used"] == pytest.approx(10.0) and t.loc[6, "status"] == "gap_filled"
    s2, _ = metered_sessions(site(c, "40x300"), r, "f.xlsx", 2025, c, "S1")
    assert s2["start"].equals(s["start"])                     # deterministic per site


def test_replace_months_and_day_type(cfg):
    c = copy.deepcopy(cfg)
    c["sites"]["session_data"]["fill_gaps"] = True
    c["sites"]["session_data"]["replace_months"] = {"S1": {"months": [3], "from": [2]}}
    rows = daily(range(1, 13), 5)
    for day in pd.date_range("2025-02-01", "2025-02-28"):     # Feb weekends: sessions at 20:00
        if day.day_of_week >= 5:
            rows += [(f"{day:%Y-%m-%d} 20:00", 45)] * 3
    s, rep = metered_sessions(site(c, "40x300"), raw(rows), "f.xlsx", 2025, c, "S1")
    m = rep.months.set_index("month")
    assert m.loc[3, "status"] == "replaced" and m.loc[3, "filled_from"] == "Feb"
    mar = s[s["start"].dt.month == 3]
    we = mar["start"].dt.day_of_week >= 5
    assert (mar.loc[we, "start"].dt.hour == 20).sum() == 3 * 10   # 10 weekend days in Mar 2025
    assert (mar.loc[~we, "start"].dt.hour == 10).all()


def test_load_session_data_unknown_name(cfg, tmp_path):
    f = tmp_path / "s.csv"
    pd.DataFrame({"Site": ["A", "B"], "Charging Session": [1, 2], "Start Date": ["01.02.2025"] * 2,
                  "Start Time": ["10:00", "11:00"], "Duration": ["00:30", "00:45"]}).to_csv(f, index=False)
    df = read_session_file(f)
    assert df["duration_min"].tolist() == [30, 45]
    assert df["start"].iloc[1] == pd.Timestamp("2025-02-01 11:00")
    c = copy.deepcopy(cfg)
    c["sites"]["session_data"] = {"enabled": True, "files": [str(f)], "site_names": {"A": "S1"}}
    with pytest.raises(ValueError, match="B"):
        load_session_data(c)
    c["sites"]["session_data"]["site_names"]["B"] = "S2"
    got = load_session_data(c)
    assert set(got) == {"S1", "S2"} and len(got["S1"][0]) == 1


@pytest.mark.slow
def test_real_session_files_map_to_workbook(cfg):
    files = cfg["sites"]["session_data"]["files"]
    if not all(Path(f).exists() for f in files):
        pytest.skip("session data files absent")
    data = load_session_data(cfg)
    from chargepark.sites import load_workbook
    wb = load_workbook(cfg["sites"]["workbook"])
    excl = set(cfg["sites"]["exclude_cpos"])
    assert set(data) == set(wb.sites.index[~wb.sites["cpo"].isin(excl)]) and len(data) == 25
    assert all(len(df) > 100 for df, _ in data.values())


def test_empty_months_before_opening(cfg):
    c = copy.deepcopy(cfg)
    c["sites"]["session_data"].update(fill_gaps=True, replace_months={})
    rows = [r for r in daily(range(9, 13), 10) if r[0] >= "2025-09-11"]        # opened 11 Sep
    c["sites"]["session_data"]["fill_empty_months"] = False
    _, rep = metered_sessions(site(c, "40x300"), raw(rows), "f.csv", 2025, c, "S1")
    assert (rep.months.set_index("month").loc[1:8, "status"] == "not_open").all()
    c["sites"]["session_data"]["fill_empty_months"] = True
    s, rep = metered_sessions(site(c, "40x300"), raw(rows), "f.csv", 2025, c, "S1")
    m = rep.months.set_index("month")
    assert (m.loc[1:8, "status"] == "gap_filled").all() and (m.loc[1:8, "filled_from"] == "Sep").all()
    assert (s["start"].dt.month == 1).sum() == 310           # days before opening are no donors
    assert (s["start"].dt.month == 9).sum() == 200           # opening month kept as recorded


def test_months_before_opening_take_demand_level(cfg):
    c = copy.deepcopy(cfg)
    c["sites"]["session_data"].update(fill_gaps=True, fill_empty_months=True, replace_months={},
                                      opening_level_from_demand=True)
    rows = [r for r in daily(range(9, 13), 10) if r[0] >= "2025-09-11"]        # opened 11 Sep
    level = np.array([20.0] * 8 + [5.0, 10, 10, 10])                            # CR sessions per day
    s, rep = metered_sessions(site(c, "40x300"), raw(rows), "f.csv", 2025, c, "S1", level)
    m = rep.months.set_index("month")
    assert (m.loc[1:8, "level_from"] == "Charging Radar").all() and (m.loc[9:, "level_from"] == "").all()
    n = s["start"].dt.month.value_counts()
    assert n[1] == 620 and n[2] == 560                       # 20 per day, not the 10 of the donor days
    assert n[9] == 200 and n[12] == 310                      # recorded months unchanged
    assert set(s.loc[s["start"].dt.month == 1, "duration_min"]) <= set(s.loc[s["start"].dt.month >= 9, "duration_min"])
    c["sites"]["session_data"]["opening_level_from_demand"] = False
    s2, _ = metered_sessions(site(c, "40x300"), raw(rows), "f.csv", 2025, c, "S1", level)
    assert (s2["start"].dt.month == 1).sum() == 310


def test_file_without_site_column(tmp_path):
    f = tmp_path / "ALDI_X.csv"
    pd.DataFrame({"Charging Session": ["1", "2"], "Start Date": ["08.11.2025", "09.11.2025"],
                  "Start Time": ["17:13", "08:05"], "Duration": ["00:39", "25:10"]}).to_csv(f, index=False)
    d = read_session_file(f)
    assert list(d["site_name"]) == ["ALDI_X"] * 2 and list(d["duration_min"]) == [39, 1510]
    assert d["start"].iloc[0] == pd.Timestamp("2025-11-08 17:13")
