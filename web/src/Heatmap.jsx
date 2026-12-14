import { useEffect, useMemo, useRef, useState } from "react";
import { PROBLEM_STATES, STATE_COLORS } from "./api.js";

const LEFT = 64; // gutter for cluster labels
const TOP = 28; // room for hour ticks
const ROW_H = 1.25; // css px per cell row -> 480 rows = 600 px
const STATE_NAMES = ["ok", "down", "missing", "sleeping", "decommissioned", "backfilled-late"];

function hexToRgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function slotTime(startMs, slot, offsetMin = 0) {
  const d = new Date(startMs + (slot * 5 + offsetMin) * 60000);
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  return `${String(d.getUTCDate()).padStart(2, "0")} Dec ${hh}:${mm}`;
}

export default function Heatmap({ data }) {
  const wrapRef = useRef(null);
  const canvasRef = useRef(null);
  const [width, setWidth] = useState(1200);
  const [hover, setHover] = useState(null);

  const rows = data.cells.length;
  const cols = data.slots;
  const startMs = Date.parse(data.start_ts);
  const height = TOP + rows * ROW_H;
  const cellW = (width - LEFT) / cols;

  // One pixel per (cell, slot), built once; drawn scaled up with smoothing off so squares stay crisp.
  const bitmap = useMemo(() => {
    const img = new ImageData(cols, rows);
    const palette = Object.fromEntries(Object.entries(STATE_COLORS).map(([k, v]) => [k, hexToRgb(v)]));
    data.states.forEach((states, r) => {
      for (let c = 0; c < cols; c++) {
        const [R, G, B] = palette[states[c]];
        const i = (r * cols + c) * 4;
        img.data[i] = R;
        img.data[i + 1] = G;
        img.data[i + 2] = B;
        img.data[i + 3] = 255;
      }
    });
    return img;
  }, [data, rows, cols]);

  // Row ranges of each site (for maintenance shading) and first row of each cluster (labels).
  const { siteRows, clusterStarts } = useMemo(() => {
    const siteRows = {};
    const clusterStarts = [];
    data.cells.forEach((c, i) => {
      (siteRows[c.site_id] ??= []).push(i);
      if (i === 0 || data.cells[i - 1].cluster !== c.cluster) clusterStarts.push([i, c.cluster]);
    });
    return { siteRows, clusterStarts };
  }, [data]);

  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setWidth(Math.floor(e.contentRect.width)));
    ro.observe(wrapRef.current);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    // the map itself
    const off = document.createElement("canvas");
    off.width = cols;
    off.height = rows;
    off.getContext("2d").putImageData(bitmap, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(off, LEFT, TOP, width - LEFT, rows * ROW_H);

    // problem states (down, sleeping, late) again, 1px taller, so they stand out from the muted ok cells
    data.states.forEach((states, r) => {
      for (let c = 0; c < cols; c++) {
        if (!PROBLEM_STATES.includes(states[c])) continue;
        ctx.fillStyle = STATE_COLORS[states[c]];
        ctx.fillRect(LEFT + c * cellW, TOP + r * ROW_H - 0.5, Math.max(cellW, 1.5), ROW_H + 1);
      }
    });

    // maintenance windows: cyan outline over the site's rows
    ctx.strokeStyle = "rgba(34,211,238,0.9)";
    ctx.fillStyle = "rgba(34,211,238,0.12)";
    ctx.lineWidth = 1;
    for (const w of data.maintenance) {
      const r = siteRows[w.site_id];
      if (!r) continue;
      const c0 = Math.max(0, (Date.parse(w.start_ts) - startMs) / 300000);
      const c1 = Math.min(cols, (Date.parse(w.end_ts) - startMs) / 300000);
      if (c1 <= 0 || c0 >= cols) continue;
      const x = LEFT + c0 * cellW;
      const y = TOP + Math.min(...r) * ROW_H - 2;
      const w_ = (c1 - c0) * cellW;
      const h = r.length * ROW_H + 4;
      ctx.fillRect(x, y, w_, h);
      ctx.strokeRect(x + 0.5, y + 0.5, w_, h);
    }

    // hour ticks + labels
    ctx.font = "10px 'JetBrains Mono', monospace";
    ctx.textAlign = "center";
    for (let h = 0; h <= 48; h++) {
      const x = LEFT + h * 12 * cellW;
      ctx.fillStyle = h % 6 === 0 ? "#6b7280" : "#1f2a37";
      ctx.fillRect(Math.round(x), TOP - (h % 6 === 0 ? 7 : 4), 1, h % 6 === 0 ? 7 : 4);
      if (h % 6 === 0 && h % 24 !== 0) {
        // 00 is marked by the "DAY 1" / "DAY 2" labels instead
        ctx.fillStyle = "#9ca3af";
        ctx.fillText(String(h % 24).padStart(2, "0"), x, TOP - 11);
      }
    }

    // Day 2 divider
    const xd = Math.round(LEFT + 288 * cellW);
    ctx.fillStyle = "#e5e7eb";
    ctx.fillRect(xd, TOP - 4, 1, rows * ROW_H + 4);
    ctx.textAlign = "left";
    ctx.fillStyle = "#22d3ee";
    ctx.font = "600 10px Inter, sans-serif";
    ctx.fillText("DAY 2 · 08 Dec", xd + 6, TOP - 11);
    ctx.fillText("DAY 1 · 07 Dec", LEFT + 4, TOP - 11);

    // cluster labels in the gutter
    ctx.font = "10px 'JetBrains Mono', monospace";
    ctx.fillStyle = "#6b7280";
    for (const [i, name] of clusterStarts) {
      const y = TOP + i * ROW_H;
      ctx.fillRect(LEFT - 6, Math.round(y), 4, 1);
      ctx.fillText(name, 4, y + 10);
    }
  }, [bitmap, width, height, cellW, rows, cols, data, siteRows, clusterStarts, startMs]);

  function onMove(e) {
    const rect = canvasRef.current.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    const col = Math.floor((x - LEFT) / cellW);
    const row = Math.floor((y - TOP) / ROW_H);
    if (col < 0 || col >= cols || row < 0 || row >= rows) return setHover(null);
    const cell = data.cells[row];
    setHover({
      x,
      y,
      cell,
      utc: slotTime(startMs, col),
      ist: slotTime(startMs, col, 330),
      state: Number(data.states[row][col]),
    });
  }

  return (
    <div ref={wrapRef} className="relative w-full">
      <canvas
        ref={canvasRef}
        onMouseMove={onMove}
        onMouseLeave={() => setHover(null)}
        className="block cursor-crosshair"
      />
      {hover && (
        <div
          className="pointer-events-none absolute z-10 w-56 rounded-lg border border-line bg-bg/95 p-3 text-xs shadow-xl backdrop-blur"
          style={{
            left: Math.min(hover.x + 14, width - 236),
            top: Math.min(hover.y + 14, height - 120),
          }}
        >
          <div className="flex items-center justify-between">
            <span className="font-mono text-sm text-gray-100">{hover.cell.cell_id}</span>
            <span className="flex items-center gap-1.5 text-gray-300">
              <span className="h-2 w-2 rounded-sm" style={{ background: STATE_COLORS[hover.state] }} />
              {STATE_NAMES[hover.state]}
            </span>
          </div>
          <div className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-gray-400">
            <span>Site</span>
            <span className="font-mono text-gray-200">{hover.cell.site_id}</span>
            <span>Vendor</span>
            <span className="text-gray-200">
              {hover.cell.vendor} · {hover.cell.cluster}
            </span>
            <span>UTC</span>
            <span className="font-mono text-gray-200">{hover.utc}</span>
            <span>IST</span>
            <span className="font-mono text-gray-200">{hover.ist}</span>
          </div>
        </div>
      )}
    </div>
  );
}

export function Legend() {
  return (
    <div className="flex flex-wrap items-center gap-2">
      {STATE_NAMES.map((name, i) => (
        <span
          key={name}
          className="flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1 text-xs text-gray-300"
        >
          <span className="h-2.5 w-2.5 rounded-sm ring-1 ring-white/10" style={{ background: STATE_COLORS[i] }} />
          {name}
        </span>
      ))}
      <span className="flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1 text-xs text-gray-300">
        <span className="h-2.5 w-2.5 rounded-sm border border-accent bg-accent/15" />
        maintenance window
      </span>
    </div>
  );
}
