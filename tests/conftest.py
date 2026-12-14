"""Shared helpers: write tiny hand-made CSVs to a temp dir, run the pipeline, open the result.

Contract the pipeline must meet (written before the pipeline exists):

    pipeline.run.run(input_path, out_path, workers, cells_path, maintenance_path)

writes an sqlite file with at least:

    intervals(cell_id, ts, ingest_seq, volume_bytes, prb_util, rrc_conn, avail_sec, down)
        one row per (cell, interval) that had a reading; a missing reading has NO row.
        ts is the feed's string, e.g. '2026-12-07T00:05:00Z'. down is 0/1.
    incidents(site_id, cells, start_ts, end_ts, planned, ticket)
        cells = comma-separated sorted cell ids; start_ts = first down interval;
        end_ts = end of last down interval (last ts + 5 min, exclusive), both UTC;
        planned 0/1; ticket = maintenance ticket when planned, else NULL.
"""
import sqlite3
import textwrap

import pytest

KPI_HEADER = "ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec"
MAINT_HEADER = "ticket,site_id,activity,start_ist,end_ist"

# Small network: S1 and S2 are ALPHA, B1 is BRAVO, C1 is CHARLIE, D1-1 is decommissioned at 00:10 UTC.
CELLS = """\
cell_id,site_id,cluster,vendor,band_mhz,status,decommissioned_at
S1-1,S1,CL-01,ALPHA,700,active,
S1-2,S1,CL-01,ALPHA,1800,active,
S1-3,S1,CL-01,ALPHA,2300,active,
S2-1,S2,CL-01,ALPHA,700,active,
B1-1,B1,CL-02,BRAVO,700,active,
C1-1,C1,CL-03,CHARLIE,700,active,
D1-1,D1,CL-01,ALPHA,700,decommissioned,2026-12-07T00:10:00Z
"""


@pytest.fixture
def run_pipeline(tmp_path):
    """Return a function: (kpi_rows, maintenance_rows="", workers=1, late_rows=None) -> sqlite3.Connection.

    late_rows: if given, written to late.csv and applied with pipeline.backfill after the main run.
    """

    calls = []

    def _run(kpi_rows, maintenance_rows="", workers=1, late_rows=None):
        from pipeline.run import run  # imported here so collection works before the pipeline exists

        # Own folder per call: a test may run twice, and Windows can't delete an open sqlite file.
        calls.append(1)
        d = tmp_path / f"run{len(calls)}"
        d.mkdir()
        kpi = d / "kpi.csv"
        cells = d / "cells.csv"
        maint = d / "maintenance.csv"
        out = d / "results.sqlite"
        kpi.write_text(KPI_HEADER + "\n" + textwrap.dedent(kpi_rows).strip() + "\n")
        cells.write_text(CELLS)
        maint.write_text(MAINT_HEADER + "\n" + textwrap.dedent(maintenance_rows).strip() + "\n")

        run(str(kpi), str(out), workers=workers, cells_path=str(cells), maintenance_path=str(maint))

        if late_rows is not None:
            from pipeline.backfill import backfill
            late = d / "late.csv"
            late.write_text(KPI_HEADER + "\n" + textwrap.dedent(late_rows).strip() + "\n")
            backfill(str(late), str(out), cells_path=str(cells), maintenance_path=str(maint))

        con = sqlite3.connect(out)
        con.row_factory = sqlite3.Row
        return con

    return _run


def intervals(con, cell_id):
    """{ts: row} for one cell, in time order."""
    rows = con.execute(
        "SELECT * FROM intervals WHERE cell_id = ? ORDER BY ts", (cell_id,)
    ).fetchall()
    return {r["ts"]: r for r in rows}


def incidents(con):
    return con.execute("SELECT * FROM incidents ORDER BY site_id, start_ts").fetchall()
