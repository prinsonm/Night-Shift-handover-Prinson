"""Entry point: the main process is the reader. It streams the CSV and routes rows to workers.

    python -m pipeline.run --input data/kpi_5min.csv --workers 4
"""
import argparse
import csv
import multiprocessing as mp
import os
import sqlite3
import time
import zlib

from detect.incidents import build_incidents
from detect.sleeping import build_sleeping
from pipeline.config import MIN_DOWN_INTERVALS, ORIGINAL_MIN_DOWN_INTERVALS
from pipeline.worker import run_worker
from pipeline.writer import create_schema, run_writer

BATCH = 2000      # rows per queue message: fewer, bigger messages are much cheaper than one per row


def load_vendors(cells_path):
    """{cell_id: vendor}. cells.csv is a small reference table, so loading it is fine."""
    with open(cells_path, newline="") as f:
        return {r["cell_id"]: r["vendor"] for r in csv.DictReader(f)}


def run(input_path, out_path, workers=4, cells_path="data/cells.csv",
        maintenance_path="data/maintenance.csv", min_down=MIN_DOWN_INTERVALS):
    if os.path.exists(out_path):
        os.remove(out_path)          # every run starts from an empty results file
    create_schema(out_path)
    vendors = load_vendors(cells_path)

    in_qs = [mp.Queue() for _ in range(workers)]   # one input queue per worker
    out_q = mp.Queue()                             # all workers -> the single writer
    procs = [mp.Process(target=run_worker, args=(q, out_q, vendors)) for q in in_qs]
    writer = mp.Process(target=run_writer, args=(out_q, out_path, workers))
    for p in procs + [writer]:
        p.start()

    t0 = time.perf_counter()
    rows = 0
    batches = [[] for _ in range(workers)]
    with open(input_path, newline="") as f:
        reader = csv.reader(f)
        next(reader)                               # skip the header
        for row in reader:                         # one row at a time: the file is never fully in memory
            rows += 1
            # crc32 is the same in every process; built-in hash() of a str is salted per process.
            w = zlib.crc32(row[2].encode()) % workers
            batches[w].append(row)
            if len(batches[w]) >= BATCH:
                in_qs[w].put(batches[w])
                batches[w] = []
    for w in range(workers):
        if batches[w]:
            in_qs[w].put(batches[w])               # leftovers
        in_qs[w].put(None)                         # end of stream for this worker
    for p in procs:
        p.join()
    writer.join()                                  # all intervals are in sqlite now
    ingest_s = time.perf_counter() - t0

    t1 = time.perf_counter()
    n_incidents = build_incidents(out_path, maintenance_path, cells_path, min_down)
    n_sleeping = build_sleeping(out_path, cells_path)
    detect_s = time.perf_counter() - t1

    meta = {"rows": rows, "workers": workers, "ingest_seconds": round(ingest_s, 3),
            "rows_per_sec": round(rows / ingest_s), "detect_seconds": round(detect_s, 3),
            "min_down_intervals": min_down, "incidents": n_incidents, "sleeping_cells": n_sleeping}
    con = sqlite3.connect(out_path)
    con.executemany("INSERT INTO meta VALUES (?, ?)", [(k, str(v)) for k, v in meta.items()])
    con.commit()
    con.close()

    print(f"{rows:,} rows, {workers} workers: ingest {ingest_s:.2f} s ({rows / ingest_s:,.0f} rows/s), "
          f"detection {detect_s:.2f} s, {n_incidents} incidents, {n_sleeping} sleeping cells")
    return meta


def main():
    ap = argparse.ArgumentParser(description="Stream kpi_5min.csv into out/results.sqlite")
    ap.add_argument("--input", default="data/kpi_5min.csv")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default="out/results.sqlite")
    ap.add_argument("--cells", default="data/cells.csv")
    ap.add_argument("--maintenance", default="data/maintenance.csv")
    ap.add_argument("--min-down", type=int, default=MIN_DOWN_INTERVALS,
                    help=f"R5 run length (default {MIN_DOWN_INTERVALS}; the baseline used "
                         f"{ORIGINAL_MIN_DOWN_INTERVALS})")
    a = ap.parse_args()
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    run(a.input, a.out, a.workers, a.cells, a.maintenance, a.min_down)


if __name__ == "__main__":     # required on Windows: spawned workers re-import this module
    main()
