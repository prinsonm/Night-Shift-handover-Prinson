<FILL: paste your receipt here exactly, nothing else on this line>

# Night shift handover

A streaming pipeline, detection rules and a web console for 48 hours of 5-minute counters from 480 mobile network cells. It finds what broke last night, how much traffic the network carried, and which cells look healthy but carry nothing.

## How to run

Requirements: Python 3.11+, Node 18+.

```bash
# 1. Python setup
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2. Put the three files from the assessment page into data/ (they are not committed)
#    data/kpi_5min.csv  data/cells.csv  data/maintenance.csv

# 3. Run the pipeline (streams the feed, builds intervals, incidents, sleeping cells)
python -m pipeline.run --input data/kpi_5min.csv --workers 4 --out out/results.sqlite

# 4. Print the seven answers
python answers.py

# 5. Start the API (port 8000)
uvicorn api.main:app --port 8000

# 6. Start the console (new terminal)
cd web
npm install
npm run dev
# open http://localhost:5173
```

Tests: `pytest`

## What I found wrong in the data dictionary

The dictionary says BRAVO sends `prb_util` as a ratio 0–1. The data shows CHARLIE sends the ratio and BRAVO sends a percentage: ALPHA min 0 / max 99.5, BRAVO min 0 / max 99.5, CHARLIE min 0 / max 0.995. The code follows the data: only CHARLIE is multiplied by 100.

Evidence: run `python profile.py`.

## Design

### Pipeline (streams the file, uses workers)
- **Reader:** one reader process reads `kpi_5min.csv` row by row with `csv.reader`, so the whole file is never loaded into memory.
- **Workers:** each row goes to worker `crc32(cell_id) % N`, so every reading for a cell lands on the same worker and per-cell state never crosses processes. Rows are sent in batches of about 2,000 to keep queue overhead low.
- **Per cell, each worker:**
  - **R1:** keeps one reading per interval, the one with the highest `ingest_seq`.
  - **R2:** holds intervals until they are more than 2 hours older than the newest row seen (the watermark), then finalises them. No valid late row can arrive after that point. Anything left is flushed at end of stream.
  - **R3:** traffic = this reading − the previous reading in time order. If the counter went down, the cell restarted, so traffic = this reading. The first reading counts as 0.
  - **R4:** an interval is down only when `avail_sec == 0`. A missing row is recorded as missing, never as down.
  - **R7:** PRB is normalised to 0–100 by multiplying CHARLIE (the only ratio vendor) by 100. Empty values are left out of averages.
- **Output:** results go to `out/results.sqlite`, in tables `intervals`, `incidents`, `sleeping` and `meta`.

### Incidents (R5, R6)
- **R5:** an incident is 2 or more consecutive down intervals for one cell. A missing row inside a down run breaks the run: missing is not down (R4), so the intervals either side are not consecutive downs.
- **Site merge:** incidents on cells of the same site that overlap in time are merged into one site incident.
- **R6:** maintenance windows are given in IST and converted to UTC (−5:30). An incident is planned only if it falls fully inside an approved window for its site. Everything else is unplanned.
- **Decommissioned cells:** silence after `decommissioned_at` is expected and is never treated as a fault.

### Sleeping cells (my method)
A cell is a suspect when, on day 2 (interval 288 onward):
- it is fully available (`avail_sec = 300`),
- it carries almost no traffic (≤ 100,000 bytes per interval) and has no connected users (`rrc_conn` ≤ 0),
- for at least 6 consecutive intervals (30 min),
- while the same time of day on day 1 carried meaningful traffic (average ≥ 100 MB per interval).

Excluded: decommissioned cells, down or missing intervals (either one breaks a run), and cells that are quiet at that hour on both days (quiet every day is a pattern, not a sleeping cell).

The thresholds were chosen from the data:
- **~0 traffic:** on day 2, fully available intervals are either exactly 0 bytes (6,336) or at least 0.92 MB. There is nothing in between, and volume 0 always comes with `rrc_conn` 0.
- **Day-1 traffic:** zero runs alone don't separate anything, because day 1 has as many as day 2 (101 vs 110 cells with a run of 6 or more). Day-1 traffic at the same time of day does. Every day-2 zero run outside the 6 suspects had at most 4.3 MB per interval on day 1. The suspects had 438–870 MB, and never a zero. The 100 MB cut sits in that gap, so small changes to it don't change the result.
- **Run length:** the suspects' runs last 30–47 intervals, so the 6-interval minimum is not sensitive either.

All values are in `pipeline/config.py`. `score` = day-1 average × run length, an estimate of the GB the cell should have carried.

Evidence (table `sleeping`, one row per run, times UTC on 2026-12-08):

| Cell | Run | Intervals | Day-1 avg (MB/interval) | Day-2 avg (MB/interval) | Score (GB not carried) |
|---|---|--:|--:|--:|--:|
| MH1366-2 | 04:25–08:20 | 47 | 870.4 | 0 | 40.91 |
| MH9925-2 | 06:55–09:35 | 32 | 814.7 | 0 | 26.07 |
| MH8493-1 | 08:15–11:20 | 37 | 654.1 | 0 | 24.20 |
| MH9261-1 | 06:55–09:25 | 30 | 598.3 | 0 | 17.95 |
| MH4398-3 | 08:40–11:15 | 31 | 458.2 | 0 | 14.20 |
| MH2998-3 | 08:45–11:20 | 31 | 438.8 | 0 | 13.60 |
| MH9925-2 | 06:20–06:50 | 6 | 777.3 | 0 | 4.66 |

MH9925-2 has two runs because one interval at 06:50 breaks it. MH8493-1 also has a missing row at 11:20, which cuts it off. The 4 silent intervals after that are below the 6-interval minimum, so they are not listed.

Evidence in the console: a day-1 vs day-2 traffic chart for each suspect.

Suspects found: 6, namely MH1366-2, MH2998-3, MH4398-3, MH8493-1, MH9261-1, MH9925-2.

### Console
A React page with no login, served from the FastAPI JSON endpoints:
- **Summary:** total traffic, planned and unplanned incidents, sleeping suspects.
- **Incidents table:** site, cells, start and end (UTC), duration, planned or unplanned, ticket.
- **Map of all cells over time:** a 480 × 576 canvas heatmap (ok / down / missing / sleeping / decommissioned) with hover details.
- **Sleeping suspects:** each one with its evidence chart.

## Performance

Measured on <FILL: your laptop CPU / cores>, full file (278,569 rows):

| Workers | Time (s) | Rows / second |
|--------:|---------:|--------------:|
| 1       | <FILL>   | <FILL>        |
| 4       | <FILL>   | <FILL>        |

<FILL: one honest line on why 4 workers is or is not much faster, e.g. "the reader process and CSV parsing are the bottleneck at this file size, so extra workers help less than 4×".>

## Change request

<FILL: what was asked, what I changed (files), and how I tested it.>

## What I cut / would do next

- <FILL: e.g. "No real live socket feed; the file is replayed as a stream.">
- <FILL: e.g. "Sleeping-cell thresholds are fixed, not learned per cell.">
- <FILL: e.g. "Console polls once at load; no live refresh.">
- <FILL: anything you skipped because of time>

## Project layout

```
pipeline/   streaming reader, workers, per-cell state, SQLite writer
detect/     incidents (R5, R6) and sleeping cells
api/        FastAPI read-only endpoints
web/        React + Vite console
tests/      pytest with small hand-made CSVs
profile.py  data checks used to find the dictionary error
answers.py  prints the seven answers
```

Data files are not committed, as the brief asks.
