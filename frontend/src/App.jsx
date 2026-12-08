import { useState } from "react";
import Overview from "./components/Overview.jsx";
import GuidedDemo from "./components/GuidedDemo.jsx";
import StockoutPredictions from "./components/StockoutPredictions.jsx";
import ExpiryIntelligence from "./components/ExpiryIntelligence.jsx";
import Surplus from "./components/Surplus.jsx";
import Facilities from "./components/Facilities.jsx";
import Medicines from "./components/Medicines.jsx";
import Inventory from "./components/Inventory.jsx";
import Consumption from "./components/Consumption.jsx";
import Redistribution from "./components/Redistribution.jsx";
import Procurement from "./components/Procurement.jsx";
import Insights from "./components/Insights.jsx";
import AuditLog from "./components/AuditLog.jsx";
import { DEFAULT_ROLE, ROLES, RoleContext } from "./role.jsx";

const MAIN_TABS = [
  { id: "overview", label: "Overview" },
  { id: "guided", label: "Guided Demo" },
  { id: "stockout", label: "Stockout Predictions" },
  { id: "expiry", label: "Expiry Intelligence" },
  { id: "surplus", label: "Surplus" },
  { id: "redistribution", label: "Redistribution" },
  { id: "procurement", label: "Procurement" },
  { id: "insights", label: "AI Insights" },
  { id: "audit", label: "Audit Log" },
];

const DATA_TABS = [
  { id: "facilities", label: "Facilities" },
  { id: "medicines", label: "Medicines" },
  { id: "inventory", label: "Inventory" },
  { id: "consumption", label: "Consumption" },
];

export default function App() {
  const [tab, setTab] = useState("overview");
  const [focus, setFocus] = useState(null);
  const [role, setRole] = useState(DEFAULT_ROLE);

  function navigate(nextTab, nextFocus = null) {
    setTab(nextTab);
    setFocus(nextFocus);
  }

  function navButton(item) {
    return (
      <button
        key={item.id}
        onClick={() => navigate(item.id)}
        aria-current={tab === item.id ? "page" : undefined}
        className={`w-auto rounded-lg px-3 py-1.5 text-left text-sm font-medium transition lg:w-full ${
          tab === item.id
            ? "bg-brand-600 text-white shadow-sm"
            : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
        }`}
      >
        {item.label}
      </button>
    );
  }

  return (
    <RoleContext.Provider
      value={{ role, setRole, authorised: role === "authorised_personnel" }}
    >
      <div className="min-h-screen lg:flex">
        <aside className="border-b border-slate-200 bg-white lg:sticky lg:top-0 lg:flex lg:h-screen lg:w-64 lg:shrink-0 lg:flex-col lg:border-b-0 lg:border-r">
          <div className="flex items-center gap-3 px-4 py-4">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-brand-600 text-white shadow-sm">
              <svg viewBox="0 0 24 24" className="h-5 w-5 fill-current" aria-hidden="true">
                <path d="M10 3h4v7h7v4h-7v7h-4v-7H3v-4h7V3Z" />
              </svg>
            </div>
            <div>
              <h1 className="text-base font-bold leading-tight tracking-tight text-slate-900">
                MediSync AI
              </h1>
              <p className="text-[11px] text-slate-500">Medicine supply intelligence</p>
            </div>
          </div>

          <nav
            aria-label="Sections"
            className="flex flex-1 flex-wrap gap-1 px-3 pb-3 lg:min-h-0 lg:flex-col lg:flex-nowrap lg:overflow-y-auto"
          >
            {MAIN_TABS.map(navButton)}

            <div className="mt-4 w-full border-t border-slate-200 pt-3">
              <p className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                Data
              </p>
              <div className="flex flex-wrap gap-1 lg:flex-col">{DATA_TABS.map(navButton)}</div>
            </div>
          </nav>

          <div className="border-t border-slate-200 px-3 py-3">
            <label className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-500">
              Acting as
              <select
                value={role}
                onChange={(event) => setRole(event.target.value)}
                className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-1.5 py-1 text-xs font-semibold text-slate-800 outline-none focus:border-brand-500"
              >
                {ROLES.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </aside>

        <div className="min-w-0 flex-1">
          <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
            <div
              role="status"
              className="mb-4 flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-900"
            >
              <span className="inline-block h-2 w-2 shrink-0 rounded-full bg-amber-500" />
              Simulated data for demonstration
            </div>
            {tab === "overview" ? <Overview /> : null}
            {tab === "guided" ? <GuidedDemo /> : null}
            {tab === "stockout" ? <StockoutPredictions /> : null}
            {tab === "expiry" ? <ExpiryIntelligence /> : null}
            {tab === "surplus" ? <Surplus /> : null}
            {tab === "redistribution" ? <Redistribution onNavigate={navigate} /> : null}
            {tab === "procurement" ? <Procurement focus={focus} /> : null}
            {tab === "insights" ? <Insights /> : null}
            {tab === "audit" ? <AuditLog /> : null}
            {tab === "facilities" ? <Facilities /> : null}
            {tab === "medicines" ? <Medicines /> : null}
            {tab === "inventory" ? <Inventory /> : null}
            {tab === "consumption" ? <Consumption /> : null}
          </main>

          <footer className="mx-auto max-w-7xl px-4 pb-8 pt-2 text-xs text-slate-400 sm:px-6">
            Simulated demonstration dataset — 8 facilities, 25 essential medicines, 180 days of
            consumption. MediSync AI prototype.
          </footer>
        </div>
      </div>
    </RoleContext.Provider>
  );
}
