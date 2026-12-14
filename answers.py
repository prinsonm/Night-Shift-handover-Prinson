"""Print the assessment answers from out/results.sqlite. Each answer is one SQL query, shown with it.

    python answers.py [path/to/results.sqlite]
"""
import sqlite3
import sys

from pipeline.config import GB_BYTES

DB = sys.argv[1] if len(sys.argv) > 1 else "out/results.sqlite"

# A1: intervals has one row per (cell, interval) after R1, so counting rows = clean readings.
A1 = "SELECT COUNT(*) FROM intervals"

# A2: volume_bytes is the R3 delta per reading; sum all cells, all 48 h. 1 GB = 1e9 bytes.
A2 = f"SELECT ROUND(SUM(volume_bytes) / {GB_BYTES}.0, 2) FROM intervals"

# A3: incidents are already R4 (down = avail 0), R5 (2+ consecutive, site-merged), R6 (planned flag).
A3 = "SELECT COUNT(*) FROM incidents WHERE planned = 0"

# A4: prb_util is already normalised to 0-100 (R7); AVG skips NULLs, i.e. empty values.
A4 = "SELECT ROUND(AVG(prb_util), 2) FROM intervals"

# A5: sleeping-cell suspects, one row per cell.
A5 = "SELECT DISTINCT cell_id FROM sleeping ORDER BY cell_id"


def main():
    con = sqlite3.connect(DB)
    one = lambda sql: con.execute(sql).fetchone()[0]

    print(f"A1 Clean readings:      {one(A1):,}")
    print(f"     SQL: {A1}")
    print(f"A2 Total traffic:       {one(A2):,.2f} GB")
    print(f"     SQL: {A2}")
    print(f"A3 Unplanned incidents: {one(A3)}")
    print(f"     SQL: {A3}")
    print(f"A4 Mean PRB:            {one(A4):.2f} %")
    print(f"     SQL: {A4}")

    has_sleeping = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sleeping'").fetchone()
    if has_sleeping:
        cells = [r[0] for r in con.execute(A5)]
        print(f"A5 Sleeping cells:      {','.join(cells) if cells else '(none)'}")
    else:
        print("A5 Sleeping cells:      not computed yet (no 'sleeping' table)")
    print(f"     SQL: {A5}")


if __name__ == "__main__":
    main()
