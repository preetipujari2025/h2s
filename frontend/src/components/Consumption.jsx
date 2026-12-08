import { useEffect, useMemo, useState } from "react";
import { apiGet, fmtInt, fmtShortDate } from "../api.js";
import { ErrorBox, LineChart, Loading } from "./Ui.jsx";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function Consumption() {
  const [facilities, setFacilities] = useState([]);
  const [medicines, setMedicines] = useState([]);
  const [facilityId, setFacilityId] = useState("");
  const [medicineId, setMedicineId] = useState("");
  const [days, setDays] = useState(90);
  const [series, setSeries] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    Promise.all([apiGet("/facilities"), apiGet("/medicines")])
      .then(([facilityData, medicineData]) => {
        setFacilities(facilityData);
        setMedicines(medicineData);
        if (facilityData.length) setFacilityId(String(facilityData[0].id));
        const amoxicillin = medicineData.find((medicine) =>
          medicine.name.startsWith("Amoxicillin 500")
        );
        if (amoxicillin) setMedicineId(String(amoxicillin.id));
        else if (medicineData.length) setMedicineId(String(medicineData[0].id));
      })
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    if (!facilityId || !medicineId) return;
    setSeries(null);
    setError(null);
    apiGet(`/consumption?facility_id=${facilityId}&medicine_id=${medicineId}&days=${days}`)
      .then((response) => setSeries(response.items))
      .catch((err) => setError(err.message));
  }, [facilityId, medicineId, days]);

  const stats = useMemo(() => {
    if (!series || series.length === 0) return null;
    const total = series.reduce((sum, point) => sum + point.quantity, 0);
    const peak = series.reduce(
      (best, point) => (point.quantity > best.quantity ? point : best),
      series[0]
    );
    const weekdayTotals = Array.from({ length: 7 }, () => ({ sum: 0, count: 0 }));
    series.forEach((point) => {
      const [year, month, day] = point.date.split("-").map(Number);
      const index = (new Date(year, month - 1, day).getDay() + 6) % 7;
      weekdayTotals[index].sum += point.quantity;
      weekdayTotals[index].count += 1;
    });
    const weekdayAverages = weekdayTotals.map((entry) =>
      entry.count ? entry.sum / entry.count : 0
    );
    return {
      total,
      average: total / series.length,
      peak,
      weekdayAverages,
      maxWeekdayAverage: Math.max(...weekdayAverages, 1),
    };
  }, [series]);

  const activeFacility = facilities.find((facility) => String(facility.id) === facilityId);
  const activeMedicine = medicines.find((medicine) => String(medicine.id) === medicineId);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Consumption trends</h2>
          <p className="mt-1 text-sm text-slate-500">
            Daily usage per facility and medicine over the last 180 days.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={facilityId}
            onChange={(event) => setFacilityId(event.target.value)}
            className="w-60 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500"
          >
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
            {medicines.map((medicine) => (
              <option key={medicine.id} value={medicine.id}>
                {medicine.name}
              </option>
            ))}
          </select>
          <div className="flex overflow-hidden rounded-xl border border-slate-300 bg-white text-sm">
            {[30, 90, 180].map((option) => (
              <button
                key={option}
                onClick={() => setDays(option)}
                className={`px-3 py-2 ${
                  days === option
                    ? "bg-brand-600 text-white"
                    : "text-slate-600 hover:bg-slate-50"
                }`}
              >
                {option}d
              </button>
            ))}
          </div>
        </div>
      </section>

      {error ? <ErrorBox message={error} /> : null}
      {!series && !error ? <Loading /> : null}

      {series && series.length === 0 ? (
        <div className="card p-8 text-center text-sm text-slate-500">
          No consumption recorded for this facility and medicine.
        </div>
      ) : null}

      {series && stats ? (
        <>
          <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <div className="card p-5">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Total used</p>
              <p className="mt-2 text-2xl font-bold text-slate-900">{fmtInt(stats.total)}</p>
              <p className="mt-1 text-xs text-slate-500">
                units over {series.length} days
              </p>
            </div>
            <div className="card p-5">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Daily average</p>
              <p className="mt-2 text-2xl font-bold text-brand-700">
                {stats.average.toFixed(1)}
              </p>
              <p className="mt-1 text-xs text-slate-500">units per day</p>
            </div>
            <div className="card p-5">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Peak day</p>
              <p className="mt-2 text-2xl font-bold text-amber-600">{fmtInt(stats.peak.quantity)}</p>
              <p className="mt-1 text-xs text-slate-500">on {fmtShortDate(stats.peak.date)}</p>
            </div>
            <div className="card p-5">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Lead time</p>
              <p className="mt-2 text-2xl font-bold text-slate-900">
                {activeMedicine ? `${activeMedicine.supplier_lead_time_days}d` : "—"}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                {activeMedicine ? activeMedicine.category : "supplier lead time"}
              </p>
            </div>
          </section>

          <section className="card p-5">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  {activeMedicine ? activeMedicine.name : "Consumption"}
                </h3>
                <p className="text-xs text-slate-500">
                  {activeFacility ? activeFacility.name : ""} · last {days} days
                </p>
              </div>
              <span className="text-xs text-slate-400">Units consumed per day</span>
            </div>
            <LineChart data={series} />
          </section>

          <section className="card p-5">
            <h3 className="text-sm font-semibold text-slate-900">Weekly rhythm</h3>
            <p className="text-xs text-slate-500">
              Average consumption by weekday — weekends typically dip.
            </p>
            <div className="mt-4 grid grid-cols-7 items-end gap-2">
              {stats.weekdayAverages.map((value, index) => (
                <div key={WEEKDAYS[index]} className="flex flex-col items-center gap-1">
                  <span className="text-xs font-semibold tabular-nums text-slate-600">
                    {value.toFixed(0)}
                  </span>
                  <div className="flex h-24 w-full items-end rounded-md bg-slate-100">
                    <div
                      className="w-full rounded-md bg-brand-500"
                      style={{ height: `${Math.max(4, (value / stats.maxWeekdayAverage) * 100)}%` }}
                    />
                  </div>
                  <span className="text-[11px] text-slate-500">{WEEKDAYS[index]}</span>
                </div>
              ))}
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}
