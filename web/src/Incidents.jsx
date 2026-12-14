import { useState } from "react";
import { Sparkles } from "lucide-react";
import { Badge } from "./ui.jsx";
import { fmtTs } from "./api.js";

const TABS = [
  ["unplanned", "Unplanned", (i) => !i.planned],
  ["planned", "Planned", (i) => i.planned],
  ["all", "All", () => true],
];

export default function Incidents({ data }) {
  const [tab, setTab] = useState("unplanned");
  const filter = TABS.find((t) => t[0] === tab)[2];
  const rows = data.filter(filter);

  return (
    <div>
      <div className="mb-4 inline-flex rounded-lg border border-line bg-bg p-1">
        {TABS.map(([key, label, f]) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={`rounded-md px-3 py-1.5 text-sm transition ${
              tab === key ? "bg-panel text-accent shadow ring-1 ring-line" : "text-gray-400 hover:text-gray-200"
            }`}
          >
            {label}
            <span className="ml-1.5 font-mono text-xs text-gray-500">{data.filter(f).length}</span>
          </button>
        ))}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-line text-left text-xs uppercase tracking-wider text-gray-500">
              <th className="py-2 pr-4 font-medium">Site</th>
              <th className="py-2 pr-4 font-medium">Cells</th>
              <th className="py-2 pr-4 font-medium">Start (UTC)</th>
              <th className="py-2 pr-4 font-medium">End (UTC)</th>
              <th className="py-2 pr-4 text-right font-medium">Duration</th>
              <th className="py-2 pr-4 font-medium">Status</th>
              <th className="py-2 font-medium">Ticket</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((i) => (
              <tr key={`${i.site_id}-${i.start_ts}`} className="border-b border-line/60 hover:bg-white/[0.02]">
                <td className="py-2.5 pr-4">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-gray-100">{i.site_id}</span>
                    {i.new_from_late_rows && (
                      <Badge tone="sky">
                        <Sparkles size={11} /> new from late rows
                      </Badge>
                    )}
                  </div>
                </td>
                <td className="py-2.5 pr-4 font-mono text-xs text-gray-400">{i.cells.join(", ")}</td>
                <td className="py-2.5 pr-4 font-mono text-gray-300">{fmtTs(i.start_ts)}</td>
                <td className="py-2.5 pr-4 font-mono text-gray-300">{fmtTs(i.end_ts)}</td>
                <td className="py-2.5 pr-4 text-right font-mono text-gray-200">{i.duration_min} min</td>
                <td className="py-2.5 pr-4">
                  {i.planned ? <Badge tone="green">planned</Badge> : <Badge tone="red">unplanned</Badge>}
                </td>
                <td className="py-2.5 font-mono text-xs text-gray-400">{i.ticket ?? "—"}</td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={7} className="py-8 text-center text-gray-500">
                  No incidents in this view.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
