import { useCallback, useEffect, useState } from "react";
import { apiGet, fmtCurrency, fmtDate, fmtInt } from "../api.js";
import { Badge, EmptyState, ErrorBox, Loading } from "./Ui.jsx";

function expiryBadge(days) {
  if (days < 0) return <Badge tone="red">Expired</Badge>;
  if (days <= 30) return <Badge tone="red">{days} days</Badge>;
  if (days <= 90) return <Badge tone="amber">{days} days</Badge>;
  return <Badge tone="green">{days} days</Badge>;
}

export default function Inventory() {
  const [facilities, setFacilities] = useState([]);
  const [medicines, setMedicines] = useState([]);
  const [items, setItems] = useState(null);
  const [error, setError] = useState(null);
  const [facilityId, setFacilityId] = useState("");
  const [medicineId, setMedicineId] = useState("");
  const [expiringOnly, setExpiringOnly] = useState(false);

  useEffect(() => {
    Promise.all([apiGet("/facilities"), apiGet("/medicines")])
      .then(([facilityData, medicineData]) => {
        setFacilities(facilityData);
        setMedicines(medicineData);
      })
      .catch((err) => setError(err.message));
  }, []);

  const load = useCallback(() => {
    const params = new URLSearchParams();
    if (facilityId) params.set("facility_id", facilityId);
    if (medicineId) params.set("medicine_id", medicineId);
    if (expiringOnly) params.set("expiring_within_days", "90");
    setError(null);
    setItems(null);
    apiGet(`/inventory?${params.toString()}`)
      .then(setItems)
      .catch((err) => setError(err.message));
  }, [facilityId, medicineId, expiringOnly]);

  useEffect(() => {
    load();
  }, [load]);

  const totalUnits = (items ?? []).reduce((sum, item) => sum + item.quantity, 0);
  const totalValue = (items ?? []).reduce((sum, item) => sum + item.stock_value, 0);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Inventory batches</h2>
          <p className="mt-1 text-sm text-slate-500">
            Batch-level stock with expiry tracking. Filter to see what needs action first.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={facilityId}
            onChange={(event) => setFacilityId(event.target.value)}
            className="w-60 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500"
          >
            <option value="">All facilities</option>
            {facilities.map((facility) => (
              <option key={facility.id} value={facility.id}>
                {facility.name}
              </option>
            ))}
          </select>
          <select
            value={medicineId}
            onChange={(event) => setMedicineId(event.target.value)}
            className="w-52 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500"
          >
            <option value="">All medicines</option>
            {medicines.map((medicine) => (
              <option key={medicine.id} value={medicine.id}>
                {medicine.name}
              </option>
            ))}
          </select>
          <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={expiringOnly}
              onChange={(event) => setExpiringOnly(event.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-400"
            />
            Expiring ≤ 90 days
          </label>
        </div>
      </section>

      {error ? <ErrorBox message={error} onRetry={load} /> : null}
      {!items && !error ? <Loading /> : null}

      {items ? (
        <section className="card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4 text-sm">
            <p className="font-semibold text-slate-900">
              {fmtInt(items.length)} batches
              <span className="ml-2 font-normal text-slate-500">
                {fmtInt(totalUnits)} units · {fmtCurrency(totalValue)}
              </span>
            </p>
            <Badge tone={expiringOnly ? "amber" : "slate"}>
              {expiringOnly ? "Near-expiry view" : "All batches"}
            </Badge>
          </div>

          {items.length === 0 ? (
            <EmptyState>No batches match these filters.</EmptyState>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-5 py-3 font-semibold">Facility</th>
                    <th className="px-5 py-3 font-semibold">Medicine</th>
                    <th className="px-5 py-3 font-semibold">Batch</th>
                    <th className="px-5 py-3 font-semibold">Quantity</th>
                    <th className="px-5 py-3 font-semibold">Expiry</th>
                    <th className="px-5 py-3 font-semibold">Days left</th>
                    <th className="px-5 py-3 font-semibold">Value</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {items.map((item) => (
                    <tr key={item.id} className="hover:bg-slate-50">
                      <td className="px-5 py-3">
                        <p className="font-medium text-slate-800">{item.facility_name}</p>
                        <p className="text-xs text-slate-500">{item.facility_type}</p>
                      </td>
                      <td className="px-5 py-3">
                        <p className="text-slate-800">{item.medicine_name}</p>
                        <p className="text-xs text-slate-500">{item.medicine_category}</p>
                      </td>
                      <td className="px-5 py-3 font-mono text-xs text-slate-600">{item.batch_number}</td>
                      <td className="px-5 py-3 tabular-nums font-semibold text-slate-800">
                        {fmtInt(item.quantity)}
                      </td>
                      <td className="px-5 py-3 text-slate-600">{fmtDate(item.expiry_date)}</td>
                      <td className="px-5 py-3">{expiryBadge(item.days_to_expiry)}</td>
                      <td className="px-5 py-3 tabular-nums text-slate-700">
                        {fmtCurrency(item.stock_value)}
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
