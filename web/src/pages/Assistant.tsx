import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import {
  Card,
  EmptyState,
  Loading,
  PageHeader,
  Pill,
  SectionTitle,
  useEvidenceDrawer,
} from "../components/ui";
import { periodLabel } from "../format";
import { useApp } from "../store";
import { DEMO_MODE } from "../demo";
import type { AgentRunResult, ClaimView, VerifiedFact } from "../types";

/** One-line explanation of a typed answer kind, shown only when it is not a complete answer. */
const ANSWER_KIND_NOTE: Record<string, string> = {
  partial_answer:
    "Partially answered: some requested values were independently verified, others are missing or unverified.",
  clarification_required:
    "Clarification required: the question did not identify a metric, period or comparison basis precisely enough to answer without guessing. No financial value was invented.",
  unsupported_request:
    "Not supported: this workspace does not model the requested item. The absence is reported as unavailable, never as zero.",
  unavailable_value:
    "No authoritative value is available for the request. This is not a measured zero.",
  resource_exhausted:
    "Stopped by a resource ceiling before a final verified answer. The run is not a financial success.",
  provider_failure:
    "The model provider failed before independent verification. No financial value is reported.",
};

/** One completed run, rendered as an assistant turn with audit detail folded away. */
function RunCard({
  run,
  onEvidence,
  defaultOpen,
}: {
  run: AgentRunResult;
  onEvidence: (cell: string) => void;
  defaultOpen: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const [technical, setTechnical] = useState(false);
  const verification = run.response.verification;
  const counts = run.response.counts;

  return (
    <div className="space-y-2">
      <div className="flex justify-end">
        <p className="max-w-[85%] rounded-lg rounded-br-sm border border-white/10 bg-navy-800/80 px-3 py-2 text-sm text-slate-100">
          {run.question}
        </p>
      </div>

      <Card className="space-y-3">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Pill value={run.provider.mode === "simulated" ? "scripted simulation" : "live model"} />
          <Pill value={run.stop_reason} />
          {run.response.answer_kind ? <Pill value={run.response.answer_kind} /> : null}
          <span className="text-slate-500">{run.provider.label}</span>
          <span className="ml-auto text-slate-500">
            {periodLabel(run.period ?? "")} ·{" "}
            {DEMO_MODE ? "precomputed scripted trace" : `${run.budget.elapsed_seconds.toFixed(2)}s`} ·{" "}
            {run.budget.charged_tokens} charged tokens
          </span>
        </div>

        {run.response.answer_kind && run.response.answer_kind !== "answer" ? (
          <p className="rounded border border-white/10 bg-navy-950/40 px-2.5 py-1.5 text-xs text-slate-300">
            {ANSWER_KIND_NOTE[run.response.answer_kind] ??
              "This run did not produce a complete verified financial answer."}
          </p>
        ) : null}

        <p className="text-sm leading-relaxed text-slate-100">{run.response.summary}</p>

        <p className="text-xs text-slate-500">
          {verification?.authenticated
            ? `Independent verification ran against an authenticated fact pack (${verification.verification_version}, digest ${verification.fact_pack_digest.slice(0, 12)}…).`
            : "No claim-level verification result is attached to this run."}{" "}
          {counts
            ? `${counts.verified ?? 0} verified · ${counts.unsupported ?? 0} unsupported · ${counts.unverifiable ?? 0} unverifiable fact(s).`
            : null}
        </p>

        <div className="flex flex-wrap gap-2 text-xs">
          <button
            type="button"
            className="rounded border border-white/15 px-2 py-1 text-slate-300 hover:bg-white/5"
            aria-expanded={open}
            onClick={() => setOpen((value) => !value)}
          >
            {open ? "Hide evidence" : "Show evidence and claims"}
          </button>
          <button
            type="button"
            className="rounded border border-white/15 px-2 py-1 text-slate-300 hover:bg-white/5"
            aria-expanded={technical}
            onClick={() => setTechnical((value) => !value)}
          >
            {technical ? "Hide execution detail" : "Execution detail"}
          </button>
        </div>

        {open ? (
          <div className="space-y-3">
            <section>
              <p className="label mb-1">Verified financial facts</p>
              {run.response.verified_facts.length === 0 ? (
                <p className="text-sm text-slate-400">No claim in this run passed independent verification.</p>
              ) : (
                <div className="space-y-2">
                  {run.response.verified_facts.map((fact: VerifiedFact) => (
                    <div key={fact.claim_id} className="rounded border border-emerald-400/30 bg-emerald-400/[0.06] p-2.5">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <p className="text-sm text-slate-100">{fact.text}</p>
                        <Pill value="verified" />
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-400">
                        <span>{fact.account_name ?? fact.account ?? "—"}</span>
                        <span>· {fact.period}</span>
                        <span>· {fact.comparison_basis}</span>
                        <span>· {fact.formatted_value}</span>
                        {fact.evidence_note ? <span>· {fact.evidence_note}</span> : null}
                        <button
                          type="button"
                          disabled={fact.cell_ids.length === 0}
                          className="rounded border border-white/20 px-2 py-0.5 text-slate-200 hover:bg-white/5 disabled:opacity-40"
                          onClick={() => onEvidence(fact.cell_ids[0] ?? "")}
                        >
                          Open evidence
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <div className="grid gap-3 md:grid-cols-2">
              <section>
                <p className="label mb-1">Unsupported claims</p>
                <ClaimList rows={run.response.unsupported_claims} empty="None proposed." />
              </section>
              <section>
                <p className="label mb-1">Unverifiable claims</p>
                <ClaimList rows={run.response.unverifiable_claims} empty="None proposed." />
              </section>
            </div>

            <section>
              <p className="label mb-1">Interpretations and hypotheses (not verified)</p>
              {[...run.response.interpretations, ...run.response.hypotheses].length === 0 ? (
                <p className="text-sm text-slate-400">None produced.</p>
              ) : (
                <ul className="space-y-1 text-sm text-sky-200">
                  {run.response.interpretations.map((item) => (
                    <li key={`i-${item}`}>{item}</li>
                  ))}
                  {run.response.hypotheses.map((item) => (
                    <li key={`h-${item}`}>{item}</li>
                  ))}
                </ul>
              )}
            </section>

            <section>
              <p className="label mb-1">Authoritative tool observations</p>
              {run.response.kernel_observations.length === 0 ? (
                <p className="text-sm text-slate-400">No tool output is attached.</p>
              ) : (
                <ul className="space-y-1 text-sm text-slate-300">
                  {run.response.kernel_observations.map((item) => (
                    <li key={item} className="rounded border border-white/5 bg-navy-950/40 px-2 py-1">
                      {item}
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {run.response.data_quality_limitations.length > 0 ? (
              <section>
                <p className="label mb-1">Data-quality limitations</p>
                <ul className="list-disc space-y-0.5 pl-5 text-xs text-amber-200">
                  {run.response.data_quality_limitations.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </section>
            ) : null}
          </div>
        ) : null}

        {technical ? (
          <div className="space-y-2 rounded border border-white/10 bg-navy-950/50 p-2.5">
            <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
              <div><span className="label">Model calls</span><p className="tabular text-slate-200">{run.budget.model_calls}</p></div>
              <div><span className="label">Tool calls</span><p className="tabular text-slate-200">{run.budget.tool_calls}</p></div>
              <div><span className="label">Input tokens</span><p className="tabular text-slate-200">{run.budget.reported_input_tokens ?? "not reported"}</p></div>
              <div><span className="label">Output tokens</span><p className="tabular text-slate-200">{run.budget.reported_output_tokens ?? "not reported"}</p></div>
              <div><span className="label">Unknown usage</span><p className="tabular text-slate-200">{run.budget.unknown_usage_calls}</p></div>
              <div><span className="label">Payload bytes</span><p className="tabular text-slate-200">{run.budget.payload_bytes}</p></div>
              <div><span className="label">Run id</span><p className="break-all font-mono text-[10px] text-slate-300">{run.run_id}</p></div>
              <div><span className="label">Snapshot</span><p className="break-all font-mono text-[10px] text-slate-300">{run.snapshot_id}</p></div>
            </div>
            <table className="financial">
              <thead>
                <tr><th>Tool</th><th>Version</th><th>Status</th><th className="text-right">Bytes</th><th>Complete</th></tr>
              </thead>
              <tbody>
                {run.tool_results.map((trace) => (
                  <tr key={trace.call_id}>
                    <td className="font-mono text-[11px]">{trace.name}</td>
                    <td className="text-xs">{trace.version}</td>
                    <td><Pill value={trace.status} /></td>
                    <td className="num">{trace.payload_bytes}</td>
                    <td className="text-xs">{trace.complete ? "yes" : `${trace.omitted_records} omitted`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Card>
    </div>
  );
}

export default function AssistantPage() {
  const { workspaceId, snapshotId, period, workspace, providers } = useApp();
  const [questions, setQuestions] = useState<{ key: string; question: string }[]>([]);
  const [question, setQuestion] = useState("How did revenue perform against budget?");
  const [provider, setProvider] = useState("scripted");
  const [history, setHistory] = useState<AgentRunResult[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { open, drawer } = useEvidenceDrawer();

  useEffect(() => {
    api
      .agentQuestions()
      .then((body) => setQuestions(body.questions))
      .catch(() => setError("the scripted demonstration questions could not be loaded"));
  }, []);

  const selectedProvider = useMemo(
    () => providers.find((row) => row.id === provider),
    [providers, provider],
  );

  if (!workspaceId || !snapshotId) {
    return <EmptyState title="No financial context" body="Select a workspace and snapshot to run the controlled assistant." />;
  }

  const run = async (event?: React.FormEvent) => {
    event?.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = await api.runAgent(workspaceId, {
        question,
        snapshot_id: snapshotId,
        period,
        provider,
      });
      setHistory((current) => [body, ...current]);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`${err.message} (${err.code})`);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError("the agent run failed");
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3">
      <PageHeader
        title="AI assistant"
        description={`Controlled read-only analysis · ${periodLabel(period ?? "")} · the assistant proposes; the independent verifier decides.`}
        actions={
          <>
            <Pill value="scripted simulation" tone="border-amber-400/40 bg-amber-400/10 text-amber-300" />
            <span className="text-xs text-slate-500">no language model is contacted</span>
          </>
        }
      />

      <div className="grid gap-3 xl:grid-cols-[2fr,1fr]">
        <Card>
          <form className="space-y-2.5" onSubmit={run}>
            <label className="block text-xs text-slate-400">
              Financial question
              <textarea
                className="mt-1 h-16 w-full"
                value={question}
                maxLength={4000}
                onChange={(event) => setQuestion(event.target.value)}
              />
            </label>
            <div className="flex flex-wrap items-end gap-2">
              <label className="text-xs text-slate-400">
                Provider
                <select className="ml-2" value={provider} onChange={(event) => setProvider(event.target.value)}>
                  {providers.map((row) => (
                    <option key={row.id} value={row.id} disabled={row.id !== "scripted"}>
                      {row.label} {row.id === "scripted" ? "(simulated)" : "(not configured)"}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="submit"
                disabled={busy || !question.trim()}
                className="rounded bg-emerald-500 px-3 py-1.5 text-sm font-medium text-emerald-950 hover:bg-emerald-400 disabled:opacity-50"
              >
                {busy ? "Running bounded analysis…" : "Run analysis"}
              </button>
              <span className="ml-auto text-xs text-slate-500">
                {workspace?.currency} · snapshot <span className="font-mono">{snapshotId}</span>
              </span>
            </div>
          </form>
          {selectedProvider ? (
            <p className="mt-2 text-xs text-slate-500">
              {selectedProvider.id === "scripted"
                ? "Scripted demonstration: answers the documented questions from fixed, verified fixtures. It does not understand arbitrary questions and refuses unmatched ones."
                : `Configured mode: ${selectedProvider.mode}. Live execution is disabled in this local build.`}
            </p>
          ) : null}
          {error ? (
            <p className="mt-2 rounded border border-amber-400/40 bg-amber-400/10 p-2.5 text-sm text-amber-200">{error}</p>
          ) : null}
          {busy ? <div className="mt-2"><Loading label="Executing controlled tools…" /></div> : null}
        </Card>

        <Card>
          <SectionTitle title="Suggested questions" hint="Scripted answers, not arbitrary model understanding." />
          <div className="flex flex-col gap-1.5">
            {questions.map((item) => (
              <button
                key={item.key}
                type="button"
                className="rounded border border-white/15 px-2 py-1.5 text-left text-xs text-slate-300 hover:bg-white/5"
                onClick={() => setQuestion(item.question)}
              >
                {item.question}
              </button>
            ))}
          </div>
          <p className="mt-2 text-xs text-slate-500">
            This session keeps {history.length} completed run(s). Each run is bounded by tool, model,
            token and wall-clock limits.
          </p>
        </Card>
      </div>

      {history.length === 0 ? (
        <EmptyState
          title="No analysis in this session yet"
          body="Choose a suggested question or type one of the documented scripted questions, then run the bounded analysis. Unmatched questions are refused transparently."
        />
      ) : (
        <div className="space-y-5">
          {history.map((item, index) => (
            <RunCard
              key={item.run_id + index}
              run={item}
              onEvidence={(cell) => {
                if (cell) open(cell);
              }}
              defaultOpen={index === 0}
            />
          ))}
        </div>
      )}
      {drawer}
    </div>
  );
}

function ClaimList({ rows, empty }: { rows: ClaimView[]; empty: string }) {
  if (rows.length === 0) return <p className="text-sm text-slate-400">{empty}</p>;
  return (
    <ul className="space-y-1.5 text-sm">
      {rows.map((row) => (
        <li key={row.claim_id} className="rounded border border-white/10 bg-navy-950/40 p-2">
          <div className="flex items-center justify-between gap-2">
            <span className="truncate font-mono text-[10px] text-slate-500">{row.claim_id}</span>
            <Pill value={row.status} />
          </div>
          <p className="mt-0.5 text-slate-300">{row.text}</p>
          {row.reasons.length > 0 ? (
            <p className="mt-0.5 text-xs text-amber-300">{row.reasons.join(", ")}</p>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
