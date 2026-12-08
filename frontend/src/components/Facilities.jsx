import { useCallback, useEffect, useState } from "react";
import { apiGet, fmtCurrency, fmtInt } from "../api.js";
import { Badge, ErrorBox, Loading } from "./Ui.jsx";

const TYPE_TONES = {
  Hospital: "brand",
  Clinic: "sky",
  PHC: "amber",
};

export default function Facilities() {
  const [facilities, setFacilities] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(() => {
    setError(null);
    apiGet("/facilities")
      .then(setFacilities)
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (error) return <ErrorBox message={error} onRetry={load} />;
  if (!facilities) return <Loading />;

  return (
    <div className="space-y-6">
      <section>
        <h2 className="text-xl font-bold text-slate-900">Healthcare facilities</h2>
        <p className="mt-1 text-sm text-slate-500">
          {facilities.length} hospitals, clinics and primary health centres across Bengaluru.
        </p>
      </section>

      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {facilities.map((facility) => (
          <article key={facility.id} className="card flex flex-col p-5">
            <div className="flex items-start justify-between gap-3">
              <h3 className="text-base font-semibold leading-snug text-slate-900">
                {facility.name}
              </h3>
              <Badge tone={TYPE_TONES[facility.facility_type] ?? "slate"}>
                {facility.facility_type}
              </Badge>
            </div>

            <p className="mt-2 flex items-center gap-1.5 text-xs text-slate-500">
              <svg viewBox="0 0 20 20" className="h-3.5 w-3.5 fill-current" aria-hidden="true">
                <path d="M10 2a6 6 0 0 0-6 6c0 4.2 6 10 6 10s6-5.8 6-10a6 6 0 0 0-6-6Zm0 8.2A2.2 2.2 0 1 1 10 5.8a2.2 2.2 0 0 1 0 4.4Z" />
              </svg>
              {facility.latitude.toFixed(4)}, {facility.longitude.toFixed(4)}
            </p>

            <dl className="mt-4 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 text-sm">
              <div>
                <dt className="text-xs text-slate-500">Beds</dt>
                <dd className="font-semibold text-slate-800">{fmtInt(facility.beds)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Medicines stocked</dt>
                <dd className="font-semibold text-slate-800">{fmtInt(facility.medicines_stocked)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Units in store</dt>
                <dd className="font-semibold text-slate-800">{fmtInt(facility.total_units)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Inventory value</dt>
                <dd className="font-semibold text-slate-800">{fmtCurrency(facility.inventory_value)}</dd>
              </div>
            </dl>
          </article>
        ))}
      </section>
    </div>
  );
}
