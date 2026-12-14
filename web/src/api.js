import { useEffect, useState } from "react";

/** Fetch JSON from the read-only API. Returns { data, error, loading }. */
export function useApi(path) {
  const [state, setState] = useState({ data: null, error: null, loading: Boolean(path) });
  useEffect(() => {
    if (!path) return;
    let cancelled = false;
    setState((s) => ({ ...s, loading: true, error: null }));
    fetch(path)
      .then((r) => {
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
        return r.json();
      })
      .then((data) => !cancelled && setState({ data, error: null, loading: false }))
      .catch((error) => !cancelled && setState({ data: null, error, loading: false }));
    return () => {
      cancelled = true;
    };
  }, [path]);
  return state;
}

export const STATE_COLORS = {
  0: "#22c55e", // ok
  1: "#ef4444", // down
  2: "#374151", // missing
  3: "#a855f7", // sleeping
  4: "#0f172a", // decommissioned
  5: "#38bdf8", // backfilled-late
};

export const fmtInt = (n) => Number(n).toLocaleString("en-US");
export const fmtGb = (n) =>
  Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** '2026-12-08T07:00:00Z' -> '08 Dec 07:00' */
export function fmtTs(ts) {
  const d = new Date(ts);
  const day = String(d.getUTCDate()).padStart(2, "0");
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  return `${day} Dec ${hh}:${mm}`;
}
