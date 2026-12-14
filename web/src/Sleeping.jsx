import { useState } from "react";
import { Moon } from "lucide-react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceArea,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useApi, fmtGb } from "./api.js";
import { Skeleton } from "./ui.jsx";

const hhmm = (ts) => ts.slice(11, 16);
/** End of a run is exclusive: the last silent slot starts 5 min earlier. */
const lastSlot = (ts) => new Date(Date.parse(ts) - 300000).toISOString().slice(11, 16);

export default function Sleeping({ data }) {
  const [selected, setSelected] = useState(data[0] ?? null);
  const maxScore = Math.max(...data.map((r) => r.score), 1);

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,380px)_1fr]">
      <div className="flex flex-col gap-2.5">
        {data.map((r) => {
          const active = selected && selected.cell_id === r.cell_id && selected.start_ts === r.start_ts;
          return (
            <button
              key={`${r.cell_id}-${r.start_ts}`}
              onClick={() => setSelected(r)}
              className={`rounded-xl border p-3.5 text-left transition ${
                active ? "border-sleeping/70 bg-sleeping/10" : "border-line bg-bg hover:border-gray-600"
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 font-mono text-sm text-gray-100">
                  <Moon size={14} className="text-sleeping" />
                  {r.cell_id}
                </span>
                <span className="font-mono text-xs text-gray-400">{r.slots} × 5 min</span>
              </div>
              <div className="mt-1.5 font-mono text-xs text-gray-400">
                08 Dec {hhmm(r.start_ts)}–{hhmm(r.end_ts)} UTC
              </div>
              <div className="mt-2.5 flex items-center gap-3">
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-line">
                  <div className="h-full rounded-full bg-sleeping" style={{ width: `${(r.score / maxScore) * 100}%` }} />
                </div>
                <span className="w-20 text-right font-mono text-xs text-gray-300">{fmtGb(r.score)} GB</span>
              </div>
              <div className="mt-1.5 text-xs text-gray-500">
                day 1 avg <span className="font-mono text-gray-300">{(r.day1_avg_bytes / 1e6).toFixed(0)} MB</span>
                {" · "}day 2 avg <span className="font-mono text-gray-300">{(r.day2_avg_bytes / 1e6).toFixed(0)} MB</span>
              </div>
            </button>
          );
        })}
      </div>
      {selected ? <Evidence run={selected} /> : <p className="text-gray-500">No sleeping cells.</p>}
    </div>
  );
}

function Evidence({ run }) {
  const { data, error, loading } = useApi(`/api/cell/${run.cell_id}`);
  if (loading) return <Skeleton className="h-[420px]" />;
  if (error) return <p className="text-red-300">Could not load {run.cell_id}: {error.message}</p>;

  const points = data.slots.map((s) => ({
    time: s.time,
    day1: s.day1 ? s.day1.volume_bytes / 1e6 : null,
    day2: s.day2 ? s.day2.volume_bytes / 1e6 : null,
  }));

  return (
    <div className="self-start rounded-xl border border-line bg-bg p-4 lg:sticky lg:top-6">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-gray-100">
          <span className="font-mono">{run.cell_id}</span>
          <span className="ml-2 font-normal text-gray-400">
            {data.cell.vendor} · {data.cell.band_mhz} MHz · site {data.cell.site_id}
          </span>
        </h3>
        <span className="text-xs text-gray-500">Traffic per 5 min (MB), by UTC time of day</span>
      </div>
      <ResponsiveContainer width="100%" height={380}>
        <LineChart data={points} margin={{ top: 8, right: 12, bottom: 4, left: 4 }}>
          <CartesianGrid stroke="#1f2a37" vertical={false} />
          <XAxis
            dataKey="time"
            interval={23}
            tick={{ fill: "#9ca3af", fontSize: 11, fontFamily: "JetBrains Mono" }}
            stroke="#1f2a37"
          />
          <YAxis
            tick={{ fill: "#9ca3af", fontSize: 11, fontFamily: "JetBrains Mono" }}
            stroke="#1f2a37"
            width={48}
          />
          <ReferenceArea
            x1={hhmm(run.start_ts)}
            x2={lastSlot(run.end_ts)}
            fill="#a855f7"
            fillOpacity={0.15}
            stroke="#a855f7"
            strokeOpacity={0.5}
            label={{ value: "sleeping", fill: "#c084fc", fontSize: 11, position: "insideTop" }}
          />
          <Tooltip
            contentStyle={{ background: "#0b0f14", border: "1px solid #1f2a37", borderRadius: 8, fontSize: 12 }}
            labelStyle={{ color: "#e5e7eb", fontFamily: "JetBrains Mono" }}
            formatter={(v) => (v == null ? "missing" : `${v.toFixed(1)} MB`)}
          />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Line
            name="Day 1 (07 Dec)"
            dataKey="day1"
            stroke="#6b7280"
            strokeDasharray="4 3"
            dot={false}
            strokeWidth={1.5}
            isAnimationActive={false}
          />
          <Line
            name="Day 2 (08 Dec)"
            dataKey="day2"
            stroke="#22d3ee"
            dot={false}
            strokeWidth={2}
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
