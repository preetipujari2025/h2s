import { useState } from "react";
import { apiSend } from "../api.js";
import { Badge } from "./Ui.jsx";

const SUGGESTIONS = [
  "Which facilities may run out of insulin this week?",
  "Why was Anekal Metformin not transferred?",
  "Why did you pick Bowring for Victoria?",
];

function Facts({ facts }) {
  const entries = Object.entries(facts ?? {});
  if (entries.length === 0) return null;
  return (
    <details className="mt-3 rounded-xl border border-slate-200 p-3">
      <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-slate-500">
        Facts used ({entries.length})
      </summary>
      <dl className="mt-2 grid gap-x-4 gap-y-1 text-xs sm:grid-cols-2">
        {entries.map(([key, value]) => (
          <div key={key} className="flex justify-between gap-3 border-b border-slate-100 py-1">
            <dt className="text-slate-500">{key.replaceAll("_", " ")}</dt>
            <dd className="text-right font-medium text-slate-700">
              {typeof value === "object" && value !== null ? JSON.stringify(value) : String(value)}
            </dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

function Answer({ message }) {
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <p className="max-w-[85%] rounded-2xl rounded-br-sm bg-brand-600 px-4 py-2 text-sm text-white">
          {message.question}
        </p>
      </div>

      <article className="card max-w-[95%] p-4">
        {message.error ? (
          <p className="text-sm text-red-600">{message.error}</p>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={message.answered ? "green" : "amber"}>
                {message.answered ? "Answered from live data" : "Not answerable"}
              </Badge>
              <Badge tone="slate">{message.intent}</Badge>
              <Badge tone="slate">{message.mode}</Badge>
            </div>
            <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-slate-700">
              {message.answer}
            </p>
            <Facts facts={message.facts} />
            {message.data_used?.length ? (
              <p className="mt-2 text-xs text-slate-400">
                Data used: {message.data_used.join(" · ")}
              </p>
            ) : null}
          </>
        )}
      </article>
    </div>
  );
}

export default function Insights() {
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState(false);

  async function ask(text) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    setBusy(true);
    setQuestion("");
    try {
      const response = await apiSend("/ask", { body: { question: trimmed } });
      setMessages((current) => [...current, { ...response, question: trimmed }]);
    } catch (err) {
      setMessages((current) => [...current, { question: trimmed, error: err.message }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <section>
        <h2 className="text-xl font-bold text-slate-900">AI insights</h2>
        <p className="mt-1 text-sm text-slate-500">
          Ask about stockouts, transfers and procurement. Every answer is built from the same
          calculated figures the other pages show, and lists the facts it used.
        </p>
      </section>

      <section className="flex flex-wrap gap-2">
        {SUGGESTIONS.map((suggestion) => (
          <button
            key={suggestion}
            onClick={() => ask(suggestion)}
            disabled={busy}
            className="rounded-full border border-brand-200 bg-brand-50 px-3 py-1.5 text-xs font-semibold text-brand-700 hover:bg-brand-100 disabled:opacity-60"
          >
            {suggestion}
          </button>
        ))}
      </section>

      {messages.length === 0 ? (
        <div className="card p-8 text-center text-sm text-slate-500">
          Ask a question or pick a suggestion to see how MediSync reasons about this network.
        </div>
      ) : (
        <section className="space-y-5">
          {messages.map((message, index) => (
            <Answer key={`${index}-${message.question}`} message={message} />
          ))}
        </section>
      )}

      <form
        onSubmit={(event) => {
          event.preventDefault();
          ask(question);
        }}
        className="card flex flex-wrap items-center gap-2 p-3"
      >
        <input
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="Ask about a facility, medicine or transfer decision…"
          className="min-w-0 flex-1 rounded-xl border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-500"
        />
        <button
          type="submit"
          disabled={busy || !question.trim()}
          className="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
        >
          {busy ? "Thinking…" : "Ask"}
        </button>
      </form>
    </div>
  );
}
