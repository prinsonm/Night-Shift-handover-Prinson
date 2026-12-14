"""One-off data profile of kpi_5min.csv. Stdlib only; streams the file row by row.

Usage: python profile.py [data_dir]
"""
import csv
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timedelta

DATA = sys.argv[1] if len(sys.argv) > 1 else "data"
IST = timedelta(hours=5, minutes=30)
LATE_LIMIT = timedelta(hours=2)

_ts_cache = {}


def parse_ts(s):
    """Parse an ISO UTC timestamp; only ~576 distinct values, so cache them."""
    d = _ts_cache.get(s)
    if d is None:
        d = datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
        _ts_cache[s] = d
    return d


# --- reference tables (small, fine to load) ---
with open(f"{DATA}/cells.csv", newline="") as f:
    cells = {r["cell_id"]: r for r in csv.DictReader(f)}
with open(f"{DATA}/maintenance.csv", newline="") as f:
    maint = list(csv.DictReader(f))
maint_sites = {m["site_id"] for m in maint}
decom = {
    c: parse_ts(r["decommissioned_at"])
    for c, r in cells.items()
    if r["status"] == "decommissioned" and r["decommissioned_at"]
}

# --- streaming accumulators ---
prb_by_vendor = defaultdict(list)    # floats only, not rows (needed for an exact median)
empty_prb = 0
prev_seq = None
seq_decreases = seq_equal = 0
avail_min = avail_max = None
avail_out_of_range = 0
max_ts_seen = None
max_late = timedelta(0)
late_rows = 0
worst_late_example = None
seen = set()
dupes = 0
rows_after_decom = defaultdict(int)
down_ts_by_site = defaultdict(list)  # only for sites that have a maintenance window
unknown_cells = set()
n = 0

with open(f"{DATA}/kpi_5min.csv", newline="") as f:
    reader = csv.reader(f)
    header = next(reader)
    col = {name: i for i, name in enumerate(header)}
    for row in reader:
        n += 1
        cell = row[col["cell_id"]]
        ts = parse_ts(row[col["ts"]])

        # 2. ingest_seq order
        seq = int(row[col["ingest_seq"]])
        if prev_seq is not None:
            if seq < prev_seq:
                seq_decreases += 1
            elif seq == prev_seq:
                seq_equal += 1
        prev_seq = seq

        # 1 + 8. prb_util per vendor, empties
        prb = row[col["prb_util"]]
        if prb == "":
            empty_prb += 1
        else:
            vendor = cells[cell]["vendor"] if cell in cells else "UNKNOWN"
            if cell not in cells:
                unknown_cells.add(cell)
            prb_by_vendor[vendor].append(float(prb))

        # 3. avail_sec range
        avail_s = row[col["avail_sec"]]
        avail = float(avail_s) if avail_s != "" else None
        if avail is not None:
            avail_min = avail if avail_min is None else min(avail_min, avail)
            avail_max = avail if avail_max is None else max(avail_max, avail)
            if not 0 <= avail <= 300:
                avail_out_of_range += 1

        # 4. lateness = newest ts seen so far (in arrival order) minus this row's ts
        if max_ts_seen is None or ts > max_ts_seen:
            max_ts_seen = ts
        late = max_ts_seen - ts
        if late > max_late:
            max_late = late
            worst_late_example = (seq, cell, row[col["ts"]], max_ts_seen.isoformat())
        if late > LATE_LIMIT:
            late_rows += 1

        # 5. duplicates
        key = (cell, ts)
        if key in seen:
            dupes += 1
        else:
            seen.add(key)

        # 6. decommissioned cells sending after decommissioned_at
        if cell in decom and ts >= decom[cell]:
            rows_after_decom[cell] += 1

        # 7. down rows on maintenance sites
        site = cell.rsplit("-", 1)[0]
        if avail == 0 and site in maint_sites:
            down_ts_by_site[site].append(ts)

# --- report ---
print(f"rows read: {n:,}")
if unknown_cells:
    print(f"cells in feed but not in cells.csv: {len(unknown_cells)}")

print("\n1. prb_util per vendor (non-empty values)")
for v in sorted(prb_by_vendor):
    vals = prb_by_vendor[v]
    print(f"   {v:8s} n={len(vals):7,}  min={min(vals):.4f}  "
          f"median={statistics.median(vals):.4f}  max={max(vals):.4f}")

print("\n2. ingest_seq down the file")
print(f"   decreases: {seq_decreases:,}   repeats: {seq_equal:,}   "
      f"-> {'always increases' if seq_decreases == seq_equal == 0 else 'NOT strictly increasing'}")

print("\n3. avail_sec")
print(f"   min={avail_min}  max={avail_max}  outside 0-300: {avail_out_of_range:,}")

print("\n4. lateness (max ts seen so far - row ts)")
print(f"   max lateness: {max_late}  rows later than 2h: {late_rows:,}")
if worst_late_example:
    print(f"   worst: seq={worst_late_example[0]} cell={worst_late_example[1]} "
          f"ts={worst_late_example[2]} arrived after ts={worst_late_example[3]}")

print(f"\n5. duplicate (cell_id, ts) rows: {dupes:,}")

print(f"\n6. decommissioned cells: {len(decom)}")
for c, at in sorted(decom.items()):
    print(f"   {c}  decommissioned_at={at.isoformat()}  rows at/after: {rows_after_decom.get(c, 0)}")

print("\n7. maintenance windows vs avail_sec=0 rows on the site")
print("   (counts are down rows inside the window under each reading of the times)")
for m in maint:
    s = datetime.fromisoformat(m["start_ist"])
    e = datetime.fromisoformat(m["end_ist"])
    downs = sorted(set(down_ts_by_site.get(m["site_id"], [])))
    in_ist = sum(1 for t in downs if s - IST <= t < e - IST)
    in_utc = sum(1 for t in downs if s <= t < e)
    span = f"{downs[0]:%m-%d %H:%M}..{downs[-1]:%m-%d %H:%M}" if downs else "-"
    print(f"   {m['ticket']} {m['site_id']} IST-as-UTC {s - IST:%m-%d %H:%M}-{e - IST:%H:%M} "
          f"| down intervals={len(downs):3d} span(UTC)={span} "
          f"| inside if IST: {in_ist:3d}  inside if UTC: {in_utc:3d}")

print(f"\n8. empty prb_util values: {empty_prb:,}")
