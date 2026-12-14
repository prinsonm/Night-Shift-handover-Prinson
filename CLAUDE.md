# Night shift handover — DigiPlus IT campus assessment (3 hours)

## The task
A mobile network has 480 cells (sensors). Each sends one row every 5 minutes.
`data/kpi_5min.csv` holds 48 h of rows (~278,569 rows, ~18 MB) **in arrival order**. Rows can be late or duplicated.
Find: what broke last night (incidents), how much traffic the network carried, and which cells look healthy but carry nothing (sleeping cells).

Build three things:
1. **Pipeline** — read `kpi_5min.csv` row by row as a live feed. Do NOT load the whole file into memory (no `pd.read_csv` on it). Use more than one worker. Measure rows/sec with 1 and 4 workers.
2. **Detection** — incidents by rules R1–R7. Sleeping cells by our own method: available, but no traffic when there normally is. A few are planted on day 2.
3. **Console** — a web page showing incidents, a map of all cells over time (cells × intervals heatmap), and sleeping-cell suspects with evidence. No login screen.

## Files (in data/, gitignored, never commit)
- `kpi_5min.csv`: ingest_seq, ts, cell_id, dl_bytes_total, prb_util, rrc_conn, drop_calls, call_attempts, avail_sec
- `cells.csv`: cell_id, site_id, cluster, vendor, band_mhz, status, decommissioned_at
- `maintenance.csv`: ticket, site_id, activity, start_ist, end_ist (11 approved windows)

Feed covers 2026-12-07 00:00 UTC to 2026-12-09 00:00 UTC. 576 intervals; day 2 starts at interval 288.
`cell_id` = site id + "-" + sector, e.g. MH4471-2 is cell 2 of site MH4471. A site has 3 cells.

## Data dictionary as given (ONE LINE IS WRONG; the data wins; record the finding in README)
- ingest_seq: arrival order, increases down the file
- ts: start of the 5-minute interval, UTC
- dl_bytes_total: running downlink byte counter (R3)
- prb_util: ALPHA and CHARLIE send a percentage; BRAVO sends a ratio 0–1
- avail_sec: seconds available in the interval, 0–300
- cells.status / decommissioned_at: a decommissioned cell stops sending at this UTC time. Not a fault.
- maintenance: approved does not mean the work happened. start_ist/end_ist are India time (UTC+05:30).

## Rules
- R1 Duplicates: one reading per (cell, interval); highest ingest_seq wins.
- R2 Late rows: a row arrives at most 2 hours (24 intervals) after its interval.
- R3 Traffic: volume = this reading − the cell's previous reading in TIME order (not arrival order). If lower, the cell restarted: volume = this reading. First reading = 0. 1 GB = 1,000,000,000 bytes.
- R4 Down: only when avail_sec == 0. A missing row is NOT down.
- R5 Incident: 2+ consecutive down intervals for a cell. Overlapping incidents on the same site count as one.
- R6 Planned: an incident fully inside a maintenance window for its site. All others are unplanned.
- R7 PRB is 0–100. Normalise ratio vendors ×100. Leave empty values out of the average.

## Architecture
- `pipeline/` Python 3.11, stdlib only (csv, multiprocessing, sqlite3, zlib).
  - Reader process streams the CSV with `csv.reader`, routes each row to worker `zlib.crc32(cell_id) % N`
    (NOT built-in hash(), which is salted per process), sending batches of ~2000 rows over multiprocessing.Queue.
  - Each worker owns its cells: dedup by max ingest_seq; buffer slots until watermark (max ts seen − 2 h) passes,
    then finalise them in time order (R3 deltas, down flags, PRB normalisation). Flush everything at end of stream.
  - Results go to `out/results.sqlite`: tables `intervals`, `incidents`, `sleeping`, `meta` (rows/sec, workers).
  - `if __name__ == "__main__":` guard (Windows uses spawn).
  - CLI: `python -m pipeline.run --input data/kpi_5min.csv --workers 4`
- `detect/` incidents (R4–R6 with IST→UTC conversion of maintenance windows, site-level merging) and sleeping cells.
- `answers.py` prints the seven answers from the sqlite results.
- `api/` FastAPI + uvicorn, read-only JSON endpoints: /api/summary, /api/incidents, /api/heatmap, /api/sleeping, /api/cell/{id}.
- `web/` React + Vite. Heatmap drawn on <canvas> (480 × 576 = 276k squares, so no DOM squares). Recharts for evidence lines.
- `tests/` pytest on tiny hand-made CSVs: duplicate, late row, counter restart, missing row, single down, planned vs unplanned, decommissioned.

## Sleeping-cell method (starting point)
Candidate interval on day 2: avail_sec == 300 and traffic ≈ 0 (and rrc_conn ≈ 0) while the same time-of-day on day 1 carried
meaningful traffic for that cell. Flag runs of ≥ 6 consecutive such intervals (30 min). Exclude cells quiet at that hour on both days,
decommissioned cells, and intervals that are down or missing. Evidence = day-1 vs day-2 traffic curve and the run start/end.

## Working rules
- Small steps; show diffs; I must be able to explain every line (10-minute live code review after).
- Commit at least every 30 minutes.
- README.md line 1 = receipt. Also: how to run, what was wrong in the dictionary, what was cut, rows/sec with 1 and 4 workers.
