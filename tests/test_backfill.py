"""Change request: rows more than 2 h late, applied with pipeline.backfill (R1 still applies, R3 recomputed).

KPI columns: ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec
"""
import pytest

from conftest import incidents, intervals

T0, T1, T2, T3 = (f"2026-12-07T00:{m:02d}:00Z" for m in (0, 5, 10, 15))

MAIN = """
    1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
    2,2026-12-07T00:05:00Z,S1-1,1500,10,5,0,10,300
    3,2026-12-07T00:15:00Z,S1-1,2600,10,5,0,10,300
    4,2026-12-07T00:00:00Z,S2-1,5000,10,5,0,10,300
    5,2026-12-07T00:05:00Z,S2-1,5400,10,5,0,10,300
"""  # S1-1 has no row at T2; S2-1 is an unrelated cell


def test_late_row_fills_a_gap_and_next_volume_changes(run_pipeline):
    con = run_pipeline(MAIN, late_rows="""
        100,2026-12-07T00:10:00Z,S1-1,2000,0.5,5,0,10,300
    """)
    rows = intervals(con, "S1-1")
    assert list(rows) == [T0, T1, T2, T3]
    assert [r["volume_bytes"] for r in rows.values()] == [0, 500, 500, 600]   # T3 was 1100 before
    assert rows[T2]["prb_util"] == pytest.approx(0.5)     # S1 is ALPHA: not a ratio vendor, unchanged


def test_late_row_with_higher_seq_replaces(run_pipeline):
    con = run_pipeline(MAIN, late_rows="""
        100,2026-12-07T00:05:00Z,S1-1,1700,10,5,0,10,300
    """)
    rows = intervals(con, "S1-1")
    assert rows[T1]["ingest_seq"] == 100
    assert rows[T1]["volume_bytes"] == 700     # 1700 - 1000
    assert rows[T3]["volume_bytes"] == 900     # 2600 - 1700 (next reading recomputed too)


def test_late_row_with_lower_seq_is_ignored(run_pipeline):
    con = run_pipeline(MAIN, late_rows="""
        1,2026-12-07T00:05:00Z,S1-1,1700,10,5,0,10,0
    """)
    rows = intervals(con, "S1-1")
    assert rows[T1]["ingest_seq"] == 2
    assert rows[T1]["down"] == 0
    assert [r["volume_bytes"] for r in rows.values()] == [0, 500, 1100]


def test_other_cells_are_untouched(run_pipeline):
    con = run_pipeline(MAIN, late_rows="""
        100,2026-12-07T00:10:00Z,S1-1,2000,10,5,0,10,300
    """)
    assert [r["volume_bytes"] for r in intervals(con, "S2-1").values()] == [0, 400]


def test_filled_gap_joins_two_down_runs_into_an_incident(run_pipeline):
    # down, down, missing, down, down: two runs of 2, below the 3-interval rule -> no incident.
    # A late down row in the gap makes one run of 5 -> one incident.
    feed = """
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,1000,0,0,0,0,0
        3,2026-12-07T00:10:00Z,S1-1,1000,0,0,0,0,0
        4,2026-12-07T00:20:00Z,S1-1,1000,0,0,0,0,0
        5,2026-12-07T00:25:00Z,S1-1,1000,0,0,0,0,0
        6,2026-12-07T00:30:00Z,S1-1,1500,10,5,0,10,300
    """
    assert incidents(run_pipeline(feed)) == []
    con = run_pipeline(feed, late_rows="""
        100,2026-12-07T00:15:00Z,S1-1,1000,0,0,0,0,0
    """)
    [inc] = incidents(con)
    assert (inc["start_ts"], inc["end_ts"]) == ("2026-12-07T00:05:00Z", "2026-12-07T00:30:00Z")
    assert inc["planned"] == 0


def test_late_ratio_vendor_prb_is_normalised(run_pipeline):
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,C1-1,1000,0.2,5,0,10,300
    """, late_rows="""
        100,2026-12-07T00:05:00Z,C1-1,1200,0.455,5,0,10,300
    """)
    assert intervals(con, "C1-1")[T1]["prb_util"] == pytest.approx(45.5)
