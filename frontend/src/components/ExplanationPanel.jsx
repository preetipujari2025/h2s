import { fmtDecimal } from "../api.js";
import { Badge } from "./Ui.jsx";

function Section({ title, tone = "slate", children }) {
  if (!children) return null;
  return (
    <section className="rounded-xl border border-slate-200 p-3">
      <h4
        className={`text-[11px] font-semibold uppercase tracking-wide ${
          tone === "red" ? "text-red-600" : "text-slate-500"
        }`}
      >
        {title}
      </h4>
      <div className="mt-1 text-sm leading-relaxed text-slate-700">{children}</div>
    </section>
  );
}

export default function ExplanationPanel({ explanation, loading, error, onClose }) {
  const facts = Object.entries(explanation?.facts ?? {});

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/30"
      onClick={onClose}
      role="presentation"
    >
      <aside
        className="flex h-full w-full max-w-md flex-col overflow-y-auto border-l border-slate-200 bg-white shadow-2xl"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="Why this prediction"
      >
        <div className="sticky top-0 flex items-center justify-between gap-3 border-b border-slate-200 bg-white px-5 py-4">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Why this prediction</h3>
            <p className="text-xs text-slate-500">Calculated from the same figures as the table</p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-50"
          >
            Close
          </button>
        </div>

        <div className="space-y-3 px-5 py-4">
          {loading ? <p className="text-sm text-slate-500">Working out the explanation…</p> : null}
          {error ? (
            <p className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">
              {error}
            </p>
          ) : null}

          {explanation ? (
            <>
              <div>
                <h3 className="text-base font-semibold leading-snug text-slate-900">
                  {explanation.title}
                </h3>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  <Badge tone="brand">confidence {fmtDecimal(explanation.confidence, 2)}</Badge>
                  <Badge tone="slate">{explanation.mode}</Badge>
                </div>
              </div>

              <Section title="Why">
                <p className="whitespace-pre-line">{explanation.narrative}</p>
              </Section>

              <Section title="Affected">
                <ul className="list-disc space-y-0.5 pl-4">
                  {(explanation.affected ?? []).map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </Section>

              <Section title="Action">{explanation.action}</Section>

              <Section title="Risk" tone="red">
                {explanation.risk}
              </Section>

              <Section title="Confidence">
                <p>
                  {fmtDecimal(explanation.confidence * 100, 0)}% confidence, from{" "}
                  {(explanation.data_used ?? []).join(" · ")}.
                </p>
              </Section>

              <details className="rounded-xl border border-slate-200 p-3">
                <summary className="cursor-pointer text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  Facts used ({facts.length})
                </summary>
                <dl className="mt-2 divide-y divide-slate-100 text-xs">
                  {facts.map(([key, value]) => (
                    <div key={key} className="flex justify-between gap-3 py-1">
                      <dt className="text-slate-500">{key.replaceAll("_", " ")}</dt>
                      <dd className="text-right font-medium text-slate-700">
                        {typeof value === "object" && value !== null
                          ? JSON.stringify(value)
                          : String(value)}
                      </dd>
                    </div>
                  ))}
                </dl>
              </details>
            </>
          ) : null}
        </div>
      </aside>
    </div>
  );
}
