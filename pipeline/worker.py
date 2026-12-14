"""A worker owns the cells routed to it. It dedups, buffers, and finalises readings in time order."""
from datetime import datetime

from pipeline.config import LATE_LIMIT_SEC, PRB_RATIO_VENDORS

# Column positions in kpi_5min.csv
SEQ, TS, CELL, BYTES, PRB, RRC, DROPS, ATTEMPTS, AVAIL = range(9)

_epoch_cache = {}


def to_epoch(ts):
    """'2026-12-07T00:05:00Z' -> seconds since 1970. Only ~576 distinct strings, so cache them."""
    e = _epoch_cache.get(ts)
    if e is None:
        e = int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp())
        _epoch_cache[ts] = e
    return e


def r3_volume(prev, counter):
    """R3: traffic of this reading, given the previous counter in TIME order (None = first reading)."""
    if prev is None:
        return 0                         # first reading = 0
    if counter >= prev:
        return counter - prev            # normal delta
    return counter                       # counter went down -> cell restarted


def parse(row, vendors):
    """Raw CSV row -> (cell, ts, seq, counter, prb, rrc, drops, attempts, avail, down). Shared with backfill."""
    cell = row[CELL]
    prb = float(row[PRB]) if row[PRB] != "" else None    # R7: empty stays empty
    if prb is not None and vendors.get(cell) in PRB_RATIO_VENDORS:
        prb *= 100                       # R7: ratio vendors -> percentage
    avail = int(float(row[AVAIL]))
    return (cell, row[TS], int(row[SEQ]), int(row[BYTES]), prb, int(row[RRC]),
            int(row[DROPS]), int(row[ATTEMPTS]), avail,
            1 if avail == 0 else 0)      # R4: down only when avail_sec == 0


def interval_row(parsed, volume):
    """Order of the intervals table: volume_bytes in 4th place, raw counter last."""
    cell, ts, seq, counter, prb, rrc, drops, attempts, avail, down = parsed
    return (cell, ts, seq, volume, prb, rrc, drops, attempts, avail, down, counter)


def run_worker(in_q, out_q, vendors):
    pending = {}         # {ts_epoch: {cell_id: row}}: readings not final yet
    last_counter = {}    # {cell_id: previous dl_bytes_total in TIME order} for R3
    max_ts = 0           # newest interval this worker has seen
    finalised_upto = 0   # every ts below this has been written out
    late_dropped = 0

    def finalise(row):
        parsed = parse(row, vendors)
        cell, counter = parsed[0], parsed[3]
        volume = r3_volume(last_counter.get(cell), counter)
        last_counter[cell] = counter
        return interval_row(parsed, volume)

    def flush(below):
        """Finalise every pending slot with ts < below, oldest first (= time order per cell)."""
        out = []
        for ts in sorted(t for t in pending if t < below):
            for row in pending.pop(ts).values():
                out.append(finalise(row))
        if out:
            out_q.put(out)

    while True:
        batch = in_q.get()
        if batch is None:                # end of stream
            break
        for row in batch:
            ts = to_epoch(row[TS])
            if ts < finalised_upto:      # R2: more than 2 h late, its slot is already written
                late_dropped += 1
                continue
            slot = pending.setdefault(ts, {})
            old = slot.get(row[CELL])
            if old is None or int(row[SEQ]) > int(old[SEQ]):
                slot[row[CELL]] = row    # R1: highest ingest_seq wins
            max_ts = max(max_ts, ts)
        # Watermark: nothing older than max_ts - 2 h can still arrive. Strict '<' because
        # a row exactly 2 h late is allowed. Our own max_ts is never ahead of the global
        # one, so this never finalises too early.
        watermark = max_ts - LATE_LIMIT_SEC
        if watermark > finalised_upto:
            flush(watermark)
            finalised_upto = watermark

    flush(float("inf"))                  # end of stream: finalise everything left
    out_q.put(late_dropped)              # an int (not a list) tells the writer this worker is done
