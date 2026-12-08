import { fmtInt, fmtShortDate } from "../api.js";

export function StatCard({ label, value, hint, tone = "brand" }) {
  const tones = {
    brand: "bg-brand-50 text-brand-700",
    red: "bg-red-50 text-red-600",
    amber: "bg-amber-50 text-amber-600",
    sky: "bg-sky-50 text-sky-600",
    slate: "bg-slate-100 text-slate-600",
  };
  return (
    <div className="card p-5">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p>
      <p className={`mt-2 inline-flex rounded-lg px-2 py-0.5 text-2xl font-bold ${tones[tone]}`}>
        {value}
      </p>
      {hint ? <p className="mt-2 text-xs text-slate-500">{hint}</p> : null}
    </div>
  );
}

export function Badge({ children, tone = "slate" }) {
  const tones = {
    brand: "bg-brand-50 text-brand-700 ring-brand-200",
    red: "bg-red-50 text-red-700 ring-red-200",
    amber: "bg-amber-50 text-amber-700 ring-amber-200",
    sky: "bg-sky-50 text-sky-700 ring-sky-200",
    slate: "bg-slate-100 text-slate-600 ring-slate-200",
    green: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ring-inset ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

export function Loading() {
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-500">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-brand-500 border-t-transparent" />
      Loading data from the MediSync API…
    </div>
  );
}

export function ErrorBox({ message, onRetry }) {
  return (
    <div className="rounded-2xl border border-red-200 bg-red-50 p-6">
      <p className="text-sm font-semibold text-red-700">Could not reach the backend</p>
      <p className="mt-1 text-sm text-red-600">{message}</p>
      <p className="mt-2 text-xs text-red-500">
        Start the API with <code className="font-mono">uvicorn app.main:app --reload</code> inside /backend.
      </p>
      {onRetry ? (
        <button
          onClick={onRetry}
          className="mt-3 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700"
        >
          Retry
        </button>
      ) : null}
    </div>
  );
}

export function EmptyState({ children }) {
  return <div className="card p-8 text-center text-sm text-slate-500">{children}</div>;
}

export function LineChart({ data, height = 240 }) {
  if (!data || data.length === 0) return null;

  const width = 760;
  const pad = { top: 16, right: 18, bottom: 30, left: 46 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;
  const max = Math.max(...data.map((point) => point.quantity), 1);
  const x = (index) =>
    pad.left + (data.length === 1 ? innerW / 2 : (index / (data.length - 1)) * innerW);
  const y = (value) => pad.top + innerH - (value / max) * innerH;
  const line = data
    .map((point, index) => `${index === 0 ? "M" : "L"}${x(index).toFixed(1)},${y(point.quantity).toFixed(1)}`)
    .join(" ");
  const area = `${line} L${x(data.length - 1).toFixed(1)},${pad.top + innerH} L${pad.left},${
    pad.top + innerH
  } Z`;

  const ticks = [0, 0.25, 0.5, 0.75, 1];
  const labelIndexes = [...new Set([0, Math.floor((data.length - 1) / 2), data.length - 1])];

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="w-full"
      role="img"
      aria-label="Daily medicine consumption trend"
    >
      <defs>
        <linearGradient id="consumptionFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#219f84" stopOpacity="0.28" />
          <stop offset="100%" stopColor="#219f84" stopOpacity="0.02" />
        </linearGradient>
      </defs>
      {ticks.map((tick) => {
        const value = Math.round(max * tick);
        const yPos = y(value);
        return (
          <g key={tick}>
            <line
              x1={pad.left}
              x2={width - pad.right}
              y1={yPos}
              y2={yPos}
              stroke="#e2e8f0"
              strokeDasharray="3 4"
            />
            <text x={pad.left - 8} y={yPos + 4} textAnchor="end" fontSize="10" fill="#94a3b8">
              {fmtInt(value)}
            </text>
          </g>
        );
      })}
      <path d={area} fill="url(#consumptionFill)" />
      <path d={line} fill="none" stroke="#15806b" strokeWidth="2" strokeLinejoin="round" />
      {labelIndexes.map((index) => (
        <text
          key={index}
          x={x(index)}
          y={height - 8}
          textAnchor={index === 0 ? "start" : index === data.length - 1 ? "end" : "middle"}
          fontSize="10"
          fill="#94a3b8"
        >
          {fmtShortDate(data[index].date)}
        </text>
      ))}
    </svg>
  );
}
