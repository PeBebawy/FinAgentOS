/**
 * The public-demo landing experience (B13).
 *
 * It states what the product does, who it is for, why deterministic financial
 * calculation and independent verification matter, and how the demonstration
 * differs from the local application. Nothing here claims production use,
 * adoption, customers or live AI.
 */
import { useEffect, useState } from "react";
import { Card, Pill } from "../components/ui";
import { loadFixture, type DemoLandingSummary } from "./index";

export function DemoLanding({ onEnter }: { onEnter: () => void }) {
  const [summary, setSummary] = useState<DemoLandingSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    loadFixture()
      .then((fixture) =>
        setSummary({
          company: fixture.provenance.company,
          currency: fixture.provenance.currency,
          periods: fixture.provenance.periods,
          snapshot: fixture.provenance.snapshot_id,
          digest: fixture.provenance.state_digest,
          scenarios: fixture.agent.scenarios.length,
          limitations: fixture.limitations,
        }),
      )
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "the demo fixture could not be loaded");
      });
  }, []);

  return (
    <div className="min-h-screen bg-navy-950 text-slate-100">
      <header className="border-b border-white/10">
        <div className="mx-auto flex max-w-5xl items-center gap-3 px-4 py-3">
          <span className="grid h-8 w-8 place-items-center rounded bg-emerald-500 text-sm font-bold text-emerald-950">
            F
          </span>
          <div>
            <p className="text-sm font-semibold leading-tight">FinAgentOS</p>
            <p className="text-[11px] uppercase tracking-wide text-slate-500">
              Deterministic financial analysis · public demonstration
            </p>
          </div>
          <span className="ml-auto flex flex-wrap gap-1.5 text-[11px]">
            <Pill value="static demo" tone="border-sky-400/40 bg-sky-400/10 text-sky-300" />
            <Pill
              value="precomputed data"
              tone="border-amber-400/40 bg-amber-400/10 text-amber-300"
            />
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-5xl space-y-5 px-4 py-8">
        <section className="space-y-3">
          <h1 className="text-2xl font-semibold sm:text-3xl">
            Financial analysis you can trace, line by line
          </h1>
          <p className="max-w-3xl text-sm leading-relaxed text-slate-300">
            FinAgentOS computes a P&amp;L, budget variance, contribution ranking and rate/volume
            decomposition with exact decimal arithmetic in its own deterministic kernel. A language
            model may draft the narrative, but every number it states is checked against that kernel
            before an analyst sees it — and anything the verifier cannot support is labelled as such.
          </p>
          <p className="max-w-3xl text-sm leading-relaxed text-slate-400">
            It is built for financial analysts, controllers and FP&amp;A teams who must be able to
            defend a number in a review, not just read a plausible sentence.
          </p>
        </section>

        <section className="grid gap-3 md:grid-cols-3">
          <Card>
            <h2 className="text-sm font-semibold text-slate-100">Deterministic numbers</h2>
            <p className="mt-1 text-xs leading-relaxed text-slate-400">
              Money is stored and computed as exact decimals, never floating point. The same inputs
              produce the same values, digest and rounding on every run, so a figure can be
              reproduced by anyone who has the source rows.
            </p>
          </Card>
          <Card>
            <h2 className="text-sm font-semibold text-slate-100">Independent verification</h2>
            <p className="mt-1 text-xs leading-relaxed text-slate-400">
              A model's claim is a proposal, not a fact. A separate verifier compares the metric
              identity, period, currency, comparison basis, direction and exact value against the
              authoritative data, and refuses what it cannot support.
            </p>
          </Card>
          <Card>
            <h2 className="text-sm font-semibold text-slate-100">Evidence, not adjectives</h2>
            <p className="mt-1 text-xs leading-relaxed text-slate-400">
              Each verified statement is bound to the imported source rows behind it. Contribution
              analysis is arithmetic, and the product says so: a reconciled variance is not a proven
              business cause.
            </p>
          </Card>
        </section>

        <Card>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="space-y-1.5">
              <h2 className="text-sm font-semibold text-slate-100">How to explore</h2>
              <ol className="list-decimal space-y-1 pl-4 text-xs leading-relaxed text-slate-400">
                <li>Start at the executive overview for the November 2026 KPIs.</li>
                <li>Open budget variance and cost drivers to see the signed contributions.</li>
                <li>Follow a line into its source evidence.</li>
                <li>Open the assistant panel to replay a scripted, verified analysis.</li>
                <li>Compare a correct and a deliberately false claim in the verification centre.</li>
              </ol>
            </div>
            <button
              type="button"
              onClick={onEnter}
              className="shrink-0 rounded bg-emerald-500 px-4 py-2 text-sm font-medium text-emerald-950 hover:bg-emerald-400"
            >
              Explore the workspace →
            </button>
          </div>
        </Card>

        <section className="grid gap-3 md:grid-cols-2">
          <Card>
            <h2 className="text-sm font-semibold text-slate-100">What this page is</h2>
            <ul className="mt-1 space-y-1 text-xs leading-relaxed text-slate-400">
              <li>
                A <span className="text-slate-200">static bundle</span>: HTML, CSS, JavaScript and
                JSON. No backend, no database, no account and no API key.
              </li>
              <li>
                Every financial value was <span className="text-slate-200">precomputed</span> by the
                Python kernel during the build. The browser does not recompute or re-verify it.
              </li>
              <li>
                The assistant panel replays <span className="text-slate-200">scripted traces</span>{" "}
                produced and verified at build time. No model runs here.
              </li>
            </ul>
          </Card>
          <Card>
            <h2 className="text-sm font-semibold text-slate-100">What needs the local application</h2>
            <ul className="mt-1 space-y-1 text-xs leading-relaxed text-slate-400">
              <li>Importing your own actuals and budgets.</li>
              <li>Persistent workspaces and durable human review.</li>
              <li>Independent recomputation of a snapshot.</li>
              <li>Any live model run, which additionally requires explicit owner authorisation.</li>
            </ul>
          </Card>
        </section>

        {summary ? (
          <Card>
            <h2 className="text-sm font-semibold text-slate-100">Fixture provenance</h2>
            <dl className="mt-1 grid gap-x-6 gap-y-1 text-xs text-slate-400 sm:grid-cols-2">
              <dt className="text-slate-500">Company</dt>
              <dd>{summary.company}</dd>
              <dt className="text-slate-500">Currency</dt>
              <dd>{summary.currency}</dd>
              <dt className="text-slate-500">Reporting periods</dt>
              <dd>{summary.periods.join(", ")}</dd>
              <dt className="text-slate-500">Snapshot</dt>
              <dd className="font-mono text-[11px]">{summary.snapshot}</dd>
              <dt className="text-slate-500">State digest</dt>
              <dd className="font-mono text-[11px] break-all">{summary.digest.slice(0, 32)}…</dd>
              <dt className="text-slate-500">Scripted scenarios</dt>
              <dd>{summary.scenarios}</dd>
            </dl>
            <ul className="mt-2 space-y-1 text-[11px] leading-relaxed text-slate-500">
              {summary.limitations.map((line) => (
                <li key={line}>· {line}</li>
              ))}
            </ul>
          </Card>
        ) : (
          <p className="text-xs text-slate-500">
            {error ?? "Loading the precomputed fixture…"}
          </p>
        )}
      </main>
    </div>
  );
}
