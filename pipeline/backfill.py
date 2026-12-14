"""Apply rows that arrived more than 2 h late to an existing results db, without re-reading the main feed.

    python -m pipeline.backfill --late data/kpi_late.csv --from out/baseline.sqlite --db out/results.sqlite

1. Stream the late file; R1 against what is stored: insert if missing, replace only if ingest_seq is higher.
   R2's 2-hour limit does not apply here: these rows were held back on purpose.
2. Recompute R3 volumes only for the cells that received late rows, from the stored raw counters.
3. Rebuild incidents and sleeping cells from the intervals table (current rules in config.py).
"""
import argparse
import csv
import shutil
import sqlite3
import time

from detect.incidents import build_incidents
from detect.sleeping import build_sleeping
from pipeline.run import load_vendors
from pipeline.worker import interval_row, parse, r3_volume

BATCH = 2000


def apply_rows(con, rows, vendors, counts, touched):
    """R1 for one batch of raw late rows."""
    for row in rows:
        parsed = parse(row, vendors)
        cell, ts, seq = parsed[0], parsed[1], parsed[2]
        stored = con.execute("SELECT ingest_seq FROM intervals WHERE cell_id = ? AND ts = ?",
                             (cell, ts)).fetchone()
        if stored is not None and seq <= stored[0]:
            counts["ignored"] += 1                     # R1: the stored reading is newer
            continue
        counts["replaced" if stored else "inserted"] += 1
        # volume 0 for now; recompute_volumes sets the real R3 value for this cell afterwards
        con.execute("INSERT OR REPLACE INTO intervals VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    interval_row(parsed, 0))
        touched.add(cell)


def recompute_volumes(con, cells):
    """R3 again, in time order, for each affected cell only."""
    for cell in sorted(cells):
        prev, updates = None, []
        for ts, counter in con.execute(
                "SELECT ts, dl_bytes_total FROM intervals WHERE cell_id = ? ORDER BY ts", (cell,)):
            updates.append((r3_volume(prev, counter), cell, ts))
            prev = counter
        con.executemany("UPDATE intervals SET volume_bytes = ? WHERE cell_id = ? AND ts = ?", updates)


def backfill(late_path, db_path, cells_path="data/cells.csv", maintenance_path="data/maintenance.csv",
             from_db=None):
    if from_db:
        shutil.copyfile(from_db, db_path)              # keep the "before" db untouched
    vendors = load_vendors(cells_path)
    con = sqlite3.connect(db_path)
    counts = {"inserted": 0, "replaced": 0, "ignored": 0}
    touched = set()

    t0 = time.perf_counter()
    rows = 0
    with open(late_path, newline="") as f:
        reader = csv.reader(f)
        next(reader)                                   # header
        batch = []
        for row in reader:                             # streamed row by row
            rows += 1
            batch.append(row)
            if len(batch) >= BATCH:
                apply_rows(con, batch, vendors, counts, touched)
                batch = []
        apply_rows(con, batch, vendors, counts, touched)
    recompute_volumes(con, touched)
    con.commit()
    backfill_s = time.perf_counter() - t0

    t1 = time.perf_counter()
    con.close()
    n_incidents = build_incidents(db_path, maintenance_path, cells_path)   # config's MIN_DOWN_INTERVALS
    n_sleeping = build_sleeping(db_path, cells_path)
    detect_s = time.perf_counter() - t1

    meta = {"backfill_rows": rows, "backfill_inserted": counts["inserted"],
            "backfill_replaced": counts["replaced"], "backfill_ignored": counts["ignored"],
            "backfill_cells": len(touched), "backfill_seconds": round(backfill_s, 4),
            "backfill_rows_per_sec": round(rows / backfill_s) if backfill_s else 0,
            "backfill_detect_seconds": round(detect_s, 3),
            "incidents": n_incidents, "sleeping_cells": n_sleeping}
    con = sqlite3.connect(db_path)
    con.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", [(k, str(v)) for k, v in meta.items()])
    con.commit()
    con.close()

    print(f"backfill: {rows} late rows ({counts['inserted']} inserted, {counts['replaced']} replaced, "
          f"{counts['ignored']} ignored) on {len(touched)} cells in {backfill_s:.3f} s "
          f"({meta['backfill_rows_per_sec']:,} rows/s); detection rebuilt in {detect_s:.2f} s: "
          f"{n_incidents} incidents, {n_sleeping} sleeping cells")
    return meta


def main():
    ap = argparse.ArgumentParser(description="Apply late rows to an existing results db")
    ap.add_argument("--late", default="data/kpi_late.csv")
    ap.add_argument("--db", default="out/results.sqlite")
    ap.add_argument("--from", dest="from_db", default=None,
                    help="copy this db to --db first (e.g. out/baseline.sqlite), so the original stays as is")
    ap.add_argument("--cells", default="data/cells.csv")
    ap.add_argument("--maintenance", default="data/maintenance.csv")
    a = ap.parse_args()
    backfill(a.late, a.db, a.cells, a.maintenance, a.from_db)


if __name__ == "__main__":
    main()
