"""The only process that writes intervals to sqlite (sqlite allows one writer at a time)."""
import sqlite3

SCHEMA = """
CREATE TABLE intervals (
    cell_id TEXT, ts TEXT, ingest_seq INTEGER, volume_bytes INTEGER, prb_util REAL,
    rrc_conn INTEGER, drop_calls INTEGER, call_attempts INTEGER, avail_sec INTEGER, down INTEGER,
    dl_bytes_total INTEGER,   -- raw counter, kept so R3 can be recomputed without the feed
    PRIMARY KEY (cell_id, ts)
);
CREATE TABLE incidents (
    site_id TEXT, cells TEXT, start_ts TEXT, end_ts TEXT, planned INTEGER, ticket TEXT
);
CREATE TABLE sleeping (
    cell_id TEXT, site_id TEXT, start_ts TEXT, end_ts TEXT, slots INTEGER,
    day1_avg_bytes INTEGER, day2_avg_bytes INTEGER, score REAL
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""


def create_schema(path):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.close()


def run_writer(out_q, path, n_workers):
    """Insert batches of finished intervals until every worker has sent its final count.

    A list is a batch of interval rows; an int is a worker's late_dropped count and means it is done.
    """
    con = sqlite3.connect(path)
    finished = 0
    late_dropped = 0
    while finished < n_workers:
        batch = out_q.get()
        if isinstance(batch, int):  # one worker is done
            finished += 1
            late_dropped += batch
            continue
        con.executemany("INSERT INTO intervals VALUES (?,?,?,?,?,?,?,?,?,?,?)", batch)
    con.execute("INSERT INTO meta VALUES ('late_dropped', ?)", (str(late_dropped),))
    con.commit()
    con.close()
