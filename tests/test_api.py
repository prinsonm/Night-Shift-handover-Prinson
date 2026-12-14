"""Read-only API: FastAPI TestClient against a tiny baseline + backfilled db built by the real pipeline.

Scenario (slot 0 = 2026-12-07 00:00 UTC, 5 min per slot):
  S1-1  day 1 slots 0-7 with slot 4 missing (a late row fills it), day 2 slots 288-295 ok
  S1-2  day 1 slots 0-7, down at slots 2-4 -> incident, inside maintenance window CHG-1 -> planned
  S2-1  day 1 slots 0-7 with 3-5 missing; late rows fill them as down -> new unplanned incident
  B1-1  busy on day 1 slots 0-7, silent on day 2 slots 288-295 -> sleeping
  D1-1  slots 0-1, decommissioned at 00:10 (slot 2)
"""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import CELLS, KPI_HEADER, MAINT_HEADER

DAY1 = datetime(2026, 12, 7)
BASE = 10_000_000_000
MB = 1_000_000


def line(slot, cell, counter, rrc=5, avail=300):
    ts = DAY1 + timedelta(minutes=5 * slot)
    return (slot, cell, f"{ts:%Y-%m-%dT%H:%M:%SZ},{cell},{counter},10,{rrc},0,10,{avail}")


def main_feed():
    rows = []
    for s in range(8):
        if s != 4:
            rows.append(line(s, "S1-1", BASE + s * 100 * MB))
        rows.append(line(s, "S1-2", BASE, rrc=0, avail=0) if s in (2, 3, 4) else line(s, "S1-2", BASE))
        if s not in (3, 4, 5):
            rows.append(line(s, "S2-1", BASE + min(s, 2) * 100 * MB if s <= 2 else BASE + 600 * MB))
        rows.append(line(s, "B1-1", BASE + s * 500 * MB))
        if s < 2:
            rows.append(line(s, "D1-1", BASE + s * 100 * MB))
    for s in range(288, 296):
        rows.append(line(s, "S1-1", BASE + (s - 280) * 100 * MB))
        rows.append(line(s, "B1-1", BASE + 7 * 500 * MB, rrc=0))      # counter flat: no traffic
    rows.sort()                                                        # arrival order = time order here
    return [r[2] for r in rows]


LATE = [line(4, "S1-1", BASE + 400 * MB)[2]] + \
       [line(s, "S2-1", BASE + 200 * MB, rrc=0, avail=0)[2] for s in (3, 4, 5)]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    from pipeline.backfill import backfill
    from pipeline.run import run

    d = tmp_path_factory.mktemp("api")
    (d / "kpi.csv").write_text(KPI_HEADER + "\n" + "\n".join(
        f"{i},{l}" for i, l in enumerate(main_feed(), 1)) + "\n")
    (d / "late.csv").write_text(KPI_HEADER + "\n" + "\n".join(
        f"{1000 + i},{l}" for i, l in enumerate(LATE)) + "\n")
    (d / "cells.csv").write_text(CELLS)
    (d / "maintenance.csv").write_text(MAINT_HEADER + "\nCHG-1,S1,Antenna swap,2026-12-07 05:30,2026-12-07 06:00\n")

    run(str(d / "kpi.csv"), str(d / "baseline.sqlite"), workers=1, cells_path=str(d / "cells.csv"),
        maintenance_path=str(d / "maintenance.csv"), min_down=2)
    backfill(str(d / "late.csv"), str(d / "results.sqlite"), str(d / "cells.csv"),
             str(d / "maintenance.csv"), from_db=str(d / "baseline.sqlite"))

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("NS_DB", str(d / "results.sqlite"))
        mp.setenv("NS_BASELINE", str(d / "baseline.sqlite"))
        mp.setenv("NS_CELLS", str(d / "cells.csv"))
        mp.setenv("NS_MAINT", str(d / "maintenance.csv"))
        from api.main import app
        yield TestClient(app)


def test_summary(client):
    s = client.get("/api/summary").json()
    assert s["incidents"] == {"planned": 1, "unplanned": 1}
    assert s["sleeping_cells"] == 1
    assert s["cells"] == {"active": 6, "decommissioned": 1}
    assert s["pipeline"]["workers"] == "1"
    assert s["backfill"]["backfill_rows"] == "4"
    assert s["backfill"]["backfill_inserted"] == "4"
    assert s["before_after"]["unplanned_incidents"] == {"before": 0, "after": 1}
    assert s["before_after"]["traffic_gb"]["after"] == s["traffic_gb"]


def test_incidents(client):
    s1, s2 = client.get("/api/incidents").json()
    assert (s1["site_id"], s1["cells"], s1["planned"], s1["ticket"]) == ("S1", ["S1-2"], True, "CHG-1")
    assert (s1["start_ts"], s1["end_ts"], s1["duration_min"]) == ("2026-12-07T00:10:00Z", "2026-12-07T00:25:00Z", 15)
    assert s1["new_from_late_rows"] is False
    assert (s2["site_id"], s2["planned"], s2["ticket"]) == ("S2", False, None)
    assert (s2["start_ts"], s2["end_ts"]) == ("2026-12-07T00:15:00Z", "2026-12-07T00:30:00Z")
    assert s2["new_from_late_rows"] is True


def test_heatmap(client):
    h = client.get("/api/heatmap").json()
    assert (h["start_ts"], h["interval_sec"], h["slots"]) == ("2026-12-07T00:00:00Z", 300, 576)
    rows = dict(zip((c["cell_id"] for c in h["cells"]), h["states"]))
    assert len(rows) == 7 and all(len(s) == 576 for s in h["states"])
    assert rows["S1-1"][:9] == "000050002"          # slot 4 backfilled late, slot 8 missing
    assert rows["S1-1"][288:297] == "000000002"     # day 2 readings, then missing
    assert rows["S1-2"][:6] == "001110"             # down at slots 2-4
    assert rows["S2-1"][:8] == "00011100"           # backfilled down: shown as down
    assert rows["B1-1"][288:297] == "333333332"     # sleeping run
    assert rows["D1-1"][:3] == "004" and rows["D1-1"][-1] == "4"   # decommissioned from 00:10
    assert rows["S1-3"] == "2" * 576                # no readings at all
    assert h["maintenance"] == [{"site_id": "S1", "ticket": "CHG-1",
                                 "start_ts": "2026-12-07T00:00:00Z", "end_ts": "2026-12-07T00:30:00Z"}]


def test_sleeping(client):
    [run] = client.get("/api/sleeping").json()
    assert (run["cell_id"], run["slots"], run["day2_avg_bytes"]) == ("B1-1", 8, 0)
    assert (run["start_ts"], run["end_ts"]) == ("2026-12-08T00:00:00Z", "2026-12-08T00:40:00Z")


def test_cell(client):
    c = client.get("/api/cell/S1-1").json()
    assert c["cell"]["site_id"] == "S1"
    assert len(c["slots"]) == 288
    assert c["slots"][4]["time"] == "00:20"
    assert c["slots"][4]["day1"]["volume_bytes"] == 100 * MB     # the backfilled reading
    assert c["slots"][8]["day1"] is None                         # missing
    assert c["slots"][0]["day2"]["avail_sec"] == 300
    assert client.get("/api/cell/S1-2").json()["incidents"][0]["ticket"] == "CHG-1"
    assert client.get("/api/cell/B1-1").json()["sleeping"][0]["slots"] == 8


def test_unknown_cell_is_404(client):
    assert client.get("/api/cell/NOPE-1").status_code == 404


def test_cors_allows_the_console(client):
    r = client.get("/api/summary", headers={"Origin": "http://localhost:5173"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_api_is_read_only(client):
    assert client.post("/api/summary").status_code == 405
