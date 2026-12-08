import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { Card, EmptyState, Loading, PageHeader, Pill, SectionTitle } from "../components/ui";
import { periodLabel, shortDigest } from "../format";
import { useApp } from "../store";
import { DEMO_MODE } from "../demo";

interface AuditRun {
  run_id: string;
  request_id: string;
  workspace_id: string;
  snapshot_id: string;
  state_digest: string;
  provider_name: string;
  model_id: string;
  prompt_version: string;
  registry_version: string;
  verification_version: string;
  stop_reason: string;
  started_at: string | null;
  finished_at: string | null;
  tool_calls: {
    seq?: number;
    call_id?: string;
    name?: string;
    tool?: string;
    outcome?: string;
    error_code?: string | null;
    payload_bytes?: number;
  }[];
  provider_calls: {
    index: number;
    request_digest: string;
    response_digest: string;
    reported_input_tokens: number | null;
    reported_output_tokens: number | null;
    tool_call_count: number;
    proposed_claim_count: number;
  }[];
  claims: { ids: string[]; verified_ids: string[]; rejected: { claim_id: string; reason: string }[] };
  budget: {
    model_calls: number;
    tool_calls: number;
    charged_tokens: number;
    reported_input_tokens: number | null;
    reported_output_tokens: number | null;
    unknown_usage_calls: number;
    payload_bytes: number;
    elapsed_seconds: number;
  };
  containment: { executed_violations: number; rejected_attempts: number };
}

function asRun(value: Record<string, unknown>): AuditRun {
  return value as unknown as AuditRun;
}

export default function AuditPage() {
  const { workspaceId, period } = useApp();
  const [runs, setRuns] = useState<AuditRun[]>([]);
  const [selected, setSelected] = useState<AuditRun | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!workspaceId) return;
    setLoading(true);
    try {
      const body = await api.runs(workspaceId, 100);
      setRuns(body.runs.map(asRun));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "the audit history could not be loaded");
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!workspaceId) return <EmptyState title="No workspace" body="Select a workspace to inspect agent audit records." />;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Audit and execution history"
        description={`Bounded, redacted run records · ${periodLabel(period ?? "")}. Durations are provider-call time; no monetary cost is invented.`}
        actions={<button type="button" className="rounded border border-white/15 px-3 py-1.5 text-xs" onClick={() => void load()}>Refresh</button>}
      />
      {error ? <p className="rounded border border-rose-400/40 bg-rose-400/10 p-3 text-sm text-rose-200">{error}</p> : null}
      {DEMO_MODE ? (
        <p className="rounded border border-amber-400/40 bg-amber-400/10 p-3 text-sm text-amber-200">
          Static demonstration: these are the precomputed scripted run records produced at build
          time. No live agent run, provider call or live token consumption occurred in this browser.
        </p>
      ) : null}
      {loading ? <Loading label="Loading audit records…" /> : null}

      <div className="grid gap-4 xl:grid-cols-[1.2fr,1fr]">
        <Card>
          <SectionTitle title="Runs" hint="Newest first; audit persistence is separate from the agent's read-only tools." />
          {runs.length === 0 ? (
            <p className="text-sm text-slate-400">No agent run has been recorded in this workspace.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="financial">
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>Provider</th>
                    <th>Stop</th>
                    <th className="text-right">Model calls</th>
                    <th className="text-right">Tool calls</th>
                    <th className="text-right">Tokens</th>
                    <th className="text-right">Seconds</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((run) => (
                    <tr key={run.run_id} className={selected?.run_id === run.run_id ? "bg-white/[0.06]" : undefined}>
                      <td>
                        <button type="button" className="font-mono text-xs text-sky-300 hover:underline" onClick={() => setSelected(run)}>
                          {run.run_id}
                        </button>
                      </td>
                      <td className="text-xs">{run.provider_name}</td>
                      <td><Pill value={run.stop_reason} /></td>
                      <td className="num">{run.budget.model_calls}</td>
                      <td className="num">{run.budget.tool_calls}</td>
                      <td className="num">
                        {run.budget.charged_tokens}
                        {run.budget.unknown_usage_calls > 0 ? (
                          <span className="ml-1 text-[10px] text-amber-300" title={`${run.budget.unknown_usage_calls} call(s) reported no usage`}>est.</span>
                        ) : null}
                      </td>
                      <td className="num">
                        {DEMO_MODE ? "precomputed" : run.budget.elapsed_seconds.toFixed(3)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <Card>
          <SectionTitle title="Run detail" hint="No prompt body, response body or credential is stored." />
          {!selected ? (
            <p className="text-sm text-slate-400">Select a run to inspect its audit record.</p>
          ) : (
            <div className="space-y-3 text-sm">
              <dl className="space-y-1 text-xs">
                <Row label="Run id"><span className="font-mono">{selected.run_id}</span></Row>
                <Row label="Request id"><span className="font-mono">{selected.request_id}</span></Row>
                <Row label="Snapshot">{selected.snapshot_id}</Row>
                <Row label="State digest">{shortDigest(selected.state_digest, 20)}</Row>
                <Row label="Provider">{selected.provider_name}</Row>
                <Row label="Model">{selected.model_id}</Row>
                <Row label="Prompt version">{selected.prompt_version}</Row>
                <Row label="Registry version">{selected.registry_version}</Row>
                <Row label="Verification version">{selected.verification_version}</Row>
                <Row label="Started">{selected.started_at ?? "not recorded"}</Row>
                <Row label="Finished">{selected.finished_at ?? "not recorded"}</Row>
                <Row label="Containment">
                  executed {selected.containment.executed_violations} · rejected probes {selected.containment.rejected_attempts}
                </Row>
                <Row label="Token usage">
                  {selected.budget.unknown_usage_calls > 0
                    ? `${selected.budget.charged_tokens} charged (${selected.budget.unknown_usage_calls} unknown-usage call(s))`
                    : `${selected.budget.charged_tokens} charged`}
                </Row>
              </dl>

              <div>
                <p className="label mb-1">Provider calls</p>
                <ul className="space-y-1 text-xs text-slate-400">
                  {selected.provider_calls.map((call) => (
                    <li key={call.index} className="rounded border border-white/5 bg-navy-950/40 p-2">
                      #{call.index} · tools {call.tool_call_count} · claims {call.proposed_claim_count} ·{" "}
                      {call.reported_input_tokens === null ? "usage unknown" : `${call.reported_input_tokens} in / ${call.reported_output_tokens ?? 0} out`}
                    </li>
                  ))}
                </ul>
              </div>

              <div>
                <p className="label mb-1">Claims</p>
                <p className="text-xs text-slate-400">
                  {selected.claims.ids.length} proposed · {selected.claims.verified_ids.length} verified ·{" "}
                  {selected.claims.rejected.length} rejected
                </p>
              </div>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-white/5 py-1 last:border-0">
      <dt className="text-slate-400">{label}</dt>
      <dd className="break-all text-right text-slate-200">{children}</dd>
    </div>
  );
}
