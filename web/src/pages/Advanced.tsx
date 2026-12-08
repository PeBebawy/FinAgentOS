import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import { Card, EmptyState, Loading, PageHeader, Pill, SectionTitle } from "../components/ui";
import { periodLabel } from "../format";
import { formatMoney, formatRatioPercent } from "../format";
import { useApp } from "../store";
import { DEMO_MODE } from "../demo";

const METRICS = [
  { value: "revenue", label: "Revenue total" },
  { value: "gross_profit", label: "Gross profit" },
  { value: "operating_result", label: "Operating result" },
];

export default function AdvancedPage() {
  const { workspaceId, workspace, snapshotId, period } = useApp();
  const periods = workspace?.periods ?? [];
  const firstPeriod = periods[0] ?? period ?? "";
  const lastPeriod = periods[periods.length - 1] ?? period ?? "";
  const [start, setStart] = useState(firstPeriod);
  const [end, setEnd] = useState(lastPeriod);
  const [metric, setMetric] = useState("revenue");
  const [aggregate, setAggregate] = useState<Awaited<ReturnType<typeof api.aggregate>>["aggregate"] | null>(null);
  const [audit, setAudit] = useState<Awaited<ReturnType<typeof api.auditControls>>["audit"] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setStart(firstPeriod);
    setEnd(lastPeriod);
  }, [firstPeriod, lastPeriod]);

  const load = useCallback(async () => {
    if (!workspaceId || !snapshotId || !start || !end) return;
    if (DEMO_MODE) return;
    setLoading(true);
    try {
      const [aggregateBody, auditBody] = await Promise.all([
        api.aggregate(workspaceId, snapshotId, { metric, start, end }),
        api.auditControls(workspaceId, snapshotId, { start, end }),
      ]);
      setAggregate(aggregateBody.aggregate);
      setAudit(auditBody.audit);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "the analysis could not be computed");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, snapshotId, start, end, metric]);

  useEffect(() => {
    void load();
  }, [load]);

  const metrics = useMemo(
    () => [...METRICS, ...(workspace?.accounts.map((account) => ({ value: account.code, label: account.name })) ?? [])],
    [workspace],
  );

  if (!workspaceId) return <EmptyState title="No workspace" body="Select a workspace to run multi-period analysis." />;
  if (DEMO_MODE) {
    return (
      <div className="space-y-4">
        <PageHeader
          title="Multi-period and audit analysis"
          description="Deterministic window aggregation, missing-period disclosure and financial controls."
        />
        <p className="rounded border border-amber-400/40 bg-amber-400/10 p-3 text-sm text-amber-200">
          The static demonstration ships precomputed single-period artefacts only. Multi-period
          aggregation and audit controls require the local application; nothing here is computed in
          the browser.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Multi-period and audit analysis"
        description="Window totals are summed from authoritative monthly values; ratios are recomputed from summed numerator and denominator, never averaged. Audit controls are deterministic and do not establish fraud or assurance."
        actions={
          <button type="button" className="rounded border border-white/15 px-3 py-1.5 text-xs" onClick={() => void load()}>
            Recompute
          </button>
        }
      />
      {error ? <p className="rounded border border-rose-400/40 bg-rose-400/10 p-3 text-sm text-rose-200">{error}</p> : null}
      <Card>
        <SectionTitle title="Window" hint={`Reported in ${workspace?.currency ?? "workspace currency"}; periods are explicit, never inferred from the clock.`} />
        <div className="flex flex-wrap items-end gap-3 text-sm">
          <label className="flex flex-col gap-1">
            <span className="label">From</span>
            <select className="mt-1" value={start} onChange={(event) => setStart(event.target.value)}>
              {periods.map((item) => (
                <option key={item} value={item}>{periodLabel(item)}</option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="label">To</span>
            <select className="mt-1" value={end} onChange={(event) => setEnd(event.target.value)}>
              {periods.map((item) => (
                <option key={item} value={item}>{periodLabel(item)}</option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="label">Metric</span>
            <select className="mt-1" value={metric} onChange={(event) => setMetric(event.target.value)}>
              {metrics.map((item) => (
                <option key={item.value} value={item.value}>{item.label}</option>
              ))}
            </select>
          </label>
        </div>
      </Card>

      {loading ? <Loading label="Aggregating the selected window…" /> : null}

      {aggregate ? (
        <Card>
          <SectionTitle title="Window result" hint={aggregate.metric_identity} right={<Pill value={aggregate.status} />} />
          <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
            <Metric label={`Actual · ${periodLabel(aggregate.window_start)}–${periodLabel(aggregate.window_end)}`} value={formatMoney(aggregate.actual, aggregate.currency, workspace?.currency_exponent)} />
            <Metric label={`Comparison · ${aggregate.comparison_label}`} value={formatMoney(aggregate.comparison, aggregate.currency, workspace?.currency_exponent)} />
            <Metric label="Variance" value={formatMoney(aggregate.variance, aggregate.currency, workspace?.currency_exponent, { signed: true })} />
            <Metric label="Variance %" value={formatRatioPercent(aggregate.variance_pct_presented)} />
          </dl>
          {aggregate.favourability ? <p className="mt-3 text-xs text-slate-400">Classification: {aggregate.favourability}.</p> : null}
          {aggregate.missing_reason ? (
            <div className="mt-3 rounded border border-amber-400/40 bg-amber-400/10 p-3 text-xs text-amber-200">
              <p>Unavailable: {aggregate.missing_reason}. No subtotal is shown for an incomplete window.</p>
              {aggregate.missing_actual_periods.length > 0 ? <p>Missing actual: {aggregate.missing_actual_periods.map(periodLabel).join(", ")}</p> : null}
              {aggregate.missing_comparison_periods.length > 0 ? <p>Missing comparison: {aggregate.missing_comparison_periods.map(periodLabel).join(", ")}</p> : null}
            </div>
          ) : null}
        </Card>
      ) : null}

      {audit ? (
        <Card>
          <SectionTitle
            title="Deterministic financial controls"
            hint={`Snapshot ${audit.snapshot_id} · input digest ${audit.input_digest.slice(0, 16)}…`}
            right={<Pill value={`${audit.counts.exception ?? 0} exceptions`} />}
          />
          <p className="mb-3 text-xs text-slate-400">{audit.limitations}</p>
          <div className="overflow-x-auto">
            <table className="financial">
              <thead>
                <tr>
                  <th>Control</th>
                  <th>Status</th>
                  <th className="text-right">Evaluated</th>
                  <th>Findings</th>
                </tr>
              </thead>
              <tbody>
                {audit.controls.map((control) => (
                  <tr key={control.control_id}>
                    <td>
                      <p className="font-medium text-slate-200">{control.control_id} · {control.title}</p>
                      <p className="text-xs text-slate-500">{control.rule}</p>
                    </td>
                    <td><Pill value={control.status} /></td>
                    <td className="num">{control.evaluated}</td>
                    <td className="text-xs">
                      {control.findings.length === 0 ? (
                        <span className="text-slate-500">{control.unavailable_reason ?? "none"}</span>
                      ) : (
                        <ul className="space-y-1">
                          {control.findings.slice(0, 5).map((finding) => (
                            <li key={finding.finding_id} title={finding.reason}>
                              {periodLabel(finding.period)} · {finding.classification} · {finding.reason}
                              {finding.evidence_row_ids.length > 0 ? (
                                <span className="ml-1 font-mono text-[10px] text-slate-500">[{finding.evidence_row_ids.join(", ")}]</span>
                              ) : null}
                            </li>
                          ))}
                          {control.findings.length > 5 ? <li className="text-slate-500">and {control.findings.length - 5} more…</li> : null}
                        </ul>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : null}
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="label">{label}</dt>
      <dd className="num mt-1 text-lg text-slate-100">{value}</dd>
    </div>
  );
}
