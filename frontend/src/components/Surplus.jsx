import { useCallback, useEffect, useMemo, useState } from "react";
import { apiGet, fmtCurrency, fmtDecimal, fmtInt } from "../api.js";
import { Badge, EmptyState, ErrorBox, Loading, StatCard } from "./Ui.jsx";

export default function Surplus() {
  const [rows, setRows] = useState(null);
  const [facilities, setFacilities] = useState([]);
  const [medicines, setMedicines] = useState([]);
  const [error, setError] = useState(null);
  const [facilityId, setFacilityId] = useState("");
  const [medicineId, setMedicineId] = useState("");

  const load = useCallback(async () => {
    setError(null);
    try {
      const [surplusData, facilityData, medicineData] = await Promise.all([
        apiGet("/predictions/surplus"),
        apiGet("/facilities"),
        apiGet("/medicines"),
      ]);
      setRows(surplusData);
      setFacilities(facilityData);
      setMedicines(medicineData);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const filtered = useMemo(() => {
    if (!rows) return [];
    return rows
      .filter((item) => (facilityId ? String(item.facility_id) === facilityId : true))
      .filter((item) => (medicineId ? String(item.medicine_id) === medicineId : true));
  }, [rows, facilityId, medicineId]);

  if (error && !rows) return <ErrorBox message={error} onRetry={load} />;
  if (!rows) return <Loading />;

  const matched = rows.filter((item) => item.recipient_facility_id);
  const expiring = rows.filter((item) => item.expiry_surplus);
  const totalSurplus = rows.reduce((sum, item) => sum + item.surplus_value, 0);
  const totalExpiry = rows.reduce((sum, item) => sum + item.expiry_value, 0);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Surplus stock</h2>
          <p className="mt-1 text-sm text-slate-500">
            Stock above 45 days of cover that a facility can spare, with the shortage it could serve.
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
            value={medicineId}
            onChange={(event) => setMedicineId(event.target.value)}
            className="w-56 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500"
          >
            <option value="">All medicines</option>
            {medicines.map((medicine) => (
              <option key={medicine.id} value={medicine.id}>
                {medicine.name}
              </option>
            ))}
          </select>
        </div>
      </section>

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="Spare stock value"
          value={fmtCurrency(totalSurplus)}
          hint={`${fmtInt(rows.length)} facility · medicine pairs above safety cover`}
        />
        <StatCard
          label="Can reach a shortage"
          value={fmtInt(matched.length)}
          hint="Surplus with a facility short of the same medicine nearby"
          tone="sky"
        />
        <StatCard
          label="Expiry surplus"
          value={fmtInt(expiring.length)}
          hint={`${fmtCurrency(totalExpiry)} that will otherwise expire unused`}
          tone="amber"
        />
        <StatCard
          label="Units available"
          value={fmtInt(rows.reduce((sum, item) => sum + item.surplus_units, 0))}
          hint="Above 45 days of forecast demand"
          tone="green"
        />
      </section>

      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Surplus by facility and medicine</h3>
            <p className="text-xs text-slate-500">
              Sorted by value in ₹. Units that will expire unused cannot cover demand past their
              expiry date.
            </p>
          </div>
          <Badge tone="slate">{fmtInt(filtered.length)} rows</Badge>
        </div>

        {filtered.length === 0 ? (
          <EmptyState>No surplus matches these filters.</EmptyState>
        ) : (
          <div className="max-h-[34rem] overflow-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="sticky top-0 z-10 bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-4 py-3 font-semibold">Facility</th>
                  <th className="px-4 py-3 font-semibold">Medicine</th>
                  <th className="px-4 py-3 font-semibold">Stock</th>
                  <th className="px-4 py-3 font-semibold">Cover</th>
                  <th className="px-4 py-3 font-semibold">Surplus</th>
                  <th className="px-4 py-3 font-semibold">Value</th>
                  <th className="px-4 py-3 font-semibold">Expiring unused</th>
                  <th className="px-4 py-3 font-semibold">Best recipient</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtered.map((row) => (
                  <tr
                    key={`${row.facility_id}-${row.medicine_id}`}
                    className="align-top hover:bg-slate-50"
                  >
                    <td className="px-4 py-3 font-medium text-slate-800">{row.facility_name}</td>
                    <td className="px-4 py-3">
                      <p className="text-slate-700">{row.medicine_name}</p>
                      {row.expiry_surplus ? (
                        <span className="mt-1 inline-flex rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 ring-1 ring-inset ring-amber-200">
                          Expiry surplus
                        </span>
                      ) : null}
                    </td>
                    <td className="px-4 py-3 tabular-nums text-slate-700">{fmtInt(row.stock)}</td>
                    <td className="px-4 py-3 tabular-nums text-slate-700">
                      {fmtDecimal(row.days_of_cover, 1)} d
                    </td>
                    <td className="px-4 py-3 tabular-nums font-semibold text-slate-800">
                      {fmtInt(row.surplus_units)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 tabular-nums text-slate-700">
                      {fmtCurrency(row.surplus_value)}
                    </td>
                    <td className="px-4 py-3">
                      <p className="tabular-nums text-slate-700">
                        {fmtDecimal(row.units_expiring_unused, 1)} units
                      </p>
                      <p className="text-xs text-slate-500">{fmtCurrency(row.expiry_value)}</p>
                    </td>
                    <td className="px-4 py-3">
                      {row.recipient_facility_name ? (
                        <>
                          <p className="text-slate-800">{row.recipient_facility_name}</p>
                          <p className="text-xs text-slate-500">
                            {fmtDecimal(row.distance_km, 1)} km ·{" "}
                            {fmtDecimal(row.eta_hours, 1)} h by road
                          </p>
                        </>
                      ) : (
                        <span className="text-xs text-slate-400">No matching shortage</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
