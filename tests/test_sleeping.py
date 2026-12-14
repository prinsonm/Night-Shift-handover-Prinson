"""Sleeping cells: day-2 runs of full availability with ~0 traffic/users while day 1 at that time was busy."""
from datetime import datetime, timedelta

DAY1 = datetime(2026, 12, 7)
DAY2 = datetime(2026, 12, 8)
MB = 1_000_000


def two_days(cell, day1_step, day2_step=0, n=8, day2_rrc=0, day2_avail=300, day2_missing=()):
    """n readings from 00:00 on day 1, then n from 00:00 on day 2, for one cell.

    The counter grows by day1_step per interval on day 1 and day2_step on day 2 (0 = no traffic).
    day2_missing: indexes of day-2 slots that get no row at all.
    """
    lines, counter = [], 10_000_000_000
    for day, step, rrc, avail in ((DAY1, day1_step, 5, 300), (DAY2, day2_step, day2_rrc, day2_avail)):
        for i in range(n):
            counter += step
            if day is DAY2 and i in day2_missing:
                continue
            ts = day + timedelta(minutes=5 * i)
            lines.append(f"{ts:%Y-%m-%dT%H:%M:%SZ},{cell},{counter},10,{rrc},0,10,{avail}")
    return "\n".join(f"{seq},{line}" for seq, line in enumerate(lines, 1))


def sleeping(con):
    return con.execute("SELECT * FROM sleeping ORDER BY cell_id, start_ts").fetchall()


def test_busy_day1_silent_day2_is_a_suspect(run_pipeline):
    con = run_pipeline(two_days("S1-1", day1_step=500 * MB))
    [s] = sleeping(con)
    assert (s["cell_id"], s["site_id"]) == ("S1-1", "S1")
    assert (s["start_ts"], s["end_ts"]) == ("2026-12-08T00:00:00Z", "2026-12-08T00:40:00Z")
    assert s["slots"] == 8
    assert s["day2_avg_bytes"] == 0
    assert s["day1_avg_bytes"] == 437_500_000     # 7 x 500 MB / 8 (day 1's first reading counts as 0, R3)


def test_quiet_on_both_days_is_not_a_suspect(run_pipeline):
    con = run_pipeline(two_days("S1-1", day1_step=1 * MB))   # 1 MB/interval on day 1: a quiet cell
    assert sleeping(con) == []


def test_run_shorter_than_min_slots_is_not_a_suspect(run_pipeline):
    con = run_pipeline(two_days("S1-1", day1_step=500 * MB, n=5))
    assert sleeping(con) == []


def test_missing_row_breaks_the_run(run_pipeline):
    # 4 silent + missing + 4 silent: two runs of 4, each below 6.
    con = run_pipeline(two_days("S1-1", day1_step=500 * MB, n=9, day2_missing={4}))
    assert sleeping(con) == []


def test_down_intervals_are_not_sleeping(run_pipeline):
    con = run_pipeline(two_days("S1-1", day1_step=500 * MB, day2_avail=0))   # down is an incident, not asleep
    assert sleeping(con) == []


def test_users_connected_is_not_sleeping(run_pipeline):
    con = run_pipeline(two_days("S1-1", day1_step=500 * MB, day2_rrc=3))     # rrc_conn 3 > SLEEP_MAX_RRC
    assert sleeping(con) == []


def test_decommissioned_cell_is_never_a_suspect(run_pipeline):
    con = run_pipeline(two_days("D1-1", day1_step=500 * MB))
    assert sleeping(con) == []
