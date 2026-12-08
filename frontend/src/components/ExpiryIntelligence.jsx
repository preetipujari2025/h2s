import { useCallback, useEffect, useMemo, useState } from "react";
import { apiGet, fmtCurrency, fmtDate, fmtDecimal, fmtInt } from "../api.js";
import { Badge, EmptyState, ErrorBox, Loading, StatCard } from "./Ui.jsx";
import ExplanationPanel from "./ExplanationPanel.jsx";

const STATUS_TONES = {
  EXPIRED: "red",
  WILL_EXPIRE_UNUSED: "red",
  AT_RISK: "amber",
  SAFE: "green",
};

const STATUS_LABELS = {
  EXPIRED: "Expired",
  WILL_EXPIRE_UNUSED: "Will expire unused",
  AT_RISK: "At risk",
  SAFE: "Safe",
};

const STATUS_FILTERS = [
  { value: "needs_action", label: "Needs action (will expire unused + at risk)" },
  { value: "WILL_EXPIRE_UNUSED", label: "Will expire unused" },
  { value: "AT_RISK", label: "At risk" },
  { value: "EXPIRED", label: "Expired" },
  { value: "SAFE", label: "Safe" },
  { value: "", label: "All batches" },
];

export default function ExpiryIntelligence() {
  const [summary, setSummary] = useState(null);
  const [batches, setBatches] = useState(null);
  const [facilities, setFacilities] = useState([]);
  const [error, setError] = useState(null);
  const [status, setStatus] = useState("needs_action");
  const [facilityId, setFacilityId] = useState("");
  const [explanation, setExplanation] = useState(null);
  const [whyBusy, setWhyBusy] = useState(false);
  const [whyError, setWhyError] = useState(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [summaryData, batchData, facilityData] = await Promise.all([
        apiGet("/predictions/expiry/summary"),
        apiGet("/predictions/expiry"),
        apiGet("/facilities"),
      ]);
      setSummary(summaryData);
      setBatches(batchData);
      setFacilities(facilityData);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const rows = useMemo(() => {
    if (!batches) return [];
    return batches
      .filter((item) => {
        if (status === "needs_action") {
          return item.status === "WILL_EXPIRE_UNUSED" || item.status === "AT_RISK";
        }
        return status ? item.status === status : true;
      })
      .filter((item) => (facilityId ? String(item.facility_id) === facilityId : true));
  }, [batches, status, facilityId]);

  async function showWhy(batch) {
    setWhyBusy(true);
    setWhyError(null);
    setExplanation(null);
    try {
      setExplanation(await apiGet(`/explain/expiry/${batch.batch_id}`));
    } catch (err) {
      setWhyError(err.message);
    } finally {
      setWhyBusy(false);
    }
  }

  if (error && !batches) return <ErrorBox message={error} onRetry={load} />;
  if (!batches || !summary) return <Loading />;

  const filteredValue = rows.reduce((sum, item) => sum + item.wastage_value, 0);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Expiry intelligence</h2>
          <p className="mt-1 text-sm text-slate-500">
            Batches the facilities will not get through before expiry, and the stock that is already
            past its date.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={facilityId}
            onChange={(event) => setFacilityId(event.target.value)}
            className="w-56 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500"
          >
            <option value="">All facilities</option>
            {facilities.map((facility) => (
              <option key={facility.id} value={facility.id}>
                {facility.name}
              </option>
            ))}
          </select>
          <select
            value={status}
            onChange={(event) => setStatus(event.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500"
          >
            {STATUS_FILTERS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
      </section>

      {whyError ? (
        <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-3 text-sm text-red-700">
          {whyError}
        </div>
      ) : null}

      <section className="grid gap-4 sm:grid-cols-3">
        <StatCard
          label="Units to be wasted"
          value={fmtInt(Math.round(summary.total_wastage_units))}
          hint="Expiring beyond what the facility will use"
          tone="red"
        />
        <StatCard
          label="Value at risk"
          value={fmtCurrency(summary.total_wastage_value)}
          hint="Cost of stock that expires unused"
          tone="amber"
        />
        <StatCard
          label="Already expired"
          value={fmtInt(Math.round(summary.already_expired_units))}
          hint={`${fmtCurrency(summary.already_expired_value)} past its expiry date`}
          tone="slate"
        />
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <div className="card overflow-hidden">
          <div className="border-b border-slate-200 px-5 py-4">
            <h3 className="text-sm font-semibold text-slate-900">Wastage by facility</h3>
            <p className="text-xs text-slate-500">Share of the {fmtCurrency(summary.total_wastage_value)} at risk</p>
          </div>
          <ul className="divide-y divide-slate-100 text-sm">
            {summary.by_facility.map((facility) => {
              const share = summary.total_wastage_value
                ? facility.wastage_value / summary.total_wastage_value
                : 0;
              return (
                <li key={facility.facility_id} className="px-5 py-3">
                  <div className="flex items-baseline justify-between gap-3">
                    <p className="text-slate-800">{facility.facility_name}</p>
                    <p className="tabular-nums font-semibold text-slate-800">
                      {fmtCurrency(facility.wastage_value)}
                    </p>
                  </div>
                  <div className="mt-1.5 flex items-center gap-2">
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full bg-amber-500"
                        style={{ width: `${Math.max(2, share * 100)}%` }}
                      />
                    </div>
                    <span className="w-24 text-right text-xs text-slate-500">
                      {fmtInt(Math.round(facility.wastage_units))} units
                    </span>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>

        <div className="card p-5">
          <h3 className="text-sm font-semibold text-slate-900">What the table below covers</h3>
          <p className="mt-2 text-sm leading-relaxed text-slate-600">
            Each batch is matched against the facility&apos;s forecast daily demand. Stock the
            facility cannot get through before the expiry date shows as{" "}
            <span className="font-semibold text-red-700">will expire unused</span>; batches that are
            only just covered show as <span className="font-semibold text-amber-700">at risk</span>.
            Moving these batches to a facility that is short of the same medicine is what the
            redistribution page does.
          </p>
          <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
            <div className="rounded-xl bg-slate-50 px-4 py-3">
              <dt className="text-xs text-slate-500">Batches in this view</dt>
              <dd className="mt-1 text-xl font-bold text-slate-900">{fmtInt(rows.length)}</dd>
            </div>
            <div className="rounded-xl bg-slate-50 px-4 py-3">
              <dt className="text-xs text-slate-500">Value in this view</dt>
              <dd className="mt-1 text-xl font-bold text-slate-900">{fmtCurrency(filteredValue)}</dd>
            </div>
          </dl>
        </div>
      </section>

      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Batches needing action</h3>
            <p className="text-xs text-slate-500">
              Sorted by status, then soonest expiry. Use “Why?” for the demand calculation.
            </p>
          </div>
          <Badge tone="amber">{fmtInt(rows.length)} batches</Badge>
        </div>

        {rows.length === 0 ? (
          <EmptyState>No batches match this filter.</EmptyState>
        ) : (
          <div className="max-h-[34rem] overflow-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="sticky top-0 z-10 bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-4 py-3 font-semibold">Facility / medicine</th>
                  <th className="px-4 py-3 font-semibold">Batch</th>
                  <th className="px-4 py-3 font-semibold">Quantity</th>
                  <th className="px-4 py-3 font-semibold">Expiry</th>
                  <th className="px-4 py-3 font-semibold">Days left</th>
                  <th className="px-4 py-3 font-semibold">Status</th>
                  <th className="px-4 py-3 font-semibold">Wasted</th>
                  <th className="px-4 py-3 font-semibold">Value</th>
                  <th className="px-4 py-3 font-semibold">Recommended action</th>
                  <th className="px-4 py-3 font-semibold" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((batch) => (
                  <tr key={batch.batch_id} className="align-top hover:bg-slate-50">
                    <td className="px-4 py-3">
                      <p className="font-medium text-slate-800">{batch.facility_name}</p>
                      <p className="text-xs text-slate-500">{batch.medicine_name}</p>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-600">
                      {batch.batch_number}
                    </td>
                    <td className="px-4 py-3 tabular-nums font-semibold text-slate-800">
                      {fmtInt(batch.quantity)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-slate-700">
                      {fmtDate(batch.expiry_date)}
                    </td>
                    <td className="px-4 py-3 tabular-nums text-slate-700">
                      {batch.days_to_expiry < 0
                        ? `${Math.abs(batch.days_to_expiry)} d ago`
                        : `${batch.days_to_expiry} d`}
                    </td>
                    <td className="px-4 py-3">
                      <Badge tone={STATUS_TONES[batch.status] ?? "slate"}>
                        {STATUS_LABELS[batch.status] ?? batch.status}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 tabular-nums text-slate-700">
                      {fmtDecimal(batch.expected_wastage_units, 1)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 tabular-nums text-slate-700">
                      {fmtCurrency(batch.wastage_value)}
                    </td>
                    <td className="max-w-xs px-4 py-3 text-xs text-slate-600">
                      {batch.recommended_action}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        onClick={() => showWhy(batch)}
                        className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-white"
                      >
                        Why?
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {explanation || whyBusy || whyError ? (
        <ExplanationPanel
          explanation={explanation}
          loading={whyBusy}
          error={whyBusy ? null : whyError}
          onClose={() => {
            setExplanation(null);
            setWhyError(null);
          }}
        />
      ) : null}
    </div>
  );
}
