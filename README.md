DGP1.eyJ2IjoxLCJyIjoiMjMyMTAyIiwibiI6IlByaW5zb24gQWxiZXJ0IE1vcm8iLCJzIjoxNzk3MjI3MTQyMjYxLCJhIjp7ImExIjoiMjczMDMwIiwiYTIiOiI3MTI3My4yMSIsImEzIjoiMTYiLCJhNCI6IjQyLjE0IiwiYTYiOiI3MTI4MC40NyIsImE3IjoiMTIiLCJhNSI6Ik1IMTM2Ni0yLE1IMjk5OC0zLE1INDM5OC0zLE1IODQ5My0xLE1IOTI2MS0xLE1IOTkyNS0yIn0sInQiOnsiYTEiOls0NTg1NTQ3LDQ1ODU1NDddLCJhMiI6WzQ1OTg0NzUsNDU5ODQ3NV0sImEzIjpbNTAyMjczMSw1MDIzMDAwXSwiYTQiOls1MDI2MzUyLDY1MzYyNjBdLCJhNiI6WzYxODk3NDcsNjE4OTc0N10sImE3IjpbNjM0OTYxMyw2MzQ5ODcxXSwiYTUiOls2MzYzNzc5LDYzNjM3NzldfSwiY3IiOjUzOTM3ODEsImciOjY1NDQ3ODJ9.rw80aj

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

# 2. Put the four files from the assessment page into data/ (they are not committed)
#    data/kpi_5min.csv  data/cells.csv  data/maintenance.csv  data/kpi_late.csv

# 3. Baseline: stream the feed with the original rules (incident = 2+ down intervals)
python -m pipeline.run --input data/kpi_5min.csv --workers 4 --min-down 2 --out out/baseline.sqlite

# 4. Change request: apply the late rows to a copy of the baseline (no feed re-read; incident = 3+)
python -m pipeline.backfill --late data/kpi_late.csv --from out/baseline.sqlite --db out/results.sqlite

# 5. Print the seven answers (A1-A5 from the baseline, A6-A7 after the change) and a before/after table
python answers.py

# 6. Start the API (port 8000)
uvicorn api.main:app --port 8000

# 7. Start the console (new terminal); Vite proxies /api to the API on port 8000
cd web
npm install && npm run dev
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
- **Output:** results go to sqlite (`out/baseline.sqlite`, then `out/results.sqlite` after the change request), in tables `intervals` (including the raw `dl_bytes_total` counter), `incidents`, `sleeping` and `meta`.

### Incidents (R5, R6)
- **R5:** an incident is 3 or more consecutive down intervals for one cell (the change request raised it from 2; A3 uses 2, A7 uses 3, both set in `pipeline/config.py`). A missing row inside a down run breaks the run: missing is not down (R4), so the intervals either side are not consecutive downs.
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

Measured on an Intel Core i5-8265U laptop (4 cores, 8 threads, Windows 11, Python 3.12), full file (278,569 rows). The runs alternated 1, 4, 1, 4, 1, 4 workers, and the table shows the median of 3. The time covers ingest only, from the first row read to the last interval written; incident and sleeping detection add about 4 s and are not included.

| Workers | Time (s) | Rows / second |
|--------:|---------:|--------------:|
| 1       | 4.01     | 69,423        |
| 4       | 2.57     | 108,445       |

4 workers is about 1.6× faster, not 4×. A single reader parses every CSV row and copies it to a worker over a queue, and a single process writes to sqlite. Those serial steps set the limit, not the per-cell work (single runs ranged 3.86–4.94 s and 2.20–2.92 s).

## Change request

**Asked:**
1. A collector was offline and later sent what it held, in `data/kpi_late.csv`. These rows are more than 2 hours late, and R1 still applies.
2. An incident now needs 3 down intervals in a row, not 2.

Then answer A6 and A7 without re-reading the whole feed.

**What the late file holds** (92 rows, 29 cells, every `ingest_seq` higher than the main feed's):
- 69 rows fill gaps and 23 replace stored readings. None is ignored.
- **MH5212-1/2/3, 2026-12-08 06:45–07:45 UTC (39 rows).** A whole-site outage (07:00–07:35, `avail_sec = 0`), followed by a counter restart at 07:35. Before the backfill, this was a 70-minute gap. The outage was invisible, and the 07:50 readings were taken as restarts, giving 2.2–2.97 GB spikes. With the rows in place, the volumes are normal (for example MH5212-2 at 07:50 is 0.65 GB) and the outage is a new unplanned incident.
- **MH5263-1/2/3, 2026-12-07 21:40–22:25 (30 rows).** Normal low traffic that fills a gap. The gap's traffic had been lumped into the 22:30 reading.
- **23 cells at 2026-12-08 23:55.** Corrected readings for the last interval.

**What I changed:**
- **The raw counter is now stored.** `intervals` keeps `dl_bytes_total`, so R3 can be recomputed without the feed. The database didn't store it before, so I rebuilt the baseline from the full feed **once** with the main pipeline. That was the only full re-read.
- **`pipeline/backfill.py`** streams the late file row by row, with no 2-hour limit.
  - **R1:** a late row is inserted if its slot is missing. It replaces the stored reading only if its `ingest_seq` is higher, and is otherwise ignored.
  - **Per-row cleaning** reuses `parse()` from `pipeline/worker.py` (R4 down, R7 PRB).
  - **R3:** volumes are recomputed in time order, from the stored counters, **only for the 29 affected cells**.
  - **Detection:** incidents and sleeping cells are then rebuilt from the `intervals` table.
  - `--from out/baseline.sqlite` copies the baseline first, so the "before" database stays as it was.
- **`pipeline/config.py`:** `MIN_DOWN_INTERVALS = 3`, plus `ORIGINAL_MIN_DOWN_INTERVALS = 2` for the baseline (`pipeline.run --min-down 2`).
- **`answers.py`** takes A1–A5 from the baseline, A6–A7 from the database after the change, and prints a before/after table.

**Results:**

| | Before (baseline) | After the change | Why |
|---|--:|--:|---|
| Clean readings | 273,030 | 273,099 | +69 filled gaps |
| Total traffic, GB (A2 → **A6**) | 71,273.21 | **71,280.47** | gaps filled, MH5212 false restarts removed, 23:55 readings corrected |
| Unplanned incidents (A3 → **A7**) | 16 | **12** | see below |
| Mean PRB, % | 42.14 | 42.14 | |
| Sleeping cells | 6 | same 6 | no late row touches them |

How unplanned incidents went from 16 to 12:
- **The rule change alone** removes 5 two-interval incidents: MH7299, MH7696, MH7390, MH6239 and MH4982. That leaves 11.
- **The late rows** add 1: MH5212, 07:00–07:35 on 2026-12-08, all three cells. That makes 12.

**Backfill speed:** 92 rows in 0.39 s, about 240 rows/s. That number is not comparable with the main pipeline's rows/s. Most of the time goes on re-reading and updating about 16k stored readings of the 29 affected cells, not on the 92 late rows. Rebuilding detection takes another 3.7 s.

**How I tested:**
- **`tests/test_backfill.py`:**
  - A late row that fills a gap changes the next reading's volume.
  - A late row with a higher seq replaces the stored reading, and the following volume is recomputed.
  - A late row with a lower seq is ignored.
  - Other cells are untouched.
  - A filled gap joins two 2-interval down runs into one incident.
  - A late CHARLIE PRB value is multiplied by 100.
- **`tests/test_incidents.py`:** updated for the 3-interval rule. 2 in a row is no longer an incident, 3 is, and the original rule still gives the baseline result.
- **Independent check:** I deduplicated both CSVs directly, with no pipeline code, and recomputed R3. It gives the same 273,099 readings and 71,280.47 GB.

## What I cut / would do next

- **No live socket feed.** The CSV is replayed as a stream, read row by row in arrival order. A real collector would feed the same reader from a socket or a queue.
- **Fixed sleeping-cell thresholds.** The values in `pipeline/config.py` (≤ 100 KB, rrc 0, ≥ 6 intervals, day-1 ≥ 100 MB) were picked from this data's clear gap, not learned per cell or per hour. With more history, I would compare each cell against its own baseline for that time of day over several days.
- **One full rebuild for the change request.** Adding the raw `dl_bytes_total` column meant re-running the main pipeline once. Late rows after that never need the feed. Storing the counter from the start would have avoided it.
- **The UI is one page.** No routing, filters or live refresh: the console loads once. The cell-level view exists only as the sleeping-cell evidence chart, although `/api/cell/{id}` can serve any cell.
- **Large Recharts bundle.** The production JS is about 575 kB (166 kB gzipped), mostly Recharts. It's fine for a local console; code-splitting the chart would trim it.

## Project layout

```
pipeline/   streaming reader, workers, per-cell state, SQLite writer
detect/     incidents (R5, R6) and sleeping cells
api/        FastAPI read-only endpoints
web/        React + Vite console
tests/      pytest with small hand-made CSVs
profile.py  data checks used to find the dictionary error
answers.py  prints the seven answers (A1-A5 baseline, A6-A7 after the change request)
```

Data files are not committed, as the brief asks.
