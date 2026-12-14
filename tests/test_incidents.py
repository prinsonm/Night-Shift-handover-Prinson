"""Incident rules: R5 consecutive downs + site merge, R6 planned vs unplanned, decommissioned cells.

R5 after the change request: an incident needs 3 consecutive down intervals (MIN_DOWN_INTERVALS).

KPI columns: ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec
"""
from conftest import incidents


def test_single_down_interval_is_not_an_incident(run_pipeline):
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,1000,0,0,0,0,0
        3,2026-12-07T00:10:00Z,S1-1,1500,10,5,0,10,300
    """)
    assert incidents(con) == []


def test_two_consecutive_down_intervals_is_no_longer_an_incident(run_pipeline):
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,1000,0,0,0,0,0
        3,2026-12-07T00:10:00Z,S1-1,1000,0,0,0,0,0
        4,2026-12-07T00:15:00Z,S1-1,1500,10,5,0,10,300
    """)
    assert incidents(con) == []


def test_two_consecutive_down_intervals_with_original_rule(run_pipeline, tmp_path):
    # The baseline is rebuilt with the original rule (2). Same feed -> one incident.
    from detect.incidents import build_incidents
    from pipeline.config import ORIGINAL_MIN_DOWN_INTERVALS
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,1000,0,0,0,0,0
        3,2026-12-07T00:10:00Z,S1-1,1000,0,0,0,0,0
        4,2026-12-07T00:15:00Z,S1-1,1500,10,5,0,10,300
    """)
    d = tmp_path / "run1"
    build_incidents(str(d / "results.sqlite"), str(d / "maintenance.csv"), str(d / "cells.csv"),
                    min_down=ORIGINAL_MIN_DOWN_INTERVALS)
    [inc] = incidents(con)
    assert (inc["start_ts"], inc["end_ts"]) == ("2026-12-07T00:05:00Z", "2026-12-07T00:15:00Z")


def test_three_consecutive_down_intervals_is_an_incident(run_pipeline):
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,1000,0,0,0,0,0
        3,2026-12-07T00:10:00Z,S1-1,1000,0,0,0,0,0
        4,2026-12-07T00:15:00Z,S1-1,1000,0,0,0,0,0
        5,2026-12-07T00:20:00Z,S1-1,1500,10,5,0,10,300
    """)
    [inc] = incidents(con)
    assert inc["site_id"] == "S1"
    assert inc["cells"] == "S1-1"
    assert inc["start_ts"] == "2026-12-07T00:05:00Z"
    assert inc["end_ts"] == "2026-12-07T00:20:00Z"     # end of the last down interval
    assert inc["planned"] == 0


def test_missing_row_breaks_a_down_run(run_pipeline):
    # down, down, missing, down: missing is not down (R4), so there are never 3 consecutive downs.
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,1000,0,0,0,0,0
        3,2026-12-07T00:10:00Z,S1-1,1000,0,0,0,0,0
        4,2026-12-07T00:20:00Z,S1-1,1000,0,0,0,0,0
        5,2026-12-07T00:25:00Z,S1-1,1500,10,5,0,10,300
    """)
    assert incidents(con) == []


def test_missing_row_splits_down_runs_into_two_incidents(run_pipeline):
    # 3 down, missing, 3 down: two runs. Same site, but they do not overlap, so not merged.
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,S1-1,1000,0,0,0,0,0
        3,2026-12-07T00:10:00Z,S1-1,1000,0,0,0,0,0
        4,2026-12-07T00:15:00Z,S1-1,1000,0,0,0,0,0
        5,2026-12-07T00:25:00Z,S1-1,1000,0,0,0,0,0
        6,2026-12-07T00:30:00Z,S1-1,1000,0,0,0,0,0
        7,2026-12-07T00:35:00Z,S1-1,1000,0,0,0,0,0
        8,2026-12-07T00:40:00Z,S1-1,1500,10,5,0,10,300
    """)
    first, second = incidents(con)
    assert (first["start_ts"], first["end_ts"]) == ("2026-12-07T00:05:00Z", "2026-12-07T00:20:00Z")
    assert (second["start_ts"], second["end_ts"]) == ("2026-12-07T00:25:00Z", "2026-12-07T00:40:00Z")


def test_overlapping_incidents_on_same_site_count_once(run_pipeline):
    # S1-1 down 00:05-00:20, S1-2 down 00:10-00:25 -> one S1 incident 00:05-00:25.
    # S2-1 is down at the same time but is another site -> its own incident.
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,S1-1,1000,10,5,0,10,300
        2,2026-12-07T00:00:00Z,S1-2,1000,10,5,0,10,300
        3,2026-12-07T00:00:00Z,S2-1,1000,10,5,0,10,300
        4,2026-12-07T00:05:00Z,S1-1,1000,0,0,0,0,0
        5,2026-12-07T00:05:00Z,S1-2,1500,10,5,0,10,300
        6,2026-12-07T00:05:00Z,S2-1,1500,10,5,0,10,300
        7,2026-12-07T00:10:00Z,S1-1,1000,0,0,0,0,0
        8,2026-12-07T00:10:00Z,S1-2,1500,0,0,0,0,0
        9,2026-12-07T00:10:00Z,S2-1,1500,0,0,0,0,0
        10,2026-12-07T00:15:00Z,S1-1,1000,0,0,0,0,0
        11,2026-12-07T00:15:00Z,S1-2,1500,0,0,0,0,0
        12,2026-12-07T00:15:00Z,S2-1,1500,0,0,0,0,0
        13,2026-12-07T00:20:00Z,S1-1,1500,10,5,0,10,300
        14,2026-12-07T00:20:00Z,S1-2,1500,0,0,0,0,0
        15,2026-12-07T00:20:00Z,S2-1,1500,0,0,0,0,0
        16,2026-12-07T00:25:00Z,S1-1,2000,10,5,0,10,300
        17,2026-12-07T00:25:00Z,S1-2,2000,10,5,0,10,300
        18,2026-12-07T00:25:00Z,S2-1,2000,10,5,0,10,300
    """)
    s1, s2 = incidents(con)
    assert (s1["site_id"], s1["cells"]) == ("S1", "S1-1,S1-2")
    assert (s1["start_ts"], s1["end_ts"]) == ("2026-12-07T00:05:00Z", "2026-12-07T00:25:00Z")
    assert (s2["site_id"], s2["cells"]) == ("S2", "S2-1")


def test_planned_only_when_fully_inside_ist_window(run_pipeline):
    # Every window is 05:30-06:00 IST on 12-07 = 00:00-00:30 UTC.
    #   S1: down 00:05-00:20 UTC -> fully inside -> planned
    #   C1: down 00:15-00:30 UTC -> ends exactly at window end -> planned
    #   S2: down 00:20-00:35 UTC -> runs past the window -> unplanned
    #   B1: down 05:35-05:50 UTC -> inside only if the IST times were wrongly read as UTC -> unplanned
    con = run_pipeline(
        """
        1,2026-12-07T00:05:00Z,S1-1,1000,0,0,0,0,0
        2,2026-12-07T00:10:00Z,S1-1,1000,0,0,0,0,0
        3,2026-12-07T00:15:00Z,S1-1,1000,0,0,0,0,0
        4,2026-12-07T00:15:00Z,C1-1,1000,0,0,0,0,0
        5,2026-12-07T00:20:00Z,S1-1,1500,10,5,0,10,300
        6,2026-12-07T00:20:00Z,C1-1,1000,0,0,0,0,0
        7,2026-12-07T00:20:00Z,S2-1,1000,0,0,0,0,0
        8,2026-12-07T00:25:00Z,C1-1,1000,0,0,0,0,0
        9,2026-12-07T00:25:00Z,S2-1,1000,0,0,0,0,0
        10,2026-12-07T00:30:00Z,S2-1,1000,0,0,0,0,0
        11,2026-12-07T00:30:00Z,C1-1,1500,0.1,5,0,10,300
        12,2026-12-07T00:35:00Z,S2-1,1500,10,5,0,10,300
        13,2026-12-07T05:35:00Z,B1-1,1000,0,0,0,0,0
        14,2026-12-07T05:40:00Z,B1-1,1000,0,0,0,0,0
        15,2026-12-07T05:45:00Z,B1-1,1000,0,0,0,0,0
        16,2026-12-07T05:50:00Z,B1-1,1500,10,5,0,10,300
        """,
        maintenance_rows="""
        CHG-1,S1,Antenna swap,2026-12-07 05:30,2026-12-07 06:00
        CHG-2,S2,Antenna swap,2026-12-07 05:30,2026-12-07 06:00
        CHG-3,C1,Antenna swap,2026-12-07 05:30,2026-12-07 06:00
        CHG-4,B1,Antenna swap,2026-12-07 05:30,2026-12-07 06:00
        """,
    )
    by_site = {i["site_id"]: i for i in incidents(con)}
    assert (by_site["S1"]["planned"], by_site["S1"]["ticket"]) == (1, "CHG-1")
    assert (by_site["C1"]["planned"], by_site["C1"]["ticket"]) == (1, "CHG-3")
    assert (by_site["S2"]["planned"], by_site["S2"]["ticket"]) == (0, None)
    assert (by_site["B1"]["planned"], by_site["B1"]["ticket"]) == (0, None)


def test_decommissioned_cell_going_silent_is_not_an_incident(run_pipeline):
    # D1-1 is decommissioned at 00:10 UTC and stops sending; S2-1 keeps the stream moving.
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,D1-1,1000,10,5,0,10,300
        2,2026-12-07T00:00:00Z,S2-1,1000,10,5,0,10,300
        3,2026-12-07T00:05:00Z,D1-1,1500,10,5,0,10,300
        4,2026-12-07T00:05:00Z,S2-1,1500,10,5,0,10,300
        5,2026-12-07T00:10:00Z,S2-1,2000,10,5,0,10,300
        6,2026-12-07T00:15:00Z,S2-1,2500,10,5,0,10,300
        7,2026-12-07T00:20:00Z,S2-1,3000,10,5,0,10,300
    """)
    assert incidents(con) == []
    d1 = con.execute("SELECT ts, down FROM intervals WHERE cell_id = 'D1-1' ORDER BY ts").fetchall()
    assert [tuple(r) for r in d1] == [("2026-12-07T00:00:00Z", 0), ("2026-12-07T00:05:00Z", 0)]


def test_decommissioned_cell_down_rows_after_decommission_are_ignored(run_pipeline):
    # D1-1 is decommissioned at 00:10 UTC but still sends avail_sec=0 at 00:05, 00:10, 00:15.
    # That would be 3 downs in a row, but only 00:05 counts (before decommissioning): no incident.
    con = run_pipeline("""
        1,2026-12-07T00:00:00Z,D1-1,1000,10,5,0,10,300
        2,2026-12-07T00:05:00Z,D1-1,1000,0,0,0,0,0
        3,2026-12-07T00:10:00Z,D1-1,1000,0,0,0,0,0
        4,2026-12-07T00:15:00Z,D1-1,1000,0,0,0,0,0
    """)
    assert incidents(con) == []
