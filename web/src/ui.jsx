/** Small shared building blocks. */
export function Panel({ title, icon: Icon, right, children, className = "" }) {
  return (
    <section className={`rounded-xl border border-line bg-panel ${className}`}>
      {title && (
        <header className="flex items-center justify-between gap-4 border-b border-line px-5 py-3.5">
          <h2 className="flex items-center gap-2 text-sm font-semibold tracking-wide text-gray-100">
            {Icon && <Icon size={16} className="text-accent" />}
            {title}
          </h2>
          {right}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

export function Skeleton({ className = "" }) {
  return <div className={`animate-pulse rounded-lg bg-line/70 ${className}`} />;
}

export function Badge({ children, tone = "gray", className = "" }) {
  const tones = {
    gray: "bg-gray-500/10 text-gray-300 ring-gray-500/30",
    red: "bg-red-500/10 text-red-300 ring-red-500/30",
    green: "bg-green-500/10 text-green-300 ring-green-500/30",
    sky: "bg-sky-400/10 text-sky-300 ring-sky-400/30",
    cyan: "bg-cyan-400/10 text-cyan-300 ring-cyan-400/30",
  };
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${tones[tone]} ${className}`}
    >
      {children}
    </span>
  );
}
