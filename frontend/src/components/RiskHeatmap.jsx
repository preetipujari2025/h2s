import { useMemo, useState } from "react";
import { fmtDecimal, fmtInt } from "../api.js";
import { Badge } from "./Ui.jsx";

const CELL_TONES = {
  CRITICAL: "bg-red-500 hover:bg-red-600",
  HIGH: "bg-amber-400 hover:bg-amber-500",
  MEDIUM: "bg-sky-300 hover:bg-sky-400",
  LOW: "bg-emerald-200 hover:bg-emerald-300",
};

const LEGEND = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];

export default function RiskHeatmap({ predictions, onSelect }) {
  const [hover, setHover] = useState(null);

  const { facilities, medicines, byPair } = useMemo(() => {
    const facilityMap = new Map();
    const medicineMap = new Map();
    const pairs = new Map();
    for (const prediction of predictions ?? []) {
      facilityMap.set(prediction.facility_id, prediction.facility_name);
      medicineMap.set(prediction.medicine_id, prediction.medicine_name);
      pairs.set(`${prediction.facility_id}-${prediction.medicine_id}`, prediction);
    }
    return {
      facilities: [...facilityMap.entries()]
        .map(([id, name]) => ({ id, name }))
        .sort((left, right) => left.name.localeCompare(right.name)),
      medicines: [...medicineMap.entries()]
        .map(([id, name]) => ({ id, name }))
        .sort((left, right) => left.name.localeCompare(right.name)),
      byPair: pairs,
    };
  }, [predictions]);

  if (!predictions || predictions.length === 0) return null;

  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">Facility × medicine risk map</h3>
          <p className="text-xs text-slate-500">
            Every cell is one facility and one medicine. Click it to see why the risk is what it is.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {LEGEND.map((level) => (
            <span key={level} className="flex items-center gap-1 text-[11px] text-slate-500">
              <span className={`h-3 w-3 rounded-sm ${CELL_TONES[level]}`} />
              {level}
            </span>
          ))}
        </div>
      </div>

      <div className="overflow-x-auto p-4">
        <table className="border-separate border-spacing-1">
          <thead>
            <tr>
              <th className="w-40 text-left align-bottom">
                <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  Facility
                </span>
              </th>
              {medicines.map((medicine) => (
                <th key={medicine.id} className="h-32 w-5 p-0 align-bottom">
                  <span className="block whitespace-nowrap text-left text-[10px] leading-tight text-slate-500 [writing-mode:vertical-rl]">
                    {medicine.name}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {facilities.map((facility) => (
              <tr key={facility.id}>
                <th className="w-40 truncate pr-2 text-left text-[11px] font-medium text-slate-600">
                  {facility.name}
                </th>
                {medicines.map((medicine) => {
                  const prediction = byPair.get(`${facility.id}-${medicine.id}`);
                  const label = prediction
                    ? `${facility.name}, ${medicine.name}: ${prediction.risk_level}, ${fmtInt(
                        prediction.current_stock
                      )} in stock, ${fmtDecimal(prediction.days_until_stockout, 1)} days left, confidence ${fmtDecimal(
                        prediction.confidence * 100,
                        0
                      )}%`
                    : `${facility.name}, ${medicine.name}: no stock record`;
                  return (
                    <td key={medicine.id} className="p-0">
                      <button
                        type="button"
                        disabled={!prediction}
                        aria-label={label}
                        onClick={() => prediction && onSelect?.(prediction)}
                        onMouseEnter={(event) => {
                          if (prediction) {
                            setHover({
                              prediction,
                              x: event.clientX,
                              y: event.clientY,
                            });
                          }
                        }}
                        onMouseLeave={() => setHover(null)}
                        onFocus={() => setHover(null)}
                        className={`block h-5 w-5 rounded ${
                          prediction ? `${CELL_TONES[prediction.risk_level] ?? "bg-slate-200"} cursor-pointer` : "cursor-default bg-slate-100"
                        }`}
                      />
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="border-t border-slate-100 bg-slate-50 px-5 py-2.5 text-xs text-slate-500">
        {fmtInt(facilities.length)} facilities × {fmtInt(medicines.length)} medicines. Colour is the
        stockout risk level; grey cells have no stock record for that pair.
      </p>

      {hover ? (
        <div
          className="pointer-events-none fixed z-50 w-60 rounded-xl bg-slate-900 p-3 text-xs text-white shadow-xl"
          style={{
            left: Math.min(hover.x + 14, Math.max(16, window.innerWidth - 256)),
            top: Math.min(hover.y + 14, Math.max(16, window.innerHeight - 150)),
          }}
        >
          <p className="font-semibold">{hover.prediction.medicine_name}</p>
          <p className="text-slate-300">{hover.prediction.facility_name}</p>
          <div className="mt-2 flex items-center gap-2">
            <Badge
              tone={
                hover.prediction.risk_level === "CRITICAL"
                  ? "red"
                  : hover.prediction.risk_level === "HIGH"
                    ? "amber"
                    : hover.prediction.risk_level === "MEDIUM"
                      ? "sky"
                      : "green"
              }
            >
              {hover.prediction.risk_level}
            </Badge>
            <span className="text-slate-300">
              {fmtDecimal(hover.prediction.days_until_stockout, 1)} days left
            </span>
          </div>
          <p className="mt-2 text-slate-300">
            {fmtInt(hover.prediction.current_stock)} in stock · confidence{" "}
            {fmtDecimal(hover.prediction.confidence * 100, 0)}%
          </p>
        </div>
      ) : null}
    </section>
  );
}
