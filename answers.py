"""Print the assessment answers. Each answer is one SQL query, shown with it.

    python answers.py [--before out/baseline.sqlite] [--after out/results.sqlite]

A1-A5 come from the baseline (main feed, original rules). A6-A7 come from the db after the
change request (late rows backfilled, incidents need 3 down intervals).
"""
import argparse
import sqlite3

from pipeline.config import GB_BYTES

# A1: intervals has one row per (cell, interval) after R1, so counting rows = clean readings.
CLEAN = "SELECT COUNT(*) FROM intervals"
# A2/A6: volume_bytes is the R3 delta per reading; sum all cells, all 48 h. 1 GB = 1e9 bytes.
TRAFFIC = f"SELECT ROUND(SUM(volume_bytes) / {GB_BYTES}.0, 2) FROM intervals"
# A3/A7: incidents are already R4 (down = avail 0), R5 (consecutive, site-merged), R6 (planned flag).
UNPLANNED = "SELECT COUNT(*) FROM incidents WHERE planned = 0"
# A4: prb_util is already normalised to 0-100 (R7); AVG skips NULLs, i.e. empty values.
PRB = "SELECT ROUND(AVG(prb_util), 2) FROM intervals"
# A5: sleeping-cell suspects, one row per cell.
SLEEPING = "SELECT DISTINCT cell_id FROM sleeping ORDER BY cell_id"


def values(path):
    con = sqlite3.connect(path)
    one = lambda sql: con.execute(sql).fetchone()[0]
    v = {"clean": one(CLEAN), "traffic": one(TRAFFIC), "unplanned": one(UNPLANNED), "prb": one(PRB),
         "sleeping": ",".join(r[0] for r in con.execute(SLEEPING)) or "(none)"}
    con.close()
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", default="out/baseline.sqlite", help="db for A1-A5")
    ap.add_argument("--after", default="out/results.sqlite", help="db for A6-A7 (after the change request)")
    a = ap.parse_args()
    b, af = values(a.before), values(a.after)

    print(f"A1-A5 from {a.before}, A6-A7 from {a.after}\n")
    print(f"A1 Clean readings:                       {b['clean']:,}")
    print(f"     SQL: {CLEAN}")
    print(f"A2 Total traffic:                        {b['traffic']:,.2f} GB")
    print(f"     SQL: {TRAFFIC}")
    print(f"A3 Unplanned incidents:                  {b['unplanned']}")
    print(f"     SQL: {UNPLANNED}")
    print(f"A4 Mean PRB:                             {b['prb']:.2f} %")
    print(f"     SQL: {PRB}")
    print(f"A5 Sleeping cells:                       {b['sleeping']}")
    print(f"     SQL: {SLEEPING}")
    print(f"A6 Total traffic after the change:       {af['traffic']:,.2f} GB")
    print(f"     SQL: {TRAFFIC}   (on {a.after})")
    print(f"A7 Unplanned incidents after the change: {af['unplanned']}")
    print(f"     SQL: {UNPLANNED}   (on {a.after})")

    print("\nBefore / after the change request (same SQL on both dbs):")
    rows = [("clean readings", f"{b['clean']:,}", f"{af['clean']:,}"),
            ("total traffic GB", f"{b['traffic']:,.2f}", f"{af['traffic']:,.2f}"),
            ("unplanned incidents", str(b["unplanned"]), str(af["unplanned"])),
            ("mean PRB %", f"{b['prb']:.2f}", f"{af['prb']:.2f}"),
            ("sleeping cells", b["sleeping"], af["sleeping"])]
    for name, before, after in rows:
        print(f"  {name:20s} {before:>18s} -> {after:<18s} {'CHANGED' if before != after else ''}")


if __name__ == "__main__":
    main()
