"""Sleeping cells: fully available on day 2 but carrying nothing, at a time when day 1 was busy."""
import sqlite3
from itertools import groupby

from detect.incidents import fmt, load_decommissioned
from pipeline.config import (FEED_START, FULL_AVAIL_SEC, GB_BYTES, INTERVAL_SEC, SLEEP_DAY1_MIN_AVG_BYTES,
                             SLEEP_MAX_BYTES, SLEEP_MAX_RRC, SLEEP_MIN_SLOTS, SLOTS_PER_DAY)
from pipeline.worker import to_epoch

DAY = SLOTS_PER_DAY * INTERVAL_SEC                 # 86,400 s
DAY2_START = to_epoch(FEED_START) + DAY            # slot 288
DAY2_SLOTS = [DAY2_START + i * INTERVAL_SEC for i in range(SLOTS_PER_DAY)]


def is_candidate(reading):
    """Day-2 slot that looks asleep: a reading exists, fully available, ~0 traffic and ~0 users.
    A missing row (None) or a down row is not a candidate, so it breaks the run."""
    if reading is None:
        return False
    volume, rrc, avail = reading
    return avail == FULL_AVAIL_SEC and volume <= SLEEP_MAX_BYTES and rrc <= SLEEP_MAX_RRC


def candidate_runs(readings):
    """[(first_epoch, last_epoch)] of consecutive candidate day-2 slots for one cell."""
    runs, start, prev = [], None, None
    for ts in DAY2_SLOTS:
        if is_candidate(readings.get(ts)):
            if start is None:
                start = ts
            prev = ts
        elif start is not None:
            runs.append((start, prev))
            start = None
    if start is not None:
        runs.append((start, prev))
    return runs


def suspects_for_cell(cell, readings):
    """Rows for the sleeping table, one per run that passes all the tests."""
    rows = []
    for start, end in candidate_runs(readings):
        slots = (end - start) // INTERVAL_SEC + 1
        if slots < SLEEP_MIN_SLOTS:
            continue                                  # too short
        run = range(start, end + 1, INTERVAL_SEC)
        # Day 1 at the same time of day: only readings that exist and were not down.
        day1 = [readings[t - DAY][0] for t in run if t - DAY in readings and readings[t - DAY][2] > 0]
        if not day1:
            continue                                  # nothing to compare with
        day1_avg = sum(day1) / len(day1)
        if day1_avg < SLEEP_DAY1_MIN_AVG_BYTES:
            continue                                  # quiet at this hour on both days: normal, not asleep
        day2_avg = sum(readings[t][0] for t in run) / slots
        score = round(day1_avg * slots / GB_BYTES, 2)  # estimated GB not carried
        rows.append((cell, cell.rsplit("-", 1)[0], fmt(start), fmt(end + INTERVAL_SEC), slots,
                     round(day1_avg), round(day2_avg), score))
    return rows


def build_sleeping(db_path, cells_path):
    con = sqlite3.connect(db_path)
    con.execute("DELETE FROM sleeping")               # safe to re-run, e.g. after a backfill
    decommissioned = load_decommissioned(cells_path)
    query = "SELECT cell_id, ts, volume_bytes, rrc_conn, avail_sec FROM intervals ORDER BY cell_id, ts"
    rows = []
    for cell, group in groupby(con.execute(query), key=lambda r: r[0]):   # one cell at a time
        if cell in decommissioned:
            continue                                  # decommissioned cells are never suspects
        readings = {to_epoch(ts): (v, r, a) for _, ts, v, r, a in group}
        rows.extend(suspects_for_cell(cell, readings))
    con.executemany("INSERT INTO sleeping VALUES (?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    return len({r[0] for r in rows})                  # number of distinct suspect cells
