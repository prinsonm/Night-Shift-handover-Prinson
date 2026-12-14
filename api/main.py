"""Read-only JSON API over the pipeline results.

    uvicorn api.main:app --port 8000

Data: out/results.sqlite (after the change request) and out/baseline.sqlite (before), both opened
read-only. Paths can be overridden with env vars NS_DB, NS_BASELINE, NS_CELLS, NS_MAINT (used by tests).
"""
import csv
import os
import sqlite3
from functools import lru_cache

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from detect.incidents import fmt, load_windows
from pipeline.config import FEED_START, GB_BYTES, INTERVAL_SEC, SLOTS_PER_DAY
from pipeline.worker import to_epoch

TOTAL_SLOTS = 2 * SLOTS_PER_DAY                     # 576
OK, DOWN, MISSING, SLEEPING, DECOM, LATE = "012345"  # heatmap state codes
LEGEND = {OK: "ok", DOWN: "down", MISSING: "missing", SLEEPING: "sleeping",
          DECOM: "decommissioned", LATE: "backfilled-late"}

app = FastAPI(title="Night shift handover", description="Read-only results API")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["GET"], allow_headers=["*"])


# ---------- data access ----------

def paths():
    """Read at request time so tests can point the API at their own files."""
    return {"db": os.environ.get("NS_DB", "out/results.sqlite"),
            "baseline": os.environ.get("NS_BASELINE", "out/baseline.sqlite"),
            "cells": os.environ.get("NS_CELLS", "data/cells.csv"),
            "maint": os.environ.get("NS_MAINT", "data/maintenance.csv")}


def connect(path):
    """Open a results db read-only (mode=ro: the API can never change it)."""
    if not os.path.exists(path):
        raise HTTPException(503, f"{path} not found: run the pipeline and backfill first")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def load_cells(path):
    with open(path, newline="") as f:
        return {r["cell_id"]: r for r in csv.DictReader(f)}


def slot_of(ts):
    return (to_epoch(ts) - to_epoch(FEED_START)) // INTERVAL_SEC


def incident_key(r):
    return (r["site_id"], r["start_ts"], r["end_ts"])


# ---------- endpoints ----------

@app.get("/api/summary")
def summary():
    p = paths()
    con = connect(p["db"])
    traffic = con.execute(f"SELECT ROUND(SUM(volume_bytes) / {GB_BYTES}.0, 2) FROM intervals").fetchone()[0]
    planned, unplanned = con.execute(
        "SELECT COALESCE(SUM(planned), 0), COALESCE(SUM(1 - planned), 0) FROM incidents").fetchone()
    sleeping = con.execute("SELECT COUNT(DISTINCT cell_id) FROM sleeping").fetchone()[0]
    meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
    con.close()

    cells = load_cells(p["cells"]).values()
    decommissioned = sum(1 for c in cells if c["status"] == "decommissioned")

    before = None
    if os.path.exists(p["baseline"]):
        b = connect(p["baseline"])
        before = {"traffic_gb": b.execute(f"SELECT ROUND(SUM(volume_bytes) / {GB_BYTES}.0, 2) "
                                          "FROM intervals").fetchone()[0],
                  "unplanned_incidents": b.execute(
                      "SELECT COUNT(*) FROM incidents WHERE planned = 0").fetchone()[0]}
        b.close()

    return {
        "traffic_gb": traffic,
        "incidents": {"planned": planned, "unplanned": unplanned},
        "sleeping_cells": sleeping,
        "cells": {"active": len(cells) - decommissioned, "decommissioned": decommissioned},
        "pipeline": {k: meta.get(k) for k in ("rows", "workers", "rows_per_sec", "ingest_seconds",
                                               "detect_seconds", "late_dropped")},
        "backfill": {k: v for k, v in meta.items() if k.startswith("backfill_")},
        "before_after": None if before is None else {
            "traffic_gb": {"before": before["traffic_gb"], "after": traffic},
            "unplanned_incidents": {"before": before["unplanned_incidents"], "after": unplanned}},
    }


@app.get("/api/incidents")
def incidents():
    p = paths()
    con = connect(p["db"])
    rows = con.execute("SELECT * FROM incidents ORDER BY start_ts, site_id").fetchall()
    con.close()
    baseline = set()
    if os.path.exists(p["baseline"]):
        b = connect(p["baseline"])
        baseline = {incident_key(r) for r in b.execute("SELECT * FROM incidents")}
        b.close()
    return [{"site_id": r["site_id"], "cells": r["cells"].split(","),
             "start_ts": r["start_ts"], "end_ts": r["end_ts"],
             "duration_min": (to_epoch(r["end_ts"]) - to_epoch(r["start_ts"])) // 60,
             "planned": bool(r["planned"]), "ticket": r["ticket"],
             # same site/start/end not in the baseline -> it only exists because of the late rows
             "new_from_late_rows": bool(baseline) and incident_key(r) not in baseline}
            for r in rows]


@lru_cache(maxsize=4)
def build_heatmap(db, baseline, cells_path, maint_path, _db_mtime):
    """cells x 576 state strings. Cached until the db file changes (_db_mtime is part of the key)."""
    cells = load_cells(cells_path)
    order = sorted(cells, key=lambda c: (cells[c]["cluster"], cells[c]["site_id"], c))
    states = {c: bytearray(MISSING * TOTAL_SLOTS, "ascii") for c in order}   # no row = missing

    con = connect(db)
    late_sql = "0"
    if os.path.exists(baseline):
        con.execute("ATTACH ? AS base", (f"file:{baseline}?mode=ro",))
        # a row is "backfilled-late" if the baseline had no row there, or had an older reading
        late_sql = "(b.ingest_seq IS NULL OR b.ingest_seq <> a.ingest_seq)"
    query = (f"SELECT a.cell_id, a.ts, a.down, {late_sql} AS late FROM intervals a "
             + ("LEFT JOIN base.intervals b USING (cell_id, ts)" if late_sql != "0" else ""))
    for cell, ts, down, late in con.execute(query):
        s = slot_of(ts)
        if cell in states and 0 <= s < TOTAL_SLOTS:
            # down wins over late: a backfilled outage should still show as an outage
            states[cell][s] = ord(DOWN if down else LATE if late else OK)
    for cell, start, end in con.execute("SELECT cell_id, start_ts, end_ts FROM sleeping"):
        for s in range(slot_of(start), slot_of(end)):
            if cell in states and states[cell][s] == ord(OK):
                states[cell][s] = ord(SLEEPING)
    con.close()

    for c in order:                                   # silence after decommissioning is expected
        if cells[c]["decommissioned_at"]:
            first = -(-(to_epoch(cells[c]["decommissioned_at"]) - to_epoch(FEED_START)) // INTERVAL_SEC)
            for s in range(max(first, 0), TOTAL_SLOTS):
                states[c][s] = ord(DECOM)

    windows = [{"site_id": site, "ticket": t, "start_ts": fmt(start), "end_ts": fmt(end)}
               for site, ws in sorted(load_windows(maint_path).items()) for start, end, t in ws]
    return {
        "cells": [{k: cells[c][k] for k in ("cell_id", "site_id", "vendor", "cluster")} for c in order],
        "start_ts": FEED_START, "interval_sec": INTERVAL_SEC, "slots": TOTAL_SLOTS,
        "legend": LEGEND,
        "states": [states[c].decode() for c in order],
        "maintenance": windows,
    }


@app.get("/api/heatmap")
def heatmap():
    p = paths()
    if not os.path.exists(p["db"]):
        raise HTTPException(503, f"{p['db']} not found: run the pipeline and backfill first")
    return build_heatmap(p["db"], p["baseline"], p["cells"], p["maint"], os.path.getmtime(p["db"]))


@app.get("/api/sleeping")
def sleeping():
    con = connect(paths()["db"])
    rows = [dict(r) for r in con.execute("SELECT * FROM sleeping ORDER BY score DESC")]
    con.close()
    return rows


@app.get("/api/cell/{cell_id}")
def cell(cell_id: str):
    p = paths()
    cells = load_cells(p["cells"])
    if cell_id not in cells:
        raise HTTPException(404, f"unknown cell {cell_id}")
    con = connect(p["db"])
    by_slot = {slot_of(r["ts"]): r for r in con.execute(
        "SELECT ts, volume_bytes, prb_util, rrc_conn, avail_sec, down FROM intervals WHERE cell_id = ?",
        (cell_id,))}
    incs = [dict(r) for r in con.execute("SELECT * FROM incidents ORDER BY start_ts")
            if cell_id in r["cells"].split(",")]
    runs = [dict(r) for r in con.execute(
        "SELECT * FROM sleeping WHERE cell_id = ? ORDER BY start_ts", (cell_id,))]
    con.close()

    def reading(slot):
        r = by_slot.get(slot)
        if r is None:
            return None                               # missing reading
        out = {k: r[k] for k in ("volume_bytes", "rrc_conn", "avail_sec", "down")}
        # CHARLIE x100 leaves float noise (51.519999...): round for display only, stored value unchanged
        out["prb_util"] = None if r["prb_util"] is None else round(r["prb_util"], 2)
        return out

    slots = []
    for s in range(SLOTS_PER_DAY):                    # time of day; day 2 is the same slot + 288
        minutes = s * INTERVAL_SEC // 60
        slots.append({"time": f"{minutes // 60:02d}:{minutes % 60:02d}",
                      "day1": reading(s), "day2": reading(s + SLOTS_PER_DAY)})
    return {"cell": {k: v or None for k, v in cells[cell_id].items()},
            "slots": slots, "incidents": incs, "sleeping": runs}
