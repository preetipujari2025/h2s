import { useCallback, useEffect, useMemo, useState } from "react";
import { apiGet, fmtCurrency, fmtInt } from "../api.js";
import { Badge, EmptyState, ErrorBox, Loading } from "./Ui.jsx";

export default function Medicines() {
  const [medicines, setMedicines] = useState(null);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("All");

  const load = useCallback(() => {
    setError(null);
    apiGet("/medicines")
      .then(setMedicines)
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const categories = useMemo(() => {
    if (!medicines) return [];
    return ["All", ...[...new Set(medicines.map((medicine) => medicine.category))].sort()];
  }, [medicines]);

  const filtered = useMemo(() => {
    if (!medicines) return [];
    const term = search.trim().toLowerCase();
    return medicines.filter((medicine) => {
      const matchesCategory = category === "All" || medicine.category === category;
      const matchesSearch =
        !term ||
        medicine.name.toLowerCase().includes(term) ||
        medicine.category.toLowerCase().includes(term);
      return matchesCategory && matchesSearch;
    });
  }, [medicines, search, category]);

  if (error) return <ErrorBox message={error} onRetry={load} />;
  if (!medicines) return <Loading />;

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Essential medicines</h2>
          <p className="mt-1 text-sm text-slate-500">
            {medicines.length} items with unit cost and supplier lead times.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search medicines…"
            className="w-52 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
          />
          <select
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500"
          >
            {categories.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </div>
      </section>

      {filtered.length === 0 ? (
        <EmptyState>No medicines match this search.</EmptyState>
      ) : (
        <section className="card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-5 py-3 font-semibold">Medicine</th>
                  <th className="px-5 py-3 font-semibold">Category</th>
                  <th className="px-5 py-3 font-semibold">Unit</th>
                  <th className="px-5 py-3 font-semibold">Unit cost</th>
                  <th className="px-5 py-3 font-semibold">Lead time</th>
                  <th className="px-5 py-3 font-semibold">Reorder level</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtered.map((medicine) => (
                  <tr key={medicine.id} className="hover:bg-slate-50">
                    <td className="px-5 py-3 font-medium text-slate-800">{medicine.name}</td>
                    <td className="px-5 py-3">
                      <Badge tone="slate">{medicine.category}</Badge>
                    </td>
                    <td className="px-5 py-3 text-slate-600">{medicine.unit}</td>
                    <td className="px-5 py-3 tabular-nums text-slate-700">
                      {fmtCurrency(medicine.unit_cost)}
                    </td>
                    <td className="px-5 py-3 text-slate-700">
                      {medicine.supplier_lead_time_days} days
                    </td>
                    <td className="px-5 py-3 tabular-nums text-slate-600">
                      {fmtInt(medicine.reorder_level)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="border-t border-slate-100 bg-slate-50 px-5 py-3 text-xs text-slate-500">
            Showing {filtered.length} of {medicines.length} medicines.
          </p>
        </section>
      )}
    </div>
  );
}
