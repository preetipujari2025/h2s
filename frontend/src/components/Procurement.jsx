import { useCallback, useEffect, useState } from "react";
import { apiGet, apiSend, fmtCurrency, fmtDate, fmtDecimal, fmtInt, notifyDataChanged } from "../api.js";
import { Badge, EmptyState, ErrorBox, Loading, StatCard } from "./Ui.jsx";
import { useRole } from "../role.jsx";

const URGENCY_TONES = { URGENT: "red", HIGH: "amber", MEDIUM: "sky", LOW: "green" };

const SOURCE_TONES = {
  "Order from supplier": "brand",
  "Partly covered by transfer, order the rest": "amber",
  "Covered by transfer": "green",
};

export default function Procurement({ focus }) {
  const { role, authorised } = useRole();
  const [recommendations, setRecommendations] = useState(null);
  const [bySupplier, setBySupplier] = useState(null);
  const [error, setError] = useState(null);
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [items, grouped] = await Promise.all([
        apiGet("/procurement/recommendations"),
        apiGet("/procurement/by-supplier"),
      ]);
      setRecommendations(items);
      setBySupplier(grouped);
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
      const created = await apiSend("/procurement/generate");
      await load();
      notifyDataChanged();
      setMessage(`${created.length} draft purchase orders generated for review.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  }

  async function approve(recommendation) {
    setBusy(recommendation.purchase_order_id);
    setMessage(null);
    setError(null);
    try {
      await apiSend(`/procurement/${recommendation.purchase_order_id}/approve`, { role });
      await load();
      notifyDataChanged();
      setMessage(
        `Purchase order approved: ${fmtInt(recommendation.recommended_quantity)} ${recommendation.medicine_name} for ${recommendation.facility_name} (${fmtCurrency(recommendation.estimated_cost)}).`
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  }

  if (error && !recommendations) return <ErrorBox message={error} onRetry={load} />;
  if (!recommendations) return <Loading />;

  const orderable = recommendations.filter((item) => item.recommended_quantity > 0);
  const urgent = orderable.filter((item) => item.urgency === "URGENT");
  const totalValue = orderable.reduce((sum, item) => sum + item.estimated_cost, 0);
  const isFocused = (item) =>
    focus && item.facility_id === focus.facilityId && item.medicine_id === focus.medicineId;

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Procurement</h2>
          <p className="mt-1 text-sm text-slate-500">
            Orders for the gaps redistribution cannot cover, net of stock already promised by
            transfers and approved orders.
          </p>
        </div>
        <button
          onClick={generate}
          disabled={busy === "generate"}
          className="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-brand-700 disabled:opacity-60"
        >
          {busy === "generate" ? "Generating…" : "Generate draft orders"}
        </button>
      </section>

      {message ? (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50 px-5 py-3 text-sm font-medium text-emerald-800">
          {message}
        </div>
      ) : null}
      {error ? <ErrorBox message={error} onRetry={load} /> : null}
      {focus ? (
        <div className="rounded-2xl border border-brand-200 bg-brand-50 px-5 py-3 text-sm text-brand-800">
          Showing the order linked from a declined transfer — the matching row is highlighted below.
        </div>
      ) : null}

      <section className="grid gap-4 sm:grid-cols-3">
        <StatCard
          label="Urgent orders"
          value={fmtInt(urgent.length)}
          hint="Stock runs out before a delivery could arrive"
          tone="red"
        />
        <StatCard
          label="Orders to raise"
          value={fmtInt(orderable.length)}
          hint={`${fmtInt(orderable.reduce((sum, item) => sum + item.recommended_quantity, 0))} units`}
          tone="sky"
        />
        <StatCard
          label="Order value"
          value={fmtCurrency(totalValue)}
          hint={`${fmtInt(bySupplier?.groups?.length ?? 0)} suppliers`}
          tone="brand"
        />
      </section>

      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Recommendations</h3>
            <p className="text-xs text-slate-500">
              Ordered by urgency; approve a draft to send the order to the supplier.
            </p>
          </div>
          <Badge tone="slate">{fmtInt(recommendations.length)} rows</Badge>
        </div>

        {recommendations.length === 0 ? (
          <EmptyState>No procurement recommendations.</EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-5 py-3 font-semibold">Facility / medicine</th>
                  <th className="px-5 py-3 font-semibold">Urgency</th>
                  <th className="px-5 py-3 font-semibold">Cover</th>
                  <th className="px-5 py-3 font-semibold">Order by</th>
                  <th className="px-5 py-3 font-semibold">Arrives</th>
                  <th className="px-5 py-3 font-semibold">Quantity</th>
                  <th className="px-5 py-3 font-semibold">Cost</th>
                  <th className="px-5 py-3 font-semibold">Source</th>
                  <th className="px-5 py-3 font-semibold" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {recommendations.map((item) => {
                  const canApprove = authorised && Boolean(item.purchase_order_id);
                  const disabledReason = !authorised
                    ? "Approving requires Authorised Personnel"
                    : "Generate draft orders first";
                  return (
                    <tr
                      key={`${item.facility_id}-${item.medicine_id}`}
                      className={
                        isFocused(item)
                          ? "bg-brand-50/70 ring-1 ring-inset ring-brand-200"
                          : "hover:bg-slate-50"
                      }
                    >
                      <td className="px-5 py-3">
                        <p className="font-medium text-slate-800">{item.facility_name}</p>
                        <p className="text-xs text-slate-500">{item.medicine_name}</p>
                        <p className="text-xs text-slate-400">{item.supplier}</p>
                      </td>
                      <td className="px-5 py-3">
                        <Badge tone={URGENCY_TONES[item.urgency] ?? "slate"}>{item.urgency}</Badge>
                      </td>
                      <td className="px-5 py-3 tabular-nums text-slate-700">
                        {fmtDecimal(item.days_until_stockout, 1)} d
                        <span className="block text-xs text-slate-400">
                          {fmtInt(item.current_stock)} left
                        </span>
                      </td>
                      <td className="px-5 py-3 text-slate-700">{fmtDate(item.order_by_date)}</td>
                      <td className="px-5 py-3 text-slate-700">
                        {fmtDate(item.expected_arrival_date)}
                      </td>
                      <td className="px-5 py-3 tabular-nums font-semibold text-slate-800">
                        {fmtInt(item.recommended_quantity)}
                      </td>
                      <td className="px-5 py-3 tabular-nums text-slate-700">
                        {fmtCurrency(item.estimated_cost)}
                      </td>
                      <td className="px-5 py-3">
                        <Badge tone={SOURCE_TONES[item.source] ?? "slate"}>{item.source}</Badge>
                        {item.incoming_transfers > 0 ? (
                          <p className="mt-1 text-xs text-slate-400">
                            {fmtInt(item.incoming_transfers)} units inbound
                          </p>
                        ) : null}
                      </td>
                      <td className="px-5 py-3 text-right">
                        <button
                          onClick={() => approve(item)}
                          disabled={
                            !canApprove ||
                            (item.purchase_order_id !== null &&
                              busy === item.purchase_order_id)
                          }
                          title={canApprove ? "Approve this purchase order" : disabledReason}
                          className="rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {item.purchase_order_id !== null &&
                          busy === item.purchase_order_id
                            ? "Working…"
                            : "Approve"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Grouped by supplier</h3>
            <p className="text-xs text-slate-500">
              {fmtInt(bySupplier?.total_quantity ?? 0)} units across{" "}
              {fmtCurrency(bySupplier?.total_value ?? 0)} in supplier orders.
            </p>
          </div>
          <Badge tone="brand">{fmtInt(bySupplier?.groups?.length ?? 0)} suppliers</Badge>
        </div>

        {!bySupplier || bySupplier.groups.length === 0 ? (
          <EmptyState>No supplier groups yet — generate draft orders to see totals.</EmptyState>
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            {bySupplier.groups.map((group) => (
              <article key={group.supplier} className="card p-5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <h4 className="text-sm font-semibold text-slate-900">{group.supplier}</h4>
                  <Badge tone="slate">{fmtInt(group.order_count)} orders</Badge>
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  {fmtInt(group.total_quantity)} units · {fmtCurrency(group.total_value)}
                </p>
                <ul className="mt-3 divide-y divide-slate-100 text-sm">
                  {group.items.map((item) => (
                    <li
                      key={`${item.facility_id}-${item.medicine_id}`}
                      className="flex items-start justify-between gap-3 py-2"
                    >
                      <div>
                        <p className="text-slate-800">{item.medicine_name}</p>
                        <p className="text-xs text-slate-500">{item.facility_name}</p>
                      </div>
                      <div className="text-right">
                        <p className="tabular-nums font-semibold text-slate-800">
                          {fmtInt(item.recommended_quantity)}
                        </p>
                        <p className="text-xs text-slate-500">{fmtCurrency(item.estimated_cost)}</p>
                      </div>
                    </li>
                  ))}
                </ul>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
