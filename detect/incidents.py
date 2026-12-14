"""Incidents from the finished intervals table: R5 (runs + site merge) and R6 (planned vs unplanned)."""
import csv
import sqlite3
from datetime import datetime, timedelta, timezone

from pipeline.worker import to_epoch

STEP = 300                                         # one interval = 5 minutes
IST = timezone(timedelta(hours=5, minutes=30))     # maintenance times are India time


def fmt(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_decommissioned(cells_path):
    """{cell_id: epoch of decommissioned_at}. Intervals at or after it are ignored."""
    with open(cells_path, newline="") as f:
        return {r["cell_id"]: to_epoch(r["decommissioned_at"])
                for r in csv.DictReader(f) if r["decommissioned_at"]}


def load_windows(maintenance_path):
    """{site_id: [(start_utc, end_utc, ticket)]}. IST wall-clock times converted to UTC epochs."""
    windows = {}
    with open(maintenance_path, newline="") as f:
        for r in csv.DictReader(f):
            start = datetime.fromisoformat(r["start_ist"]).replace(tzinfo=IST).timestamp()
            end = datetime.fromisoformat(r["end_ist"]).replace(tzinfo=IST).timestamp()
            windows.setdefault(r["site_id"], []).append((start, end, r["ticket"]))
    return windows


def cell_runs(con, decommissioned):
    """R5 per cell: runs of 2+ consecutive down intervals -> [(site, cell, start, end)]."""
    runs = []
    cell, run_start, last_down = None, None, None

    def close():
        # A run of n downs spans n * 5 min; 2+ downs means end - start >= 2 intervals.
        if run_start is not None and last_down - run_start >= STEP:
            runs.append((cell.rsplit("-", 1)[0], cell, run_start, last_down + STEP))

    for c, ts_str, down in con.execute("SELECT cell_id, ts, down FROM intervals ORDER BY cell_id, ts"):
        ts = to_epoch(ts_str)
        if c != cell:                                   # new cell: close the previous one's run
            close()
            cell, run_start, last_down = c, None, None
        if c in decommissioned and ts >= decommissioned[c]:
            continue                                    # after decommissioning: not a fault
        if down and last_down is not None and ts == last_down + STEP:
            last_down = ts                              # run continues
        elif down:
            close()                                     # a gap (missing row) or a fresh start
            run_start = last_down = ts
        else:
            close()                                     # an up interval ends the run
            run_start = last_down = None
    close()
    return runs


def merge_by_site(runs):
    """R5: incidents on the same site that overlap in time become one. -> [(site, cells, start, end)]."""
    merged = []
    by_site = {}
    for site, cell, start, end in runs:
        by_site.setdefault(site, []).append((start, end, cell))
    for site, items in sorted(by_site.items()):
        items.sort()                                    # by start time
        cur_start, cur_end, cur_cells = items[0][0], items[0][1], {items[0][2]}
        for start, end, cell in items[1:]:
            if start < cur_end:                         # real overlap: extend the current incident
                cur_end = max(cur_end, end)
                cur_cells.add(cell)
            else:                                       # no overlap: close it, start a new one
                merged.append((site, cur_cells, cur_start, cur_end))
                cur_start, cur_end, cur_cells = start, end, {cell}
        merged.append((site, cur_cells, cur_start, cur_end))
    return merged


def planned_ticket(site, start, end, windows):
    """R6: the ticket of a window that fully contains [start, end), else None."""
    for w_start, w_end, ticket in windows.get(site, []):
        if w_start <= start and end <= w_end:
            return ticket
    return None


def build_incidents(db_path, maintenance_path, cells_path):
    con = sqlite3.connect(db_path)
    windows = load_windows(maintenance_path)
    rows = []
    for site, cells, start, end in merge_by_site(cell_runs(con, load_decommissioned(cells_path))):
        ticket = planned_ticket(site, start, end, windows)
        rows.append((site, ",".join(sorted(cells)), fmt(start), fmt(end), 1 if ticket else 0, ticket))
    con.executemany("INSERT INTO incidents VALUES (?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    return len(rows)
