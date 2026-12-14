"""Rule constants in one place. Pipeline, detection and answers all read from here."""
from datetime import timedelta, timezone

INTERVAL_SEC = 300                               # one reading every 5 minutes
LATE_LIMIT_SEC = 2 * 60 * 60                     # R2: a row arrives at most 2 h (24 intervals) late
MIN_DOWN_INTERVALS = 3                           # R5: 3+ consecutive down intervals (change request; was 2)
ORIGINAL_MIN_DOWN_INTERVALS = 2                  # R5 as first specified, used to rebuild the baseline
IST = timezone(timedelta(hours=5, minutes=30))   # R6: maintenance times are India time (UTC+05:30)
PRB_RATIO_VENDORS = {"CHARLIE"}                  # R7: vendors sending 0-1 (data finding, not the dictionary)
GB_BYTES = 1_000_000_000                         # R3 / A2: 1 GB = 1,000,000,000 bytes

# Feed layout
FEED_START = "2026-12-07T00:00:00Z"              # slot 0
SLOTS_PER_DAY = 288                              # 24 h of 5-minute intervals; day 2 starts at slot 288
FULL_AVAIL_SEC = 300                             # a fully available interval

# Sleeping cells (thresholds picked from the data, see README)
SLEEP_MAX_BYTES = 100_000                        # "~0" traffic: real zeros are exactly 0, smallest real reading 0.92 MB
SLEEP_MAX_RRC = 0                                # "~0" users: volume 0 always comes with rrc_conn 0
SLEEP_MIN_SLOTS = 6                              # 30 min; the suspects run 30-47 slots
SLEEP_DAY1_MIN_AVG_BYTES = 100_000_000           # 100 MB/interval: quiet-both-days runs <= 4.3 MB, suspects >= 438 MB
