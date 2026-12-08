import { useCallback, useEffect, useState } from "react";
import { apiGet, fmtDateTime } from "../api.js";
import { Badge, EmptyState, ErrorBox, Loading } from "./Ui.jsx";

const ACTION_TONES = {
  APPROVED: "green",
  REJECTED: "red",
  PURCHASE_ORDER_APPROVED: "brand",
};

const ACTION_LABELS = {
  APPROVED: "Transfer approved",
  REJECTED: "Transfer rejected",
  PURCHASE_ORDER_APPROVED: "Purchase order approved",
};

export default function AuditLog() {
  const [entries, setEntries] = useState(null);
  const [error, setError] = useState(null);
  const [action, setAction] = useState("");

  const load = useCallback(() => {
    setError(null);
    const params = new URLSearchParams({ limit: "100" });
    if (action) params.set("action", action);
    apiGet(`/audit-log?${params.toString()}`)
      .then(setEntries)
      .catch((err) => setError(err.message));
  }, [action]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Audit log</h2>
          <p className="mt-1 text-sm text-slate-500">
            Every approved transfer and purchase order, with who decided it and what changed.
          </p>
        </div>
        <select
          value={action}
          onChange={(event) => setAction(event.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500"
        >
          <option value="">All actions</option>
          <option value="APPROVED">Transfer approved</option>
          <option value="REJECTED">Transfer rejected</option>
          <option value="PURCHASE_ORDER_APPROVED">Purchase order approved</option>
        </select>
      </section>

      {error ? <ErrorBox message={error} onRetry={load} /> : null}
      {!entries && !error ? <Loading /> : null}

      {entries ? (
        <section className="card overflow-hidden">
          <div className="flex items-center justify-between gap-2 border-b border-slate-200 px-5 py-4">
            <h3 className="text-sm font-semibold text-slate-900">Decisions</h3>
            <Badge tone="slate">{entries.length} entries</Badge>
          </div>

          {entries.length === 0 ? (
            <EmptyState>
              No decisions recorded yet — approve or reject a transfer on the Redistribution page to
              create the first entry.
            </EmptyState>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-5 py-3 font-semibold">Time</th>
                    <th className="px-5 py-3 font-semibold">Action</th>
                    <th className="px-5 py-3 font-semibold">Who</th>
                    <th className="px-5 py-3 font-semibold">Summary</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {entries.map((entry, index) => (
                    <tr key={`${entry.time}-${index}`} className="align-top hover:bg-slate-50">
                      <td className="whitespace-nowrap px-5 py-3 text-xs text-slate-500">
                        {fmtDateTime(entry.time)}
                      </td>
                      <td className="px-5 py-3">
                        <Badge tone={ACTION_TONES[entry.action] ?? "slate"}>
                          {ACTION_LABELS[entry.action] ?? entry.action}
                        </Badge>
                      </td>
                      <td className="px-5 py-3 text-slate-700">{entry.actor}</td>
                      <td className="px-5 py-3">
                        <p className="text-slate-800">{entry.summary}</p>
                        {Object.keys(entry.details ?? {}).length > 0 ? (
                          <details className="mt-1">
                            <summary className="cursor-pointer text-xs text-slate-400 hover:text-slate-600">
                              Details
                            </summary>
                            <pre className="mt-2 max-w-xl overflow-x-auto rounded-lg bg-slate-50 p-3 text-[11px] leading-relaxed text-slate-600">
                              {JSON.stringify(entry.details, null, 2)}
                            </pre>
                          </details>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : null}
    </div>
  );
}
