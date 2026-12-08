import { useCallback, useEffect, useState } from "react";
import { apiGet, fmtCurrency, fmtInt, onDataChanged } from "../api.js";
import { Badge, EmptyState, ErrorBox, Loading, StatCard } from "./Ui.jsx";
import RiskHeatmap from "./RiskHeatmap.jsx";
import ExplanationPanel from "./ExplanationPanel.jsx";

const ALERT_LABELS = {
  stockout_risk: "Stockout risk",
  near_expiry: "Near expiry",
  overstock: "Overstock",
};

const ALERT_TONES = {
  stockout_risk: "red",
  near_expiry: "amber",
  overstock: "sky",
};

const SEVERITY_TONES = {
  critical: "red",
  warning: "amber",
  info: "sky",
};

export default function Overview() {
  const [summary, setSummary] = useState(null);
  const [alerts, setAlerts] = useState([]);
  const [overview, setOverview] = useState(null);
  const [predictions, setPredictions] = useState([]);
  const [expiryRows, setExpiryRows] = useState([]);
  const [error, setError] = useState(null);
  const [explanation, setExplanation] = useState(null);
  const [whyBusy, setWhyBusy] = useState(false);
  const [whyError, setWhyError] = useState(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      // Warm the shared prediction cache with one call, then the other four
      // endpoints reuse it. Firing all five cold calls at once made the page
      // do the same expensive forecast several times in parallel.
      const overviewData = await apiGet("/dashboard/overview");
      const [summaryData, alertData, predictionData, expiryData] =
        await Promise.all([
          apiGet("/summary"),
          apiGet("/alerts"),
          apiGet("/predictions/stockout"),
          apiGet("/predictions/expiry"),
        ]);
      setSummary(summaryData);
      setAlerts(alertData);
      setOverview(overviewData);
      setPredictions(predictionData);
      setExpiryRows(expiryData);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // Approvals on the redistribution and procurement pages refresh these
  // numbers straight away, without a page reload.
  useEffect(() => onDataChanged(load), [load]);

  async function explainKey(kind, key) {
    setWhyBusy(true);
    setWhyError(null);
    setExplanation(null);
    try {
      setExplanation(await apiGet(`/explain/${kind}/${key}`));
    } catch (err) {
      setWhyError(err.message);
    } finally {
      setWhyBusy(false);
    }
  }

  function showAlertWhy(alert) {
    if (alert.type === "near_expiry") {
      const batch = expiryRows
        .filter(
          (row) =>
            row.facility_id === alert.facility_id &&
            row.medicine_id === alert.medicine_id &&
            row.status !== "SAFE"
        )
        .sort((left, right) => left.days_to_expiry - right.days_to_expiry)[0];
      if (batch) {
        explainKey("expiry", batch.batch_id);
        return;
      }
    }
    explainKey("stockout", `${alert.facility_id}-${alert.medicine_id}`);
  }

  if (error) return <ErrorBox message={error} onRetry={load} />;
  if (!summary) return <Loading />;

  const critical = alerts.filter((alert) => alert.severity === "critical");
  const visibleAlerts = alerts.slice(0, 14);

  return (
    <div className="space-y-6">
      <section>
        <h2 className="text-xl font-bold text-slate-900">Network overview</h2>
        <p className="mt-1 text-sm text-slate-500">
          Live picture of stock, consumption and redistribution opportunities across the Bengaluru
          facility network.
        </p>
      </section>

      {whyError ? (
        <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-3 text-sm text-red-700">
          {whyError}
        </div>
      ) : null}

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCard
          label="Facilities"
          value={fmtInt(summary.facilities)}
          hint={`${fmtInt(summary.medicines)} essential medicines tracked`}
        />
        <StatCard
          label="Inventory value"
          value={fmtCurrency(summary.inventory_value)}
          hint={`${fmtInt(summary.total_units)} units in ${fmtInt(summary.inventory_batches)} batches`}
          tone="sky"
        />
        <StatCard
          label="Stockout risks"
          value={fmtInt(summary.stockout_risks)}
          hint="Stock below supplier lead-time cover"
          tone="red"
        />
        <StatCard
          label="Near-expiry stock"
          value={fmtInt(summary.near_expiry_units)}
          hint={`${fmtInt(summary.near_expiry_batches)} batches within 90 days`}
          tone="amber"
        />
        <StatCard
          label="30-day consumption"
          value={fmtInt(summary.consumption_last_30_days)}
          hint={`${fmtInt(summary.overstocked_items)} items overstocked`}
          tone="brand"
        />
      </section>

      {overview ? (
        <section className="grid gap-4 sm:grid-cols-3">
          <StatCard
            label="Pending transfers"
            value={fmtInt(overview.pending_transfers)}
            hint="Awaiting approval on the Redistribution page"
            tone="amber"
          />
          <StatCard
            label="Expected wastage"
            value={`${fmtInt(Math.round(overview.expected_wastage_units))} units`}
            hint={`${fmtCurrency(overview.expected_wastage_value)} will expire unused`}
            tone="red"
          />
          <StatCard
            label="Urgent procurement"
            value={fmtInt(overview.urgent_procurement_orders)}
            hint={`${fmtCurrency(overview.procurement_total_value)} across ${fmtInt(
              overview.procurement_order_count
            )} orders`}
            tone="sky"
          />
        </section>
      ) : null}

      <RiskHeatmap predictions={predictions} onSelect={(prediction) => explainKey("stockout", `${prediction.facility_id}-${prediction.medicine_id}`)} />

      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Supply alerts</h3>
            <p className="text-xs text-slate-500">
              Ranked by severity across all facilities and medicines
            </p>
          </div>
          <div className="flex gap-2">
            <Badge tone="red">{critical.length} critical</Badge>
            <Badge tone="slate">{alerts.length} total</Badge>
          </div>
        </div>

        {visibleAlerts.length === 0 ? (
          <EmptyState>No alerts — every facility has healthy stock cover.</EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-5 py-3 font-semibold">Alert</th>
                  <th className="px-5 py-3 font-semibold">Facility</th>
                  <th className="px-5 py-3 font-semibold">Medicine</th>
                  <th className="px-5 py-3 font-semibold">Units</th>
                  <th className="px-5 py-3 font-semibold">Detail</th>
                  <th className="px-5 py-3 font-semibold" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {visibleAlerts.map((alert) => (
                  <tr key={`${alert.type}-${alert.facility_id}-${alert.medicine_id}`} className="align-top">
                    <td className="px-5 py-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge tone={ALERT_TONES[alert.type] ?? "slate"}>
                          {ALERT_LABELS[alert.type] ?? alert.type}
                        </Badge>
                        <Badge tone={SEVERITY_TONES[alert.severity] ?? "slate"}>{alert.severity}</Badge>
                      </div>
                    </td>
                    <td className="px-5 py-3 text-slate-700">{alert.facility_name}</td>
                    <td className="px-5 py-3 font-medium text-slate-800">{alert.medicine_name}</td>
                    <td className="px-5 py-3 tabular-nums text-slate-700">{fmtInt(alert.quantity)}</td>
                    <td className="max-w-md px-5 py-3 text-slate-500">{alert.message}</td>
                    <td className="px-5 py-3 text-right">
                      <button
                        onClick={() => showAlertWhy(alert)}
                        title="Why did MediSync raise this alert?"
                        className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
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
        {alerts.length > visibleAlerts.length ? (
          <p className="border-t border-slate-100 bg-slate-50 px-5 py-3 text-xs text-slate-500">
            Showing {visibleAlerts.length} of {alerts.length} alerts. Filters and full batch detail are
            on the Inventory tab.
          </p>
        ) : null}
      </section>

      <section className="rounded-2xl border border-brand-200 bg-brand-50 p-5">
        <h3 className="text-sm font-semibold text-brand-800">How MediSync decides</h3>
        <p className="mt-1 text-sm leading-relaxed text-brand-900/80">
          Stock cover is each facility&apos;s current units divided by its 30-day average daily
          consumption. Cover below the supplier lead time raises a stockout risk; near-expiry batches
          inside 90 days are matched against facilities that are about to run out, so stock moves
          between facilities instead of expiring on the shelf.
        </p>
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
