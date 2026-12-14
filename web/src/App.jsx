import { Activity, AlertTriangle, CalendarCheck, Database, Grid3x3, Moon, RadioTower, ServerCrash } from "lucide-react";
import { useApi, fmtGb, fmtInt } from "./api.js";
import { Panel, Skeleton } from "./ui.jsx";
import Heatmap, { Legend } from "./Heatmap.jsx";
import Incidents from "./Incidents.jsx";
import Sleeping from "./Sleeping.jsx";

export default function App() {
  const summary = useApi("/api/summary");
  const heatmap = useApi("/api/heatmap");
  const incidents = useApi("/api/incidents");
  const sleeping = useApi("/api/sleeping");
  const down = summary.error && !summary.loading;

  return (
    <div className="mx-auto max-w-[1400px] px-6 py-8">
      <Header summary={summary.data} failed={down} />
      {down ? (
        <ApiDown error={summary.error} />
      ) : (
        <div className="mt-8 flex flex-col gap-6">
          <Kpis summary={summary.data} />

          <Panel title="Network map · 480 cells × 576 intervals" icon={Grid3x3} right={<Legend />}>
            {heatmap.data ? <Heatmap data={heatmap.data} /> : <Skeleton className="h-[628px]" />}
          </Panel>

          <Panel title="Incidents" icon={AlertTriangle}>
            {incidents.data ? <Incidents data={incidents.data} /> : <Skeleton className="h-72" />}
          </Panel>

          <Panel title="Sleeping-cell suspects" icon={Moon}>
            {sleeping.data ? <Sleeping data={sleeping.data} /> : <Skeleton className="h-96" />}
          </Panel>

          <footer className="pb-4 text-center text-xs text-gray-600">
            Read-only console · data from out/results.sqlite (after the change request) · times in UTC
          </footer>
        </div>
      )}
    </div>
  );
}

function Header({ summary, failed }) {
  const p = summary?.pipeline;
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="flex items-center gap-3">
        <div className="grid h-11 w-11 place-items-center rounded-xl border border-line bg-panel">
          <RadioTower size={22} className="text-accent" />
        </div>
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">Night Shift Handover</h1>
          <p className="text-sm text-gray-400">Feed 07–09 Dec 2026 UTC</p>
        </div>
      </div>
      {p ? (
        <span className="inline-flex items-center gap-2 rounded-full border border-accent/40 bg-accent/10 px-3.5 py-1.5 font-mono text-xs text-accent">
          <Activity size={13} />
          {p.workers} workers · {fmtInt(p.rows_per_sec)} rows/s
        </span>
      ) : (
        !failed && <Skeleton className="h-7 w-52 rounded-full" />
      )}
    </header>
  );
}

function Kpi({ label, value, icon: Icon, tone = "text-white", sub }) {
  return (
    <div className="rounded-xl border border-line bg-panel p-5">
      <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-gray-500">
        {label}
        <Icon size={15} className="text-gray-600" />
      </div>
      <div className={`mt-3 font-mono text-3xl font-medium ${tone}`}>{value}</div>
      {sub && <div className="mt-2 font-mono text-xs text-gray-500">{sub}</div>}
    </div>
  );
}

function Kpis({ summary: s }) {
  if (!s)
    return (
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {Array.from({ length: 5 }, (_, i) => (
          <Skeleton key={i} className="h-[122px]" />
        ))}
      </div>
    );
  const ba = s.before_after;
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
      <Kpi
        label="Total traffic"
        icon={Database}
        value={<>{fmtGb(s.traffic_gb)}<span className="ml-1 text-base text-gray-500">GB</span></>}
        sub={ba && <>before CR {fmtGb(ba.traffic_gb.before)} → {fmtGb(ba.traffic_gb.after)}</>}
      />
      <Kpi
        label="Unplanned incidents"
        icon={AlertTriangle}
        tone="text-down"
        value={s.incidents.unplanned}
        sub={ba && <>before CR {ba.unplanned_incidents.before} → {ba.unplanned_incidents.after}</>}
      />
      <Kpi label="Planned incidents" icon={CalendarCheck} tone="text-ok" value={s.incidents.planned} sub="inside maintenance windows" />
      <Kpi label="Sleeping cells" icon={Moon} tone="text-sleeping" value={s.sleeping_cells} sub="available, carrying nothing" />
      <Kpi
        label="Cells"
        icon={RadioTower}
        value={<>{s.cells.active}<span className="mx-1.5 text-gray-600">/</span><span className="text-gray-400">{s.cells.decommissioned}</span></>}
        sub="active / decommissioned"
      />
    </div>
  );
}

function ApiDown({ error }) {
  return (
    <div className="mt-10 rounded-xl border border-down/40 bg-down/5 p-8 text-center">
      <ServerCrash size={36} className="mx-auto text-down" />
      <h2 className="mt-4 text-lg font-semibold text-white">The API is not reachable</h2>
      <p className="mt-2 text-sm text-gray-400">
        {String(error.message)} — start it with{" "}
        <code className="rounded bg-bg px-1.5 py-0.5 font-mono text-accent">uvicorn api.main:app --port 8000</code>{" "}
        and reload.
      </p>
    </div>
  );
}
