import { useCallback, useEffect, useState } from "react";
import { apiGet, apiSend, fmtCurrency, fmtDecimal, fmtInt, notifyDataChanged } from "../api.js";
import { Badge, EmptyState, ErrorBox, Loading } from "./Ui.jsx";
import TransferMap from "./TransferMap.jsx";
import { useRole } from "../role.jsx";

const PRIORITY_TONES = { CRITICAL: "red", HIGH: "amber", EXPIRY: "sky" };
const STATUS_TONES = { PENDING_APPROVAL: "amber", APPROVED: "green", REJECTED: "red" };
const STATUS_LABELS = {
  PENDING_APPROVAL: "Pending approval",
  APPROVED: "Approved",
  REJECTED: "Rejected",
};

function ExplanationPanel({ explanation, onClose }) {
  const facts = Object.entries(explanation.facts ?? {});
  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/40 p-4 sm:items-center"
      onClick={onClose}
      role="presentation"
    >
      <div
        className="card max-h-[85vh] w-full max-w-2xl overflow-y-auto p-6"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="Why this donor"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <h3 className="text-base font-semibold text-slate-900">{explanation.title}</h3>
          <div className="flex items-center gap-2">
            <Badge tone="brand">confidence {fmtDecimal(explanation.confidence, 2)}</Badge>
            <Badge tone="slate">{explanation.mode}</Badge>
          </div>
        </div>

        <p className="mt-3 whitespace-pre-line rounded-xl bg-slate-50 p-4 text-sm leading-relaxed text-slate-700">
          {explanation.narrative}
        </p>

        <dl className="mt-4 divide-y divide-slate-100 text-sm">
          <div className="flex gap-3 py-2">
            <dt className="w-28 shrink-0 text-xs font-semibold uppercase tracking-wide text-slate-500">
              Affected
            </dt>
            <dd className="text-slate-700">{explanation.affected.join(", ")}</dd>
          </div>
          <div className="flex gap-3 py-2">
            <dt className="w-28 shrink-0 text-xs font-semibold uppercase tracking-wide text-slate-500">
              Data used
            </dt>
            <dd className="text-slate-700">{explanation.data_used.join(" · ")}</dd>
          </div>
        </dl>

        <details className="mt-3 rounded-xl border border-slate-200 p-4">
          <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-slate-500">
            Facts used ({facts.length})
          </summary>
          <dl className="mt-3 grid gap-x-4 gap-y-1 text-xs sm:grid-cols-2">
            {facts.map(([key, value]) => (
              <div key={key} className="flex justify-between gap-3 border-b border-slate-100 py-1">
                <dt className="text-slate-500">{key.replaceAll("_", " ")}</dt>
                <dd className="text-right font-medium text-slate-700">{String(value)}</dd>
              </div>
            ))}
          </dl>
        </details>

        <div className="mt-5 flex justify-end">
          <button
            onClick={onClose}
            className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-700"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

function TransferCard({ transfer, authorised, busy, onExplain, onDecide }) {
  const pending = transfer.status === "PENDING_APPROVAL";
  const reason = pending
    ? "Approve and reject require Authorised Personnel."
    : `This transfer is already ${transfer.status.toLowerCase().replaceAll("_", " ")}.`;

  return (
    <article className="card flex flex-col p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-xs font-medium text-slate-500">{transfer.medicine}</p>
          <h3 className="mt-0.5 text-sm font-semibold leading-snug text-slate-900">
            {transfer.from_facility} <span className="text-slate-400">→</span> {transfer.to_facility}
          </h3>
        </div>
        <div className="flex flex-col items-end gap-1">
          <Badge tone={PRIORITY_TONES[transfer.priority] ?? "slate"}>{transfer.priority}</Badge>
          <Badge tone={STATUS_TONES[transfer.status] ?? "slate"}>
            {STATUS_LABELS[transfer.status] ?? transfer.status}
          </Badge>
        </div>
      </div>

      <p className="mt-3 text-2xl font-bold text-slate-900">
        {fmtInt(transfer.quantity)} <span className="text-sm font-medium text-slate-500">units</span>
      </p>

      <dl className="mt-3 grid grid-cols-3 gap-2 rounded-xl bg-slate-50 px-3 py-2 text-xs">
        <div>
          <dt className="text-slate-500">Distance</dt>
          <dd className="font-semibold text-slate-800">{fmtDecimal(transfer.distance_km, 1)} km</dd>
        </div>
        <div>
          <dt className="text-slate-500">ETA</dt>
          <dd className="font-semibold text-slate-800">{fmtDecimal(transfer.eta_hours, 1)} h</dd>
        </div>
        <div>
          <dt className="text-slate-500">Batch</dt>
          <dd className="truncate font-mono text-[11px] font-semibold text-slate-800">
            {transfer.batch}
          </dd>
        </div>
      </dl>

      <p className="mt-3 flex-1 text-sm leading-relaxed text-slate-600">{transfer.reason}</p>

      <div className="mt-4 flex flex-wrap gap-2">
        <button
          onClick={() => onExplain(transfer)}
          disabled={busy === `explain-${transfer.id}`}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
        >
          Why this donor?
        </button>
        <button
          onClick={() => onDecide(transfer, "approve")}
          disabled={!authorised || !pending || busy === transfer.id}
          title={authorised ? (pending ? "Approve and move the stock" : reason) : reason}
          className="rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busy === transfer.id ? "Working…" : "Approve"}
        </button>
        <button
          onClick={() => onDecide(transfer, "reject")}
          disabled={!authorised || !pending || busy === transfer.id}
          title={authorised ? (pending ? "Reject this proposal" : reason) : reason}
          className="rounded-lg border border-red-200 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
        >
          Reject
        </button>
      </div>
    </article>
  );
}

export default function Redistribution({ onNavigate }) {
  const { role, authorised } = useRole();
  const [transfers, setTransfers] = useState(null);
  const [facilities, setFacilities] = useState([]);
  const [predictions, setPredictions] = useState([]);
  const [declines, setDeclines] = useState([]);
  const [recommendations, setRecommendations] = useState([]);
  const [error, setError] = useState(null);
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(null);
  const [explanation, setExplanation] = useState(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [transferData, facilityData, predictionData, alertData, procurementData] = await Promise.all([
        apiGet("/transfers"),
        apiGet("/facilities"),
        apiGet("/predictions/stockout"),
        apiGet("/alerts"),
        apiGet("/procurement/recommendations"),
      ]);
      setTransfers(transferData);
      setFacilities(facilityData);
      setPredictions(predictionData);
      setRecommendations(procurementData);

      const declinedAlerts = alertData
        .filter((alert) => alert.type === "stockout_risk" && (alert.donor_declines ?? []).length > 0)
        .slice(0, 6);
      const explained = await Promise.all(
        declinedAlerts.map(async (alert) => {
          const nearest = [...alert.donor_declines].sort(
            (left, right) => left.distance_km - right.distance_km
          )[0];
          try {
            const detail = await apiGet(
              `/explain/decline/${alert.facility_id}-${alert.medicine_id}-${nearest.facility_id}`
            );
            return { alert, nearest, detail };
          } catch {
            return { alert, nearest, detail: null };
          }
        })
      );
      setDeclines(explained);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function generate() {
    setBusy("generate");
    setMessage(null);
    setError(null);
    try {
      const created = await apiSend("/transfers/generate");
      await load();
      notifyDataChanged();
      setMessage(
        `${created.length} transfer proposal${created.length === 1 ? "" : "s"} generated. Review the routes on the map and approve the ones you agree with.`
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  }

  async function showExplanation(transfer) {
    setBusy(`explain-${transfer.id}`);
    setError(null);
    try {
      setExplanation(await apiGet(`/explain/transfer/${transfer.id}`));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  }

  async function decide(transfer, action) {
    setBusy(transfer.id);
    setMessage(null);
    setError(null);
    try {
      await apiSend(`/transfers/${transfer.id}/${action}`, { role });
      const [transferData, predictionData] = await Promise.all([
        apiGet("/transfers"),
        apiGet("/predictions/stockout"),
      ]);
      setTransfers(transferData);
      setPredictions(predictionData);
      notifyDataChanged();

      if (action === "approve") {
        const after = predictionData.find(
          (prediction) =>
            prediction.facility_id === transfer.to_facility_id &&
            prediction.medicine_id === transfer.medicine_id
        );
        const cover = after?.days_until_stockout;
        setMessage(
          `Transfer approved: stock moved, ${transfer.to_facility} now has ${
            cover === null || cover === undefined ? "no" : Math.round(cover)
          } days of cover.`
        );
      } else {
        setMessage(
          `Transfer rejected: ${fmtInt(transfer.quantity)} units of ${transfer.medicine} stay at ${transfer.from_facility}.`
        );
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  }

  if (error && !transfers) return <ErrorBox message={error} onRetry={load} />;
  if (!transfers) return <Loading />;

  const ordered = [...transfers].sort((left, right) => {
    const leftPending = left.status === "PENDING_APPROVAL" ? 0 : 1;
    const rightPending = right.status === "PENDING_APPROVAL" ? 0 : 1;
    return leftPending - rightPending || right.id - left.id;
  });
  const pending = ordered.filter((transfer) => transfer.status === "PENDING_APPROVAL");

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Redistribution</h2>
          <p className="mt-1 text-sm text-slate-500">
            Move stock from facilities holding more than {45} days of cover to the ones about to run
            out — and pass over anything that would not arrive in time.
          </p>
        </div>
        <button
          onClick={generate}
          disabled={busy === "generate"}
          className="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-brand-700 disabled:opacity-60"
        >
          {busy === "generate" ? "Generating…" : "Generate recommendations"}
        </button>
      </section>

      {message ? (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50 px-5 py-3 text-sm font-medium text-emerald-800">
          {message}
        </div>
      ) : null}
      {error ? <ErrorBox message={error} onRetry={load} /> : null}

      <TransferMap facilities={facilities} predictions={predictions} transfers={pending} />

      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-900">Transfer proposals</h3>
          <div className="flex gap-2">
            <Badge tone="amber">{pending.length} awaiting approval</Badge>
            <Badge tone="slate">{ordered.length} total</Badge>
          </div>
        </div>

        {ordered.length === 0 ? (
          <EmptyState>
            No transfer proposals yet. Use “Generate recommendations” to match surplus stock with
            shortages.
          </EmptyState>
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            {ordered.map((transfer) => (
              <TransferCard
                key={transfer.id}
                transfer={transfer}
                authorised={authorised}
                busy={busy}
                onExplain={showExplanation}
                onDecide={decide}
              />
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">Declined transfers</h3>
          <p className="text-xs text-slate-500">
            Shortages where no nearby facility could spare stock, and why. Procurement picks up the
            gap.
          </p>
        </div>

        {declines.length === 0 ? (
          <EmptyState>
            No declined transfers — every shortage has a reachable donor or a procurement order.
          </EmptyState>
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            {declines.map(({ alert, nearest, detail }) => {
              const recommendation = recommendations.find(
                (item) =>
                  item.facility_id === alert.facility_id &&
                  item.medicine_id === alert.medicine_id
              );
              return (
                <article
                  key={`${alert.facility_id}-${alert.medicine_id}`}
                  className="card flex flex-col p-5"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="text-xs font-medium text-slate-500">{alert.facility_name}</p>
                      <h4 className="mt-0.5 text-sm font-semibold text-slate-900">
                        {alert.medicine_name}
                      </h4>
                    </div>
                    <Badge tone="red">No donor</Badge>
                  </div>

                  <p className="mt-3 text-sm leading-relaxed text-slate-600">
                    {detail
                      ? detail.why
                      : `Nearest surplus is ${nearest.facility_name}, ${fmtDecimal(nearest.distance_km, 1)} km away (${nearest.reason.replaceAll("_", " ")}).`}
                  </p>
                  {detail ? (
                    <p className="mt-2 text-sm text-slate-500">{detail.action}</p>
                  ) : null}

                  <button
                    onClick={() =>
                      onNavigate?.("procurement", {
                        facilityId: alert.facility_id,
                        medicineId: alert.medicine_id,
                      })
                    }
                    className="mt-4 self-start rounded-lg border border-brand-200 bg-brand-50 px-3 py-1.5 text-xs font-semibold text-brand-700 hover:bg-brand-100"
                  >
                    View procurement order
                    {recommendation && recommendation.recommended_quantity > 0
                      ? ` · ${fmtInt(recommendation.recommended_quantity)} units ${fmtCurrency(recommendation.estimated_cost)}`
                      : ""}{" "}
                    →
                  </button>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {explanation ? (
        <ExplanationPanel explanation={explanation} onClose={() => setExplanation(null)} />
      ) : null}
    </div>
  );
}
