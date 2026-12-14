"""Per-interval rules: R1 duplicates, R2 late rows, R3 traffic, R4 down, R7 PRB.

KPI columns: ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec
"""
import pytest

from conftest import intervals

T0 = "2026-12-07T00:00:00Z"
T1 = "2026-12-07T00:05:00Z"
T2 = "2026-12-07T00:10:00Z"
T3 = "2026-12-07T00:15:00Z"


def test_duplicate_highest_ingest_seq_wins(run_pipeline):
    # T1 arrives twice; the second copy (seq 3) must win, including its avail_sec.
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,1500,10,5,0,10,0
        3,2026-12-07T00:05:00Z,S1-1,1800,20,6,0,10,300
    """)
    rows = intervals(con, "S1-1")
    assert list(rows) == [T0, T1]              # one row per (cell, interval)
    assert rows[T1]["ingest_seq"] == 3
    assert rows[T1]["volume_bytes"] == 800     # 1800 - 1000, not 1500 - 1000
    assert rows[T1]["down"] == 0               # the losing copy's avail_sec=0 is ignored


def test_late_row_is_placed_in_time_order(run_pipeline):
    # T0 arrives last (15 min late, inside the 2 h limit). R3 must use time order, not arrival order.
    con = run_pipeline("""
        1,2026-12-07T00:05:00Z,S1-1,1500,10,5,0,10,300
        2,2026-12-07T00:10:00Z,S1-1,2500,10,5,0,10,300
        3,2026-12-07T00:15:00Z,S1-1,2600,10,5,0,10,300
        4,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
    """)
    rows = intervals(con, "S1-1")
    assert list(rows) == [T0, T1, T2, T3]
    assert [r["volume_bytes"] for r in rows.values()] == [0, 500, 1000, 100]


def test_first_reading_is_zero(run_pipeline):
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,7000000000,10,5,0,10,300
    """)
    assert intervals(con, "S1-1")[T0]["volume_bytes"] == 0


def test_counter_restart_volume_is_this_reading(run_pipeline):
    # Counter drops from 5000 to 300: the cell restarted, so volume = 300.
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,5000,10,5,0,10,300
        3,2026-12-07T00:10:00Z,S1-1,300,10,5,0,10,300
        4,2026-12-07T00:15:00Z,S1-1,700,10,5,0,10,300
    """)
    rows = intervals(con, "S1-1")
    assert [r["volume_bytes"] for r in rows.values()] == [0, 4000, 300, 400]


def test_missing_row_is_not_down(run_pipeline):
    # No row for T2. It must not appear as down, and T3's delta is taken from T1 (previous reading).
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,1500,10,5,0,10,300
        3,2026-12-07T00:15:00Z,S1-1,2100,10,5,0,10,300
    """)
    rows = intervals(con, "S1-1")
    assert list(rows) == [T0, T1, T3]          # no row invented for T2
    assert all(r["down"] == 0 for r in rows.values())
    assert rows[T3]["volume_bytes"] == 600
    assert con.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 0


def test_down_only_when_avail_sec_is_zero(run_pipeline):
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,1000,0,0,0,0,0
        3,2026-12-07T00:10:00Z,S1-1,1000,0,0,0,0,1
    """)
    rows = intervals(con, "S1-1")
    assert [r["down"] for r in rows.values()] == [0, 1, 0]   # avail_sec=1 is degraded, not down


def test_prb_normalised_per_vendor(run_pipeline):
    # Profiling showed the dictionary is wrong: BRAVO sends a percentage, CHARLIE sends a 0-1 ratio.
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,45.5,5,0,10,300
        2,2026-12-07T00:00:00Z,B1-1,1000,45.5,5,0,10,300
        3,2026-12-07T00:00:00Z,C1-1,1000,0.455,5,0,10,300
        4,2026-12-07T00:05:00Z,C1-1,1000,,5,0,10,300
    """)
    assert intervals(con, "S1-1")[T0]["prb_util"] == pytest.approx(45.5)   # ALPHA: unchanged
    assert intervals(con, "B1-1")[T0]["prb_util"] == pytest.approx(45.5)   # BRAVO: unchanged
    assert intervals(con, "C1-1")[T0]["prb_util"] == pytest.approx(45.5)   # CHARLIE: x100
    assert intervals(con, "C1-1")[T1]["prb_util"] is None                  # empty stays empty


def test_same_result_with_1_and_4_workers(run_pipeline):
    # Duplicates, a late row and a restart spread over several cells (so several workers get work).
    feed = """
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:00:00Z,S2-1,9000,10,5,0,10,300
        3,2026-12-07T00:05:00Z,S1-1,1500,10,5,0,10,300
        4,2026-12-07T00:05:00Z,B1-1,2000,50,5,0,10,300
        5,2026-12-07T00:05:00Z,S2-1,100,10,5,0,10,300
        6,2026-12-07T00:10:00Z,C1-1,500,0.5,5,0,10,0
        7,2026-12-07T00:05:00Z,S1-1,1600,10,5,0,10,300
        8,2026-12-07T00:00:00Z,B1-1,1500,40,5,0,10,300
        9,2026-12-07T00:15:00Z,C1-1,800,0.5,5,0,10,0
    """
    cols = "cell_id, ts, ingest_seq, volume_bytes, prb_util, rrc_conn, avail_sec, down"
    one = run_pipeline(feed, workers=1).execute(f"SELECT {cols} FROM intervals ORDER BY cell_id, ts").fetchall()
    four = run_pipeline(feed, workers=4).execute(f"SELECT {cols} FROM intervals ORDER BY cell_id, ts").fetchall()
    assert [tuple(r) for r in one] == [tuple(r) for r in four]
    assert len(one) == 8                        # 9 rows, 1 duplicate
