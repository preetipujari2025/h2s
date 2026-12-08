import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  apiGet,
  apiSend,
  fmtCurrency,
  fmtDate,
  fmtDateTime,
  fmtDecimal,
  fmtInt,
} from "../api.js";
import { Badge, ErrorBox, Loading } from "./Ui.jsx";
import { StockoutChart } from "./StockoutPredictions.jsx";
import { useRole } from "../role.jsx";

const FACILITY_A = "Victoria Hospital";
const FACILITY_B = "Bowring & Lady Curzon Hospital";
const FACILITY_C = "St. John's Medical College Hospital";
const MEDICINE_X = "Amoxicillin 500 mg";
const MEDICINE_Y = "Ibuprofen 400 mg";
const MEDICINE_Z = "Cetirizine 10 mg";

const RISK_TONES = { CRITICAL: "red", HIGH: "amber", MEDIUM: "sky", LOW: "green" };
const RISK_ORDER = { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3 };
const PRIORITY_TONES = { CRITICAL: "red", HIGH: "amber", EXPIRY: "sky" };

const DECLINE_LABELS = {
  too_far: "further away than the delivery limit",
  below_safety_stock: "inside its own donor safety stock",
  expires_before_arrival: "would expire before the delivery arrives",
  quantity_too_small: "has no surplus to spare",
};

const STEPS = [
  {
    title: "The situation",
    blurb:
      "The problem statement in one table: medicines X, Y and Z at Victoria, Bowring and St. John's.",
  },
  {
    title: "The AI spots shortages",
    blurb:
      "Days of cover from live stock and forecast demand, with every pair that is running out.",
  },
  {
    title: "The AI spots waste",
    blurb:
      "Stock that is comfortably covered but will still expire unused because demand cannot use it in time.",
  },
  {
    title: "The AI checks the rules",
    blurb:
      "The matched donor must pass distance, expiry, safety-stock and transport checks before a proposal exists.",
  },
  {
    title: "The AI proposes transfers",
    blurb:
      "One proposal per shortage, with the donor, quantity, route and the reason it was chosen.",
  },
  {
    title: "A person approves",
    blurb:
      "Nothing moves until Authorised Personnel approve. A Viewer can follow the demo but cannot decide.",
  },
  {
    title: "The result",
    blurb:
      "After approval: the recipient's new cover, the donor's remaining waste, and the audit trail.",
  },
];

const PRESETS = [
  { label: "Flu season (+100% demand)", demand: 100, delay: 0 },
  { label: "Supplier delay (+7 days)", demand: 0, delay: 7 },
  { label: "Calm week (-30% demand)", demand: -30, delay: 0 },
];

function wastageFor(rows, facilityId, medicineId) {
  return rows
    .filter((row) => row.facility_id === facilityId && row.medicine_id === medicineId)
    .reduce((total, row) => total + Math.max(0, row.expected_wastage_units), 0);
}

function Metric({ label, before, after, format = fmtInt }) {
  return (
    <div className="rounded-xl bg-slate-50 px-3 py-2">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-1 text-lg font-bold tabular-nums text-slate-900">
        {format(before)} <span className="text-slate-400">→</span> {format(after)}
      </p>
    </div>
  );
}

function BarPair({ title, before, after, format }) {
  const max = Math.max(before, after, 1);
  const chartHeight = 110;
  const baseline = 130;
  const beforeHeight = Math.max(2, (before / max) * chartHeight);
  const afterHeight = Math.max(2, (after / max) * chartHeight);

  return (
    <div className="rounded-xl border border-slate-200 p-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</p>
      <svg
        viewBox="0 0 200 170"
        className="w-full"
        role="img"
        aria-label={`${title}: without the platform ${format(before)}, with the platform ${format(after)}`}
      >
        <line x1="20" y1={baseline} x2="180" y2={baseline} stroke="#e2e8f0" strokeWidth="1.5" />
        <rect
          x="42"
          y={baseline - beforeHeight}
          width="46"
          height={beforeHeight}
          rx="4"
          fill="#cbd5e1"
        />
        <rect
          x="112"
          y={baseline - afterHeight}
          width="46"
          height={afterHeight}
          rx="4"
          fill="#15806b"
        />
        <text
          x="65"
          y={baseline - beforeHeight - 7}
          textAnchor="middle"
          fontSize="11"
          fontWeight="600"
          fill="#475569"
        >
          {format(before)}
        </text>
        <text
          x="135"
          y={baseline - afterHeight - 7}
          textAnchor="middle"
          fontSize="11"
          fontWeight="600"
          fill="#136756"
        >
          {format(after)}
        </text>
        <text x="65" y={baseline + 17} textAnchor="middle" fontSize="10" fill="#94a3b8">
          Without
        </text>
        <text x="135" y={baseline + 17} textAnchor="middle" fontSize="10" fill="#94a3b8">
          With
        </text>
      </svg>
    </div>
  );
}

export default function GuidedDemo() {
  const { role, authorised } = useRole();
  const [data, setData] = useState(null);
  const [xExplain, setXExplain] = useState(null);
  const [explainError, setExplainError] = useState(null);
  const [error, setError] = useState(null);
  const [step, setStep] = useState(0);
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(null);
  const [generateError, setGenerateError] = useState(null);
  const [approveError, setApproveError] = useState(null);
  const [resetError, setResetError] = useState(null);
  const [approved, setApproved] = useState(null);
  const [stalePending, setStalePending] = useState(0);
  const generatedRef = useRef(false);
  const initialPendingRef = useRef(null);

  const [demandChange, setDemandChange] = useState(0);
  const [supplierDelay, setSupplierDelay] = useState(0);
  const [whatif, setWhatif] = useState(null);
  const [whatifError, setWhatifError] = useState(null);
  const [whatifBusy, setWhatifBusy] = useState(false);
  const [whatifRetry, setWhatifRetry] = useState(0);
  const whatifRequest = useRef(0);

  const [impact, setImpact] = useState(null);
  const [impactError, setImpactError] = useState(null);
  const [impactBusy, setImpactBusy] = useState(false);

  const loadAll = useCallback(async () => {
    setError(null);
    const [facilities, medicines, predictions, expiryRows, transfers, alerts, audit] =
      await Promise.all([
        apiGet("/facilities"),
        apiGet("/medicines"),
        apiGet("/predictions/stockout"),
        apiGet("/predictions/expiry"),
        apiGet("/transfers"),
        apiGet("/alerts"),
        apiGet("/audit-log?limit=20"),
      ]);

    setData({ facilities, medicines, predictions, expiryRows, transfers, alerts, audit });

    // Proposals that were already pending when the page opened are leftovers
    // from an earlier run, not something this walkthrough generated.
    if (initialPendingRef.current === null) {
      const pendingCount = transfers.filter(
        (transfer) => transfer.status === "PENDING_APPROVAL"
      ).length;
      initialPendingRef.current = pendingCount;
      setStalePending(pendingCount);
    }

    const facilityA = facilities.find((facility) => facility.name === FACILITY_A);
    const medicineX = medicines.find((medicine) => medicine.name === MEDICINE_X);
    if (facilityA && medicineX) {
      try {
        setXExplain(
          await apiGet(`/explain/stockout/${facilityA.id}-${medicineX.id}`)
        );
        setExplainError(null);
      } catch (err) {
        setExplainError(err.message);
      }
    }

    return { facilities, medicines, predictions, expiryRows, transfers, alerts, audit };
  }, []);

  const loadImpact = useCallback(async () => {
    setImpactBusy(true);
    setImpactError(null);
    try {
      setImpact(await apiGet("/impact"));
    } catch (err) {
      setImpactError(err.message);
    } finally {
      setImpactBusy(false);
    }
  }, []);

  useEffect(() => {
    loadAll().catch((err) => setError(err.message));
    loadImpact();
  }, [loadAll, loadImpact]);

  // What-if simulation, debounced so a slider drag sends one request.
  useEffect(() => {
    const request = ++whatifRequest.current;
    setWhatifBusy(true);
    const timer = setTimeout(async () => {
      try {
        const result = await apiSend("/whatif", {
          method: "POST",
          body: {
            demand_change_percent: Number(demandChange),
            supplier_delay_days: Number(supplierDelay),
          },
        });
        if (whatifRequest.current === request) {
          setWhatif(result);
          setWhatifError(null);
        }
      } catch (err) {
        if (whatifRequest.current === request) {
          setWhatifError(err.message);
        }
      } finally {
        if (whatifRequest.current === request) {
          setWhatifBusy(false);
        }
      }
    }, 400);
    return () => clearTimeout(timer);
  }, [demandChange, supplierDelay, whatifRetry]);

  const view = useMemo(() => {
    if (!data) return null;
    const facilityId = (name) => data.facilities.find((item) => item.name === name)?.id;
    const medicineId = (name) => data.medicines.find((item) => item.name === name)?.id;
    const aId = facilityId(FACILITY_A);
    const bId = facilityId(FACILITY_B);
    const cId = facilityId(FACILITY_C);
    const xId = medicineId(MEDICINE_X);
    const yId = medicineId(MEDICINE_Y);
    const zId = medicineId(MEDICINE_Z);

    const pair = (fid, mid) =>
      data.predictions.find(
        (prediction) =>
          prediction.facility_id === fid && prediction.medicine_id === mid
      );

    const shortages = data.predictions
      .filter(
        (prediction) =>
          [xId, yId, zId].includes(prediction.medicine_id) &&
          (prediction.will_run_out_before_replenishment ||
            ["CRITICAL", "HIGH"].includes(prediction.risk_level))
      )
      .sort(
        (left, right) =>
          (RISK_ORDER[left.risk_level] ?? 9) -
            (RISK_ORDER[right.risk_level] ?? 9) ||
          (left.days_until_stockout ?? Infinity) -
            (right.days_until_stockout ?? Infinity)
      )
      .map((prediction) => ({
        fac: prediction.facility_name,
        med: prediction.medicine_name,
        prediction,
      }));

    const pending = data.transfers.filter(
      (transfer) => transfer.status === "PENDING_APPROVAL"
    );
    const xTransfer = pending.find(
      (transfer) =>
        transfer.medicine_id === xId && transfer.to_facility_id === aId
    );
    const demoProposals = pending.filter((transfer) =>
      [xId, yId, zId].includes(transfer.medicine_id)
    );

    const xWasteRows = data.expiryRows
      .filter(
        (row) =>
          row.facility_id === bId &&
          row.medicine_id === xId &&
          row.expected_wastage_units > 0
      )
      .sort((left, right) => left.days_to_expiry - right.days_to_expiry);

    const demoMedicineIds = [xId, yId, zId].filter(Boolean);
    const latestApprovedDemo = [...data.transfers]
      .filter(
        (transfer) =>
          transfer.status === "APPROVED" &&
          demoMedicineIds.includes(transfer.medicine_id)
      )
      .sort(
        (left, right) =>
          new Date(right.decided_at ?? 0) - new Date(left.decided_at ?? 0)
      )[0];

    const declineMap = new Map();
    data.alerts.forEach((alert) => {
      (alert.donor_declines ?? []).forEach((decline) => {
        const key = `${alert.facility_id}-${alert.medicine_id}-${decline.facility_id}`;
        if (!declineMap.has(key)) {
          declineMap.set(key, {
            ...decline,
            shortage: `${alert.facility_name} · ${alert.medicine_name}`,
          });
        }
      });
    });

    const xPrediction = pair(aId, xId);
    const donorPrediction = xTransfer
      ? pair(xTransfer.from_facility_id, xId)
      : null;
    const donorCoverAfter =
      donorPrediction && donorPrediction.daily_demand > 0
        ? (donorPrediction.current_stock - xTransfer.quantity) /
          donorPrediction.daily_demand
        : null;
    const xBatchRow = xTransfer
      ? data.expiryRows.find((row) => row.batch_id === xTransfer.batch_id)
      : null;

    return {
      aId,
      bId,
      cId,
      xId,
      yId,
      zId,
      pair,
      shortages,
      pending,
      xTransfer,
      demoProposals,
      xWasteRows,
      bowringWaste: wastageFor(data.expiryRows, bId, xId),
      bowringStock: pair(bId, xId)?.current_stock ?? null,
      latestApprovedDemo,
      declines: [...declineMap.values()],
      xPrediction,
      donorPrediction,
      donorCoverAfter,
      xBatchRow,
    };
  }, [data]);

  async function ensureProposals() {
    if (generatedRef.current) return;
    if (data?.transfers.some((transfer) => transfer.status === "PENDING_APPROVAL")) {
      generatedRef.current = true;
      return;
    }
    generatedRef.current = true;
    setBusy("generate");
    setGenerateError(null);
    try {
      await apiSend("/transfers/generate");
      await loadAll();
    } catch (err) {
      generatedRef.current = false;
      setGenerateError(err.message);
    } finally {
      setBusy(null);
    }
  }

  useEffect(() => {
    if ((step === 3 || step === 4) && data && view) {
      ensureProposals();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, data, view]);

  async function retryExplain() {
    const facilityA = data?.facilities.find((item) => item.name === FACILITY_A);
    const medicineX = data?.medicines.find((item) => item.name === MEDICINE_X);
    if (!facilityA || !medicineX) return;
    setExplainError(null);
    try {
      setXExplain(
        await apiGet(`/explain/stockout/${facilityA.id}-${medicineX.id}`)
      );
    } catch (err) {
      setExplainError(err.message);
    }
  }

  async function approveTransfer() {
    if (!view?.xTransfer || !authorised) return;
    setBusy("approve");
    setApproveError(null);
    setMessage(null);
    const coverBefore = view.xPrediction?.days_until_stockout ?? null;
    const riskBefore = view.xPrediction?.risk_level ?? null;
    const wasteBefore = view.bowringWaste;
    try {
      const transfer = await apiSend(
        `/transfers/${view.xTransfer.id}/approve`,
        { role }
      );
      const fresh = await loadAll();
      const after = fresh.predictions.find(
        (prediction) =>
          prediction.facility_id === transfer.to_facility_id &&
          prediction.medicine_id === transfer.medicine_id
      );
      setApproved({
        transfer,
        coverBefore,
        coverAfter: after?.days_until_stockout ?? null,
        riskBefore,
        riskAfter: after?.risk_level ?? null,
        wasteBefore,
        wasteAfter: wastageFor(
          fresh.expiryRows,
          transfer.from_facility_id,
          transfer.medicine_id
        ),
        needsOrder: after?.will_run_out_before_replenishment ?? null,
        leadTimeDays: after?.lead_time_days ?? null,
      });
      setMessage(
        `Approved: ${fmtInt(transfer.quantity)} units of ${transfer.medicine} moved from ${
          transfer.from_facility
        } to ${transfer.to_facility}. ${transfer.to_facility} now has ${fmtDecimal(
          after?.days_until_stockout,
          1
        )} days of cover (${after?.risk_level ?? "—"} risk).`
      );
      loadImpact();
    } catch (err) {
      setApproveError(err.message);
    } finally {
      setBusy(null);
    }
  }

  async function resetDemo() {
    if (!authorised) return;
    setBusy("reset");
    setResetError(null);
    setMessage(null);
    try {
      await apiSend("/demo/reset", { role });
      generatedRef.current = false;
      initialPendingRef.current = 0;
      setStalePending(0);
      setApproved(null);
      setStep(0);
      setGenerateError(null);
      setApproveError(null);
      await loadAll();
      loadImpact();
      setMessage("Demo reset: the clean seeded dataset is back and no decisions are recorded.");
    } catch (err) {
      setResetError(err.message);
    } finally {
      setBusy(null);
    }
  }

  if (error) {
    return (
      <ErrorBox
        message={error}
        onRetry={() => {
          loadAll().catch((err) => setError(err.message));
          loadImpact();
        }}
      />
    );
  }
  if (!data || !view) return <Loading />;

  const progress = Math.round(((step + 1) / STEPS.length) * 100);
  const riskBadge = (risk) =>
    risk ? <Badge tone={RISK_TONES[risk] ?? "slate"}>{risk}</Badge> : null;

  const xLimits = xExplain?.facts ?? {};
  const ruleTransfer = view.xTransfer ?? approved?.transfer ?? null;
  const rules = [];
  if (ruleTransfer) {
    const batchRow = view.xBatchRow ?? null;
    const donor = view.donorPrediction;
    const safetyDays = xLimits.safety_stock_days;
    const maxKm = xLimits.max_delivery_km;
    const maxUnits = xLimits.max_transfer_units;
    rules.push({
      label: "Distance within the delivery limit",
      pass: maxKm !== undefined && ruleTransfer.distance_km <= maxKm,
      detail: `${fmtDecimal(ruleTransfer.distance_km, 1)} km trip against a ${fmtDecimal(
        maxKm,
        0
      )} km limit`,
    });
    rules.push({
      label: "Stock survives the journey",
      pass:
        batchRow !== null &&
        batchRow.days_to_expiry * 24 >= ruleTransfer.eta_hours,
      detail: batchRow
        ? `Batch ${batchRow.batch_number} expires in ${batchRow.days_to_expiry} days; delivery takes ${fmtDecimal(
            ruleTransfer.eta_hours,
            1
          )} h`
        : "The batch behind this proposal is no longer in the expiry projection",
    });
    rules.push({
      label: "Donor keeps its safety stock",
      pass:
        safetyDays !== undefined &&
        donor &&
        donor.daily_demand > 0 &&
        (donor.current_stock - ruleTransfer.quantity) / donor.daily_demand >=
          safetyDays,
      detail:
        donor && donor.daily_demand > 0
          ? `${fmtDecimal(
              (donor.current_stock - ruleTransfer.quantity) / donor.daily_demand,
              1
            )} days left at ${donor.facility_name} against ${fmtDecimal(
              safetyDays,
              0
            )} safety days`
          : "Donor demand is not available",
    });
    rules.push({
      label: "Within the transport limit",
      pass:
        maxUnits !== undefined && ruleTransfer.quantity <= maxUnits,
      detail: `${fmtInt(ruleTransfer.quantity)} units against a ${fmtInt(
        maxUnits
      )}-unit cap`,
    });
  }

  const approvedTransfer = approved?.transfer ?? view.latestApprovedDemo ?? null;
  const latestApproved = view.latestApprovedDemo;
  const latestApprovedPrediction = latestApproved
    ? view.pair(latestApproved.to_facility_id, latestApproved.medicine_id)
    : null;
  const latestApprovedWaste = latestApproved
    ? wastageFor(
        data.expiryRows,
        latestApproved.from_facility_id,
        latestApproved.medicine_id
      )
    : null;
  const auditEntry = approvedTransfer
    ? data.audit.find(
        (entry) => entry.details?.transfer_id === approvedTransfer.id
      )
    : null;

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Guided demo</h2>
          <p className="mt-1 text-sm text-slate-500">
            Seven steps from the problem statement to an approved transfer. Every number below is
            read live from the API.
          </p>
        </div>
        <button
          onClick={resetDemo}
          disabled={!authorised || busy === "reset"}
          title={
            authorised
              ? "Rebuild the clean seeded dataset"
              : "Switch the role to Authorised Personnel to reset the demo"
          }
          className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {busy === "reset" ? "Resetting…" : "Reset demo"}
        </button>
      </section>

      {stalePending > 0 ? (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 px-5 py-4 text-sm text-amber-900">
          <p className="font-semibold">
            This page found {fmtInt(stalePending)} pending transfer proposal
            {stalePending === 1 ? "" : "s"} from an earlier demo run.
          </p>
          <p className="mt-1">
            The Amoxicillin walkthrough starts from a clean dataset, so these old proposals would
            stop the matcher from creating the one the demo needs. Reset the demo to clear them and
            start at step 1.
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button
              onClick={resetDemo}
              disabled={!authorised || busy === "reset"}
              className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {busy === "reset" ? "Resetting…" : "Reset demo"}
            </button>
            {!authorised ? (
              <span className="text-xs text-amber-800">
                Switch the role selector to Authorised Personnel to reset.
              </span>
            ) : null}
          </div>
        </div>
      ) : null}

      {message ? (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50 px-5 py-3 text-sm font-medium text-emerald-800">
          {message}
        </div>
      ) : null}
      {resetError ? <ErrorBox message={resetError} onRetry={resetDemo} /> : null}

      <section className="card p-5">
        <div className="flex items-center justify-between text-xs font-medium text-slate-500">
          <span>
            Step {step + 1} of {STEPS.length}
          </span>
          <span>{progress}% complete</span>
        </div>
        <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100">
          <div
            className="h-2 rounded-full bg-brand-600 transition-all"
            style={{ width: `${progress}%` }}
            role="progressbar"
            aria-valuenow={progress}
            aria-valuemin={0}
            aria-valuemax={100}
          />
        </div>

        <div className="mt-5">
          <h3 className="text-lg font-bold text-slate-900">
            Step {step + 1} · {STEPS[step].title}
          </h3>
          <p className="mt-1 text-sm text-slate-500">{STEPS[step].blurb}</p>
        </div>

        <div className="mt-5">
          {step === 0 ? (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
                    <th className="px-3 py-3 text-left font-semibold">Medicine</th>
                    <th className="px-3 py-3 text-center font-semibold">A · Victoria</th>
                    <th className="px-3 py-3 text-center font-semibold">B · Bowring</th>
                    <th className="px-3 py-3 text-center font-semibold">C · St. John&apos;s</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {[
                    { key: "X", name: MEDICINE_X, id: view.xId },
                    { key: "Y", name: MEDICINE_Y, id: view.yId },
                    { key: "Z", name: MEDICINE_Z, id: view.zId },
                  ].map((medicine) => (
                    <tr key={medicine.key}>
                      <td className="px-3 py-4">
                        <p className="font-semibold text-slate-900">
                          {medicine.key} · {medicine.name}
                        </p>
                      </td>
                      {[view.aId, view.bId, view.cId].map((facilityId) => {
                        const prediction = view.pair(facilityId, medicine.id);
                        return (
                          <td key={facilityId} className="px-3 py-4 text-center">
                            {prediction ? (
                              <>
                                <p className="font-semibold tabular-nums text-slate-900">
                                  {fmtInt(prediction.current_stock)} units
                                </p>
                                <p className="text-xs text-slate-500">
                                  {fmtDecimal(prediction.days_until_stockout, 1)} days of cover
                                </p>
                                <div className="mt-1">{riskBadge(prediction.risk_level)}</div>
                              </>
                            ) : (
                              <span className="text-slate-400">—</span>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {step === 1 ? (
            <div className="space-y-4">
              {view.xPrediction ? (
                <div className="rounded-xl border border-red-200 bg-red-50 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-xs font-medium text-red-700">{FACILITY_A}</p>
                      <h4 className="text-base font-semibold text-red-900">{MEDICINE_X}</h4>
                      <p className="mt-1 text-sm text-red-800">
                        {fmtInt(view.xPrediction.current_stock)} units left — about{" "}
                        {fmtDecimal(view.xPrediction.days_until_stockout, 1)} days at{" "}
                        {fmtDecimal(view.xPrediction.daily_demand, 2)} units a day. A supplier
                        delivery takes {view.xPrediction.lead_time_days} days.
                      </p>
                    </div>
                    {riskBadge(view.xPrediction.risk_level)}
                  </div>
                  <div className="mt-3">
                    <StockoutChart row={view.xPrediction} />
                  </div>
                </div>
              ) : (
                <p className="text-sm text-slate-500">No prediction for {MEDICINE_X} at {FACILITY_A}.</p>
              )}

              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="min-w-full text-sm">
                  <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                    <tr>
                      <th className="px-4 py-3 text-left font-semibold">Shortage</th>
                      <th className="px-4 py-3 text-left font-semibold">Medicine</th>
                      <th className="px-4 py-3 text-right font-semibold">Stock</th>
                      <th className="px-4 py-3 text-right font-semibold">Days of cover</th>
                      <th className="px-4 py-3 text-left font-semibold">Risk</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {view.shortages.map((item) => (
                      <tr key={`${item.fac}-${item.med}`}>
                        <td className="px-4 py-3 text-slate-700">{item.fac}</td>
                        <td className="px-4 py-3 font-medium text-slate-900">{item.med}</td>
                        <td className="px-4 py-3 text-right tabular-nums">
                          {fmtInt(item.prediction.current_stock)}
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums">
                          {fmtDecimal(item.prediction.days_until_stockout, 1)} d
                        </td>
                        <td className="px-4 py-3">{riskBadge(item.prediction.risk_level)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          {step === 2 ? (
            <div className="space-y-4">
              <div className="rounded-xl bg-amber-50 p-4 text-sm text-amber-900">
                {fmtInt(view.bowringStock)} units of {MEDICINE_X} sit at {FACILITY_B} with enough
                cover for its own demand, but{" "}
                <strong>{fmtDecimal(view.bowringWaste, 1)} units</strong> (worth{" "}
                {fmtCurrency(view.xWasteRows.reduce((sum, row) => sum + row.wastage_value, 0))})
                will expire unused.
              </div>

              {view.xWasteRows.length === 0 ? (
                <p className="text-sm text-slate-500">
                  No Amoxicillin waste is projected at {FACILITY_B} right now.
                </p>
              ) : (
                <div className="overflow-x-auto rounded-xl border border-slate-200">
                  <table className="min-w-full text-sm">
                    <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                      <tr>
                        <th className="px-4 py-3 text-left font-semibold">Batch</th>
                        <th className="px-4 py-3 text-right font-semibold">Units</th>
                        <th className="px-4 py-3 text-left font-semibold">Expiry date</th>
                        <th className="px-4 py-3 text-right font-semibold">Days left</th>
                        <th className="px-4 py-3 text-right font-semibold">Expires unused</th>
                        <th className="px-4 py-3 text-right font-semibold">Value</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {view.xWasteRows.map((row) => (
                        <tr key={row.batch_id}>
                          <td className="px-4 py-3 font-mono text-xs text-slate-700">
                            {row.batch_number}
                          </td>
                          <td className="px-4 py-3 text-right tabular-nums">{fmtInt(row.quantity)}</td>
                          <td className="px-4 py-3 text-slate-700">{fmtDate(row.expiry_date)}</td>
                          <td className="px-4 py-3 text-right tabular-nums">{row.days_to_expiry}</td>
                          <td className="px-4 py-3 text-right font-semibold tabular-nums text-red-700">
                            {fmtDecimal(row.expected_wastage_units, 1)}
                          </td>
                          <td className="px-4 py-3 text-right tabular-nums text-slate-600">
                            {fmtCurrency(row.wastage_value)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ) : null}

          {step === 3 ? (
            <div className="space-y-4">
              {generateError ? (
                <ErrorBox message={generateError} onRetry={ensureProposals} />
              ) : null}
              {explainError && !xExplain ? (
                <ErrorBox message={explainError} onRetry={retryExplain} />
              ) : null}

              {!ruleTransfer ? (
                <p className="text-sm text-slate-500">
                  {busy === "generate"
                    ? "Matching every shortage against live donors…"
                    : "No transfer proposal exists for Amoxicillin yet, so there is no donor match to check."}
                </p>
              ) : (
                <>
                  <p className="text-sm text-slate-600">
                    Real match:{" "}
                    <strong>{ruleTransfer.from_facility}</strong> can spare{" "}
                    {fmtInt(ruleTransfer.quantity)} units for{" "}
                    <strong>{ruleTransfer.to_facility}</strong>. Each rule is checked against the
                    live proposal and the matching engine&apos;s own limits.
                  </p>
                  <div className="grid gap-3 sm:grid-cols-2">
                    {rules.map((rule) => (
                      <div
                        key={rule.label}
                        className={`rounded-xl border p-3 ${
                          rule.pass
                            ? "border-emerald-200 bg-emerald-50"
                            : "border-red-200 bg-red-50"
                        }`}
                      >
                        <div className="flex items-start gap-2">
                          <span
                            className={`mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full text-sm font-bold ${
                              rule.pass
                                ? "bg-emerald-600 text-white"
                                : "bg-red-600 text-white"
                            }`}
                            aria-label={rule.pass ? "Passed" : "Failed"}
                          >
                            {rule.pass ? "✓" : "✕"}
                          </span>
                          <div>
                            <p className="text-sm font-semibold text-slate-800">{rule.label}</p>
                            <p className="mt-0.5 text-xs text-slate-600">{rule.detail}</p>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                  {ruleTransfer.reason.toLowerCase().includes("expire") ? (
                    <p className="text-xs text-slate-500">
                      This is an expiry-saving transfer: the safety-stock line can be crossed
                      because these units would otherwise be thrown away at the donor.
                    </p>
                  ) : null}
                </>
              )}

              <div>
                <h4 className="text-sm font-semibold text-slate-900">
                  Donors the matcher declined
                </h4>
                <p className="text-xs text-slate-500">
                  Real decline reasons for other shortages across the network.
                </p>
                {view.declines.length === 0 ? (
                  <p className="mt-2 text-sm text-slate-500">
                    No candidate donor was rejected — every current shortage has a workable match.
                  </p>
                ) : (
                  <ul className="mt-2 space-y-1 text-sm text-slate-600">
                    {view.declines.slice(0, 6).map((decline) => (
                      <li key={`${decline.shortage}-${decline.facility_id}`}>
                        <span className="font-medium text-slate-800">{decline.facility_name}</span>{" "}
                        for {decline.shortage}:{" "}
                        {DECLINE_LABELS[decline.reason] ?? decline.reason} (
                        {fmtDecimal(decline.distance_km, 1)} km,{" "}
                        {fmtDecimal(decline.days_of_cover, 1)} days of cover)
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          ) : null}

          {step === 4 ? (
            <div className="space-y-4">
              {generateError ? (
                <ErrorBox message={generateError} onRetry={ensureProposals} />
              ) : null}
              {view.demoProposals.length === 0 ? (
                <p className="text-sm text-slate-500">
                  {busy === "generate"
                    ? "Generating proposals from the live donor matches…"
                    : "No pending proposals for X, Y or Z right now."}
                </p>
              ) : (
                <div className="grid gap-4 lg:grid-cols-2">
                  {view.demoProposals.map((transfer) => (
                    <article key={transfer.id} className="rounded-xl border border-slate-200 p-4">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <p className="text-xs font-medium text-slate-500">{transfer.medicine}</p>
                          <h4 className="text-sm font-semibold text-slate-900">
                            {transfer.from_facility}{" "}
                            <span className="text-slate-400">→</span>{" "}
                            {transfer.to_facility}
                          </h4>
                        </div>
                        <Badge tone={PRIORITY_TONES[transfer.priority] ?? "slate"}>
                          {transfer.priority}
                        </Badge>
                      </div>
                      <p className="mt-2 text-xl font-bold text-slate-900">
                        {fmtInt(transfer.quantity)}{" "}
                        <span className="text-sm font-medium text-slate-500">units</span>
                      </p>
                      <p className="text-xs text-slate-500">
                        {fmtDecimal(transfer.distance_km, 1)} km ·{" "}
                        {fmtDecimal(transfer.eta_hours, 1)} h in transit · batch{" "}
                        <span className="font-mono">{transfer.batch}</span>
                      </p>
                      <p className="mt-3 text-sm leading-relaxed text-slate-600">
                        {transfer.reason}
                      </p>
                    </article>
                  ))}
                </div>
              )}
            </div>
          ) : null}

          {step === 5 ? (
            <div className="space-y-4">
              {approveError ? <ErrorBox message={approveError} onRetry={approveTransfer} /> : null}

              {view.xTransfer ? (
                <div className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-xs font-medium text-slate-500">{MEDICINE_X}</p>
                      <h4 className="text-sm font-semibold text-slate-900">
                        {view.xTransfer.from_facility}{" "}
                        <span className="text-slate-400">→</span>{" "}
                        {view.xTransfer.to_facility}
                      </h4>
                      <p className="mt-1 text-xs text-slate-500">
                        {fmtInt(view.xTransfer.quantity)} units ·{" "}
                        {fmtDecimal(view.xTransfer.distance_km, 1)} km ·{" "}
                        {fmtDecimal(view.xTransfer.eta_hours, 1)} h
                      </p>
                    </div>
                    <Badge tone={PRIORITY_TONES[view.xTransfer.priority] ?? "slate"}>
                      {view.xTransfer.priority}
                    </Badge>
                  </div>
                  <p className="mt-3 text-sm text-slate-600">{view.xTransfer.reason}</p>

                  <div className="mt-4 flex flex-wrap items-center gap-3">
                    <button
                      onClick={approveTransfer}
                      disabled={!authorised || busy === "approve"}
                      className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {busy === "approve" ? "Approving…" : "Approve transfer"}
                    </button>
                    <span className="text-xs text-slate-500">
                      Approving moves the stock and writes an audit entry.
                    </span>
                  </div>

                  {!authorised ? (
                    <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
                      You are acting as Viewer. Switch the role selector at the bottom of the
                      sidebar to Authorised Personnel to approve.
                    </p>
                  ) : null}
                </div>
              ) : approvedTransfer ? (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800">
                  This transfer is already approved. Continue to the result, or reset the demo to
                  run it again.
                </div>
              ) : (
                <p className="text-sm text-slate-500">
                  No Amoxicillin proposal is waiting for approval. Go back to step 4 so the matcher
                  can create one.
                </p>
              )}
            </div>
          ) : null}

          {step === 6 ? (
            <div className="space-y-4">
              {approved ? (
                <>
                  <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4">
                    <h4 className="text-sm font-semibold text-emerald-900">
                      Transfer approved
                    </h4>
                    <p className="mt-1 text-sm text-emerald-800">
                      {fmtInt(approved.transfer.quantity)} units of{" "}
                      {approved.transfer.medicine} moved from {approved.transfer.from_facility} to{" "}
                      {approved.transfer.to_facility}.
                    </p>
                  </div>

                  <div className="grid gap-4 lg:grid-cols-3">
                    <div className="rounded-xl border border-slate-200 p-4">
                      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                        Approved shortage
                      </p>
                      <p className="mt-1 text-sm font-semibold text-slate-900">
                        {approved.transfer.to_facility} · {approved.transfer.medicine}
                      </p>
                      <p className="mt-2 text-sm text-slate-600">
                        Cover: {fmtDecimal(approved.coverBefore, 1)} d{" "}
                        <span className="text-slate-400">→</span>{" "}
                        <strong>{fmtDecimal(approved.coverAfter, 1)} d</strong>
                      </p>
                      <div className="mt-2 flex items-center gap-2">
                        {riskBadge(approved.riskBefore)}
                        <span className="text-slate-400">→</span>
                        {riskBadge(approved.riskAfter)}
                      </div>
                      {approved.needsOrder === true ? (
                        <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
                          Partly fixed: {fmtDecimal(approved.coverAfter, 1)} days of cover is still
                          less than the {approved.leadTimeDays}-day supplier lead time, so a supplier
                          order is needed for the rest of this shortage.
                        </p>
                      ) : approved.needsOrder === false ? (
                        <p className="mt-3 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                          Fully fixed by this transfer: cover now lasts past the{" "}
                          {approved.leadTimeDays}-day supplier lead time, so no supplier order is
                          needed for this shortage.
                        </p>
                      ) : null}
                    </div>

                    <div className="rounded-xl border border-slate-200 p-4">
                      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                        {FACILITY_B} waste
                      </p>
                      <p className="mt-1 text-sm text-slate-600">{MEDICINE_X} expected to expire</p>
                      <p className="mt-2 text-sm text-slate-600">
                        {fmtDecimal(approved.wasteBefore, 1)} units{" "}
                        <span className="text-slate-400">→</span>{" "}
                        <strong>{fmtDecimal(approved.wasteAfter, 1)} units</strong>
                      </p>
                      <p className="mt-1 text-xs text-slate-500">
                        Saved {fmtDecimal(Math.max(0, approved.wasteBefore - approved.wasteAfter), 1)}{" "}
                        units from expiry.
                      </p>
                    </div>

                    <div className="rounded-xl border border-slate-200 p-4">
                      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                        Audit log entry
                      </p>
                      {auditEntry ? (
                        <>
                          <p className="mt-1 text-sm font-semibold text-slate-900">
                            {auditEntry.action} · {auditEntry.actor}
                          </p>
                          <p className="mt-1 text-sm text-slate-600">{auditEntry.summary}</p>
                          <p className="mt-2 text-xs text-slate-500">
                            {fmtDateTime(auditEntry.time)}
                          </p>
                        </>
                      ) : (
                        <p className="mt-1 text-sm text-slate-500">
                          No audit entry is visible yet; refetching the log usually catches it.
                        </p>
                      )}
                    </div>
                  </div>
                </>
              ) : latestApproved ? (
                <div className="space-y-3">
                  <div className="rounded-xl border border-slate-200 p-4">
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Latest approved transfer
                    </p>
                    <p className="mt-1 text-sm font-semibold text-slate-900">
                      {fmtInt(latestApproved.quantity)} units of{" "}
                      {latestApproved.medicine} moved from{" "}
                      {latestApproved.from_facility} to{" "}
                      {latestApproved.to_facility}.
                    </p>
                    <p className="mt-2 text-sm text-slate-600">
                      {latestApproved.to_facility} now has{" "}
                      {fmtDecimal(latestApprovedPrediction?.days_until_stockout, 1)} days of
                      cover ({latestApprovedPrediction?.risk_level ?? "—"}) and{" "}
                      {latestApproved.from_facility} is projected to waste{" "}
                      {fmtDecimal(latestApprovedWaste, 1)} units.
                    </p>
                  </div>
                  {latestApprovedPrediction ? (
                    <p
                      className={`rounded-lg px-3 py-2 text-xs ${
                        latestApprovedPrediction.will_run_out_before_replenishment
                          ? "bg-amber-50 text-amber-800"
                          : "bg-emerald-50 text-emerald-800"
                      }`}
                    >
                      {latestApprovedPrediction.will_run_out_before_replenishment
                        ? `Partly fixed: ${fmtDecimal(
                            latestApprovedPrediction.days_until_stockout,
                            1
                          )} days of cover is still less than the ${
                            latestApprovedPrediction.lead_time_days
                          }-day supplier lead time, so a supplier order is needed for the rest of this shortage.`
                        : `Fully fixed: cover now lasts past the ${
                            latestApprovedPrediction.lead_time_days
                          }-day supplier lead time, so no supplier order is needed for this shortage.`}
                    </p>
                  ) : null}
                </div>
              ) : (
                <p className="text-sm text-slate-500">
                  Nothing has been approved yet. Approve a transfer on the Redistribution page
                  (or use step 6 here) with Authorised Personnel to see the result.
                </p>
              )}
            </div>
          ) : null}
        </div>

        <div className="mt-6 flex items-center justify-between border-t border-slate-200 pt-4">
          <button
            onClick={() => setStep((current) => Math.max(0, current - 1))}
            disabled={step === 0}
            className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Back
          </button>
          <button
            onClick={() => setStep((current) => Math.min(STEPS.length - 1, current + 1))}
            disabled={step === STEPS.length - 1}
            className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Next
          </button>
        </div>
      </section>

      <section className="card p-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">What if…?</h3>
            <p className="text-xs text-slate-500">
              Move demand or stretch the supplier lead time; the simulation re-runs on a private
              copy of the database.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((preset) => (
              <button
                key={preset.label}
                onClick={() => {
                  setDemandChange(preset.demand);
                  setSupplierDelay(preset.delay);
                }}
                className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                {preset.label}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <label className="block text-sm">
            <span className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-slate-500">
              Demand change
              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">
                {demandChange > 0 ? "+" : ""}
                {demandChange}%
              </span>
            </span>
            <input
              type="range"
              min={-50}
              max={200}
              step={10}
              value={demandChange}
              onChange={(event) => setDemandChange(Number(event.target.value))}
              className="mt-2 w-full accent-brand-600"
            />
          </label>
          <label className="block text-sm">
            <span className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-slate-500">
              Supplier delay
              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">
                {supplierDelay} days
              </span>
            </span>
            <input
              type="range"
              min={0}
              max={14}
              step={1}
              value={supplierDelay}
              onChange={(event) => setSupplierDelay(Number(event.target.value))}
              className="mt-2 w-full accent-brand-600"
            />
          </label>
        </div>

        {whatifError ? (
          <div className="mt-4">
            <ErrorBox
              message={whatifError}
              onRetry={() => setWhatifRetry((count) => count + 1)}
            />
          </div>
        ) : !whatif ? (
          <p className="mt-4 text-sm text-slate-500">
            {whatifBusy ? "Simulating…" : "No simulation yet."}
          </p>
        ) : (
          <div className="mt-4 space-y-4">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Metric
                label="Critical shortages"
                before={whatif.critical_shortages_before}
                after={whatif.critical_shortages_after}
              />
              <Metric
                label="High risk"
                before={whatif.high_shortages_before}
                after={whatif.high_shortages_after}
              />
              <Metric
                label="Before delivery"
                before={whatif.runs_out_before_delivery_before}
                after={whatif.runs_out_before_delivery_after}
              />
              <Metric
                label="Wastage value"
                before={whatif.expected_wastage_value_before}
                after={whatif.expected_wastage_value_after}
                format={fmtCurrency}
              />
            </div>

            <p className="text-sm text-slate-600">
              Transfers proposed: <strong>{fmtInt(whatif.transfers_proposed)}</strong> · Supplier
              orders proposed: <strong>{fmtInt(whatif.procurement_orders_proposed)}</strong>
              {whatifBusy ? <span className="ml-2 text-xs text-slate-400">Recalculating…</span> : null}
            </p>

            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Pairs whose risk changed ({whatif.risk_changes.length})
              </h4>
              {whatif.risk_changes.length === 0 ? (
                <p className="mt-1 text-sm text-slate-500">No risk levels changed.</p>
              ) : (
                <ul className="mt-2 grid gap-2 sm:grid-cols-2">
                  {whatif.risk_changes.slice(0, 6).map((change) => (
                    <li
                      key={`${change.facility_id}-${change.medicine_id}`}
                      className="rounded-xl bg-slate-50 px-3 py-2 text-sm"
                    >
                      <p className="font-medium text-slate-800">
                        {change.facility_name} · {change.medicine_name}
                      </p>
                      <div className="mt-1 flex items-center gap-2 text-xs">
                        {riskBadge(change.old_risk)}
                        <span className="text-slate-400">→</span>
                        {riskBadge(change.new_risk)}
                        <span className="text-slate-500">
                          {fmtDecimal(change.days_before, 1)} → {fmtDecimal(change.days_after, 1)} days
                        </span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <p className="text-xs italic text-slate-500">This is a simulation. Nothing is saved.</p>
          </div>
        )}
      </section>

      <section className="card p-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Before vs after</h3>
            <p className="text-xs text-slate-500">
              Live comparison of the network without and with every current proposal applied.
            </p>
          </div>
          {impactBusy ? <span className="text-xs text-slate-400">Refreshing…</span> : null}
        </div>

        {impactError ? (
          <div className="mt-3">
            <ErrorBox message={impactError} onRetry={loadImpact} />
          </div>
        ) : !impact ? (
          <p className="mt-3 text-sm text-slate-500">Loading the before/after comparison…</p>
        ) : (
          <div className="mt-3 space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <BarPair
                title="Pre-delivery stockouts"
                before={impact.without_platform.stockouts}
                after={impact.with_platform.stockouts}
                format={fmtInt}
              />
              <BarPair
                title="Wastage value"
                before={impact.without_platform.wastage_value}
                after={impact.with_platform.wastage_value}
                format={fmtCurrency}
              />
            </div>
            <p className="rounded-xl bg-brand-50 px-4 py-3 text-sm leading-relaxed text-brand-900">
              {impact.summary}
            </p>
            <p className="text-xs text-slate-500">
              {fmtInt(impact.difference.stockouts_avoided)} stockouts avoided ·{" "}
              {fmtCurrency(impact.difference.wastage_value_saved)} saved from expiry ·{" "}
              {fmtInt(impact.pending_transfers_applied)} transfers would move stock.
            </p>
          </div>
        )}
      </section>
    </div>
  );
}
