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
  0: "#14532d", // ok: dark muted green, so problems stand out
  1: "#ef4444", // down
  2: "#475569", // missing
  3: "#c084fc", // sleeping
  4: "#0b0f14", // decommissioned (page background)
  5: "#38bdf8", // backfilled-late
};

/** States drawn again on top, 1px taller, so they pop on the dense map. */
export const PROBLEM_STATES = ["1", "3", "5"];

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
