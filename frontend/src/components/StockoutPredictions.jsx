import { useCallback, useEffect, useMemo, useState } from "react";
import { apiGet, fmtDecimal, fmtInt, fmtShortDate } from "../api.js";
import { Badge, EmptyState, ErrorBox, Loading, StatCard } from "./Ui.jsx";
import ExplanationPanel from "./ExplanationPanel.jsx";

const RISK_TONES = { CRITICAL: "red", HIGH: "amber", MEDIUM: "sky", LOW: "green" };
const RISK_ORDER = { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3 };

function Trend({ value }) {
  const trend = Number(value ?? 0);
  if (trend > 0.05) {
    return (
      <span className="text-red-600" title="Demand is rising">
        ▲ {fmtDecimal(trend, 2)}/day
      </span>
    );
  }
  if (trend < -0.05) {
    return (
      <span className="text-emerald-600" title="Demand is falling">
        ▼ {fmtDecimal(Math.abs(trend), 2)}/day
      </span>
    );
  }
  return <span className="text-slate-400" title="Demand is flat">→ flat</span>;
}

export function StockoutChart({ row }) {
  const width = 780;
  const height = 290;
  const pad = { top: 26, right: 28, bottom: 42, left: 58 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  const days = row.days_until_stockout;
  const lead = row.lead_time_days;
  const horizon = Math.max(lead + 3, Math.ceil((days ?? 14) + 4), 14);
  const timeToZero = days ?? horizon;
  const maxStock = Math.max(row.current_stock, 1);
  const maxDaily = Math.max(row.daily_demand, 1);

  const x = (day) => pad.left + (day / horizon) * innerW;
  const y = (stock) => pad.top + innerH - (Math.max(0, stock) / maxStock) * innerH;

  const points = Array.from({ length: horizon + 1 }, (_, day) => ({
    day,
    stock: Math.max(0, row.current_stock - row.daily_demand * day),
  }));
  const line = points
    .map((point, index) => `${index === 0 ? "M" : "L"}${x(point.day).toFixed(1)},${y(point.stock).toFixed(1)}`)
    .join(" ");
  const area = `${line} L${x(horizon).toFixed(1)},${pad.top + innerH} L${pad.left},${
    pad.top + innerH
  } Z`;

  const yTicks = [0, 0.25, 0.5, 0.75, 1];
  const xStep = Math.max(5, Math.round(horizon / 6));
  const xTicks = [];
  for (let day = 0; day <= horizon; day += xStep) xTicks.push(day);

  const stockoutX = x(Math.min(timeToZero, horizon));
  const stockoutVisible = timeToZero <= horizon;
  const leadX = x(Math.min(lead, horizon));
  const demandBarHeight = 22;

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="w-full"
      role="img"
      aria-label={`Stock running down day by day for ${row.medicine_name} at ${row.facility_name}`}
    >
      <defs>
        <linearGradient id="stockoutFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#219f84" stopOpacity="0.3" />
          <stop offset="100%" stopColor="#219f84" stopOpacity="0.02" />
        </linearGradient>
      </defs>

      {yTicks.map((tick) => {
        const value = Math.round(maxStock * tick);
        return (
          <g key={tick}>
            <line
              x1={pad.left}
              x2={width - pad.right}
              y1={y(value)}
              y2={y(value)}
              stroke="#e2e8f0"
              strokeDasharray="3 4"
            />
            <text x={pad.left - 8} y={y(value) + 4} textAnchor="end" fontSize="10" fill="#94a3b8">
              {maxStock < 10 ? fmtDecimal(value, 1) : fmtInt(value)}
            </text>
          </g>
        );
      })}

      {xTicks.map((day) => (
        <g key={day}>
          <line
            x1={x(day)}
            x2={x(day)}
            y1={pad.top}
            y2={pad.top + innerH}
            stroke="#eef2f6"
          />
          <text
            x={x(day)}
            y={height - 22}
            textAnchor="middle"
            fontSize="10"
            fill="#94a3b8"
          >
            Day {day}
          </text>
        </g>
      ))}

      {points.map((point) => (
        <rect
          key={point.day}
          x={x(point.day) - Math.max(1.5, innerW / horizon / 3)}
          y={pad.top + innerH - (row.daily_demand / maxDaily) * demandBarHeight}
          width={Math.max(2, innerW / horizon - 1.5)}
          height={(row.daily_demand / maxDaily) * demandBarHeight}
          fill="#cbd5e1"
          opacity="0.7"
        />
      ))}

      <path d={area} fill="url(#stockoutFill)" />
      <path d={line} fill="none" stroke="#15806b" strokeWidth="2.4" strokeLinejoin="round" />

      <line
        x1={leadX}
        x2={leadX}
        y1={pad.top - 6}
        y2={pad.top + innerH}
        stroke="#d97706"
        strokeWidth="1.6"
        strokeDasharray="5 4"
      />
      <text
        x={leadX > width - pad.right - 100 ? leadX - 5 : leadX + 5}
        y={pad.top + 14}
        textAnchor={leadX > width - pad.right - 100 ? "end" : "start"}
        fontSize="10"
        fontWeight="600"
        fill="#b45309"
      >
        Delivery day {lead}
      </text>

      {stockoutVisible ? (
        <>
          <line
            x1={stockoutX}
            x2={stockoutX}
            y1={pad.top}
            y2={pad.top + innerH}
            stroke="#dc2626"
            strokeWidth="1.2"
            strokeDasharray="2 3"
          />
          <circle cx={stockoutX} cy={pad.top + innerH} r="5" fill="#dc2626" />
          <text
            x={stockoutX}
            y={pad.top + innerH - 10}
            textAnchor={stockoutX > width - pad.right - 110 ? "end" : "middle"}
            fontSize="10"
            fontWeight="600"
            fill="#b91c1c"
          >
            Stockout · day {fmtDecimal(timeToZero, 1)}
          </text>
        </>
      ) : null}

      <text x={pad.left} y={pad.top - 10} fontSize="10" fill="#64748b">
        Stock on hand (units) — predicted demand {fmtDecimal(row.daily_demand, 2)} units/day
      </text>
    </svg>
  );
}

function ForecastAccuracyCard() {
  const [report, setReport] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      setReport(await apiGet("/predictions/accuracy"));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const percent = (share) => `${Math.round(share * 100)}%`;
  const rows = report
    ? [
        {
          key: "baseline",
          label: `Plain ${report.training_days}-day average`,
          note: `simple average of the last ${report.training_days} days`,
        },
        {
          key: "weighted",
          label: `Weighted ${report.training_days}-day average`,
          note: "recent days count more; what the app uses",
        },
        {
          key: "weighted_trend",
          label: "Weighted average + damped trend",
          note: "experimental, not used",
        },
      ]
    : [];
  const winner =
    report?.best_forecast === "weighted"
      ? "App's forecast wins"
      : report?.best_forecast === "baseline"
        ? "Plain average wins"
        : "Damped trend wins (not used)";

  return (
    <section className="card p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">How accurate are the forecasts?</h3>
          <p className="text-xs text-slate-500">
            Four separate {report?.horizon_days ?? 14}-day windows hidden and predicted from the{" "}
            {report?.training_days ?? 30} days before each one, then averaged.
          </p>
        </div>
        {report ? (
          <Badge tone={report.app_forecast_is_best ? "green" : "amber"}>{winner}</Badge>
        ) : null}
      </div>

      {error ? (
        <div className="mt-3">
          <ErrorBox message={error} onRetry={load} />
        </div>
      ) : !report ? (
        <p className="mt-3 text-sm text-slate-500">{busy ? "Scoring the forecasts…" : "No report yet."}</p>
      ) : (
        <>
          <p className="mt-3 text-sm leading-relaxed text-slate-600">{report.verdict}</p>
          <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">Forecast</th>
                  <th className="px-3 py-2 text-right font-medium">Average error</th>
                  <th className="px-3 py-2 text-right font-medium">Within 20%</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr
                    key={row.key}
                    className={`border-t border-slate-100 ${
                      row.key === report.best_forecast ? "bg-emerald-50/40" : ""
                    }`}
                  >
                    <td className="px-3 py-2 text-slate-700">
                      {row.label}{" "}
                      <span className="text-xs text-slate-400">({row.note})</span>
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-slate-900">
                      {fmtDecimal(report[row.key].mape, 1)}%
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-slate-600">
                      {percent(report[row.key].within_20_share)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-4 overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">Window</th>
                  <th className="px-3 py-2 text-right font-medium">Plain</th>
                  <th className="px-3 py-2 text-right font-medium">App</th>
                  <th className="px-3 py-2 text-right font-medium">Damped</th>
                </tr>
              </thead>
              <tbody>
                {report.windows.map((window) => (
                  <tr key={window.window} className="border-t border-slate-100">
                    <td className="px-3 py-2 text-slate-600">
                      {fmtShortDate(window.holdout_start)}–{fmtShortDate(window.holdout_end)}{" "}
                      <span className="text-slate-400">{fmtInt(window.pairs)} pairs</span>
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-slate-600">
                      {fmtDecimal(window.baseline.mape, 1)}%
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-slate-900">
                      {fmtDecimal(window.weighted.mape, 1)}%
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-slate-600">
                      {fmtDecimal(window.weighted_trend.mape, 1)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <p className="mt-3 text-xs leading-relaxed text-slate-500">
            Random pairs only: plain {fmtDecimal(report.random_pairs.baseline.mape, 1)}%, app{" "}
            {fmtDecimal(report.random_pairs.weighted.mape, 1)}%, damped{" "}
            {fmtDecimal(report.random_pairs.weighted_trend.mape, 1)}%. {report.designed_note}
          </p>
        </>
      )}
    </section>
  );
}

export default function StockoutPredictions() {
  const [predictions, setPredictions] = useState(null);
  const [facilities, setFacilities] = useState([]);
  const [medicines, setMedicines] = useState([]);
  const [error, setError] = useState(null);
  const [facilityId, setFacilityId] = useState("");
  const [medicineId, setMedicineId] = useState("");
  const [risk, setRisk] = useState("");
  const [selected, setSelected] = useState(null);
  const [explanation, setExplanation] = useState(null);
  const [whyBusy, setWhyBusy] = useState(false);
  const [whyError, setWhyError] = useState(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [predictionData, facilityData, medicineData] = await Promise.all([
        apiGet("/predictions/stockout"),
        apiGet("/facilities"),
        apiGet("/medicines"),
      ]);
      setPredictions(predictionData);
      setFacilities(facilityData);
      setMedicines(medicineData);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const rows = useMemo(() => {
    if (!predictions) return [];
    return predictions
      .filter((item) => (facilityId ? String(item.facility_id) === facilityId : true))
      .filter((item) => (medicineId ? String(item.medicine_id) === medicineId : true))
      .filter((item) => (risk ? item.risk_level === risk : true))
      .sort(
        (left, right) =>
          (RISK_ORDER[left.risk_level] ?? 9) - (RISK_ORDER[right.risk_level] ?? 9) ||
          (left.days_until_stockout ?? Infinity) - (right.days_until_stockout ?? Infinity)
      );
  }, [predictions, facilityId, medicineId, risk]);

  async function showWhy(prediction) {
    setWhyBusy(true);
    setWhyError(null);
    setExplanation(null);
    try {
      setExplanation(
        await apiGet(`/explain/stockout/${prediction.facility_id}-${prediction.medicine_id}`)
      );
    } catch (err) {
      setWhyError(err.message);
    } finally {
      setWhyBusy(false);
    }
  }

  if (error && !predictions) return <ErrorBox message={error} onRetry={load} />;
  if (!predictions) return <Loading />;

  const critical = rows.filter((item) => item.risk_level === "CRITICAL");
  const high = rows.filter((item) => item.risk_level === "HIGH");
  const beforeDelivery = rows.filter((item) => item.will_run_out_before_replenishment);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Stockout predictions</h2>
          <p className="mt-1 text-sm text-slate-500">
            Days of cover from current stock and forecast demand. Most urgent first — click a row to
            see the stock run down.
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
          <select
            value={risk}
            onChange={(event) => setRisk(event.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500"
          >
            <option value="">All risk levels</option>
            <option value="CRITICAL">Critical</option>
            <option value="HIGH">High</option>
            <option value="MEDIUM">Medium</option>
            <option value="LOW">Low</option>
          </select>
        </div>
      </section>

      {whyError ? (
        <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-3 text-sm text-red-700">
          {whyError}
        </div>
      ) : null}

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Critical" value={fmtInt(critical.length)} hint="5 days of cover or less" tone="red" />
        <StatCard label="High risk" value={fmtInt(high.length)} hint="10 days of cover or less" tone="amber" />
        <StatCard
          label="Before delivery"
          value={fmtInt(beforeDelivery.length)}
          hint="Runs out before a supplier order could arrive"
          tone="sky"
        />
        <StatCard
          label="Facility · medicine rows"
          value={fmtInt(rows.length)}
          hint={`${fmtInt(predictions.length)} in the network`}
        />
      </section>

      <ForecastAccuracyCard />

      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Predicted stockouts</h3>
            <p className="text-xs text-slate-500">Trend is the change in daily demand over 30 days.</p>
          </div>
          <Badge tone="slate">{fmtInt(rows.length)} rows</Badge>
        </div>

        {rows.length === 0 ? (
          <EmptyState>No predictions match these filters.</EmptyState>
        ) : (
          <div className="max-h-[32rem] overflow-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="sticky top-0 z-10 bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-4 py-3 font-semibold">Facility</th>
                  <th className="px-4 py-3 font-semibold">Medicine</th>
                  <th className="px-4 py-3 font-semibold">Stock</th>
                  <th className="px-4 py-3 font-semibold">Daily demand</th>
                  <th className="px-4 py-3 font-semibold">Trend</th>
                  <th className="px-4 py-3 font-semibold">Days left</th>
                  <th className="px-4 py-3 font-semibold">Confidence</th>
                  <th className="px-4 py-3 font-semibold">Risk</th>
                  <th className="px-4 py-3 font-semibold" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((item) => {
                  const active =
                    selected?.facility_id === item.facility_id &&
                    selected?.medicine_id === item.medicine_id;
                  return (
                    <tr
                      key={`${item.facility_id}-${item.medicine_id}`}
                      onClick={() => setSelected(item)}
                      className={`cursor-pointer ${
                        active ? "bg-brand-50/70" : "hover:bg-slate-50"
                      }`}
                    >
                      <td className="px-4 py-3">
                        <p className="font-medium text-slate-800">{item.facility_name}</p>
                        <p className="text-xs text-slate-500">{item.facility_type}</p>
                      </td>
                      <td className="px-4 py-3 text-slate-700">{item.medicine_name}</td>
                      <td className="px-4 py-3 tabular-nums font-semibold text-slate-800">
                        {fmtInt(item.current_stock)}
                      </td>
                      <td className="px-4 py-3 tabular-nums text-slate-700">
                        {fmtDecimal(item.daily_demand, 2)}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap text-xs tabular-nums">
                        <Trend value={item.trend_per_day} />
                      </td>
                      <td className="px-4 py-3 tabular-nums font-semibold text-slate-800">
                        {fmtDecimal(item.days_until_stockout, 1)} d
                      </td>
                      <td className="px-4 py-3 tabular-nums text-slate-600">
                        {fmtDecimal(item.confidence * 100, 0)}%
                      </td>
                      <td className="px-4 py-3">
                        <Badge tone={RISK_TONES[item.risk_level] ?? "slate"}>{item.risk_level}</Badge>
                        {item.will_run_out_before_replenishment ? (
                          <p className="mt-1 inline-flex rounded bg-red-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                            Runs out before delivery arrives
                          </p>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <button
                          onClick={(event) => {
                            event.stopPropagation();
                            showWhy(item);
                          }}
                          className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-white"
                        >
                          Why?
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

      {selected ? (
        <section className="card p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-xs font-medium text-slate-500">{selected.facility_name}</p>
              <h3 className="text-sm font-semibold text-slate-900">
                {selected.medicine_name} — stock running down
              </h3>
              <p className="mt-1 text-xs text-slate-500">
                {fmtInt(selected.current_stock)} units in stock at{" "}
                {fmtDecimal(selected.daily_demand, 2)} a day. Supplier lead time is{" "}
                {selected.lead_time_days} days.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Badge tone={RISK_TONES[selected.risk_level] ?? "slate"}>{selected.risk_level}</Badge>
              <button
                onClick={() => setSelected(null)}
                className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-50"
              >
                Close chart
              </button>
            </div>
          </div>

          <div className="mt-3">
            <StockoutChart row={selected} />
          </div>

          <p
            className={`mt-2 rounded-xl px-4 py-3 text-sm ${
              selected.will_run_out_before_replenishment
                ? "bg-red-50 text-red-700"
                : "bg-slate-50 text-slate-600"
            }`}
          >
            {selected.will_run_out_before_replenishment
              ? `Stock reaches zero on day ${fmtDecimal(
                  selected.days_until_stockout,
                  1
                )} — a supplier delivery takes ${selected.lead_time_days} days, so it arrives ${fmtDecimal(
                  selected.lead_time_days - (selected.days_until_stockout ?? 0),
                  1
                )} days too late.`
              : `Stock lasts ${fmtDecimal(
                  selected.days_until_stockout,
                  1
                )} days, which is longer than the ${selected.lead_time_days}-day supplier lead time.`}
          </p>
        </section>
      ) : null}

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
