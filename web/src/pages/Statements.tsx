import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import {
  Card,
  EmptyState,
  ErrorBanner,
  Loading,
  Money,
  PageHeader,
  Pill,
  Ratio,
  SectionTitle,
  useEvidenceDrawer,
} from "../components/ui";
import { periodLabel } from "../format";
import { useApp } from "../store";
import type { PnlPayload, VarianceLine, VariancePayload } from "../types";

export default function StatementsPage() {
  const { workspaceId, snapshotId, period, workspace } = useApp();
  const [pnl, setPnl] = useState<PnlPayload | null>(null);
  const [variance, setVariance] = useState<VariancePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [showBudget, setShowBudget] = useState(true);
  const [showActual, setShowActual] = useState(true);
  const { open, drawer } = useEvidenceDrawer();

  useEffect(() => {
    if (!workspaceId || !snapshotId || !period) return;
    let cancelled = false;
    setLoading(true);
    Promise.all([
      api.pnl(workspaceId, snapshotId, period),
      api.variance(workspaceId, snapshotId, period),
    ])
      .then(([pnlBody, varianceBody]) => {
        if (cancelled) return;
        setPnl(pnlBody.pnl);
        setVariance(varianceBody.variance);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "the statement could not be loaded");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, snapshotId, period]);

  const varianceByKey = useMemo(() => {
    const map = new Map<string, VarianceLine>();
    for (const line of variance?.lines ?? []) map.set(line.cell_key, line);
    return map;
  }, [variance]);

  if (!workspaceId || !snapshotId || !period) {
    return <EmptyState title="No financial context" body="Select a workspace and snapshot to view the P&L." />;
  }
  if (loading) return <Loading label="Loading the P&L statement…" />;
  if (error) return <ErrorBanner />;
  if (!pnl) return null;
  const currency = pnl.currency;
  const exponent = workspace?.currency_exponent ?? 2;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Financial statements"
        description={`Profit and loss · ${periodLabel(period)} · derived totals are computed by the kernel, not the browser.`}
        actions={
          <div className="flex items-center gap-3 text-xs text-slate-400">
            <label className="flex items-center gap-1">
              <input type="checkbox" checked={showActual} onChange={(event) => setShowActual(event.target.checked)} />
              Actual
            </label>
            <label className="flex items-center gap-1">
              <input type="checkbox" checked={showBudget} onChange={(event) => setShowBudget(event.target.checked)} />
              Budget
            </label>
          </div>
        }
      />
      <ErrorBanner />
      <Card>
        <SectionTitle
          title="Profit and loss"
          hint="Click any line to inspect the stored source rows behind its value."
          right={<Pill value={pnl.comparison_basis} tone="border-sky-400/40 bg-sky-400/10 text-sky-300" />}
        />
        <div className="overflow-x-auto">
          <table className="financial">
            <thead>
              <tr>
                <th style={{ minWidth: 240 }}>Line</th>
                <th>Type</th>
                {showActual ? <th className="text-right">Actual</th> : null}
                {showBudget ? <th className="text-right">Budget</th> : null}
                <th className="text-right">Variance</th>
                <th className="text-right">Variance %</th>
                <th>Favourability</th>
                <th>Evidence</th>
              </tr>
            </thead>
            <tbody>
              {pnl.lines.map((line) => {
                const varLine = varianceByKey.get(line.cell_key);
                const isTotal = line.kind !== "leaf";
                return (
                  <tr key={line.cell_key} className={isTotal ? "bg-white/[0.03] font-medium" : undefined}>
                    <td>
                      <div className="flex items-center gap-2">
                        {isTotal ? <span className="text-emerald-400" aria-hidden="true">Σ</span> : null}
                        <span className={isTotal ? "text-slate-50" : "text-slate-200"}>{line.account_name}</span>
                      </div>
                      <div className="text-xs text-slate-500">{line.account_code ?? line.kind}</div>
                    </td>
                    <td className="text-xs text-slate-400">{line.account_type}</td>
                    {showActual ? (
                      <td className="num">
                        {line.actual === null ? (
                          <span className="text-amber-300" title={line.missing_reason ?? "missing"}>
                            {line.missing_reason ?? "unavailable"}
                          </span>
                        ) : (
                          <Money value={line.actual} currency={currency} exponent={exponent} />
                        )}
                      </td>
                    ) : null}
                    {showBudget ? (
                      <td className="num">
                        {line.budget === null ? (
                          <span className="text-amber-300">{line.missing_reason ?? "unavailable"}</span>
                        ) : (
                          <Money value={line.budget} currency={currency} exponent={exponent} />
                        )}
                      </td>
                    ) : null}
                    <td className="num">
                      {varLine?.variance ? (
                        <Money value={varLine.variance} currency={currency} exponent={exponent} signed />
                      ) : (
                        <span className="text-slate-500">—</span>
                      )}
                    </td>
                    <td className="num">
                      {varLine?.zero_budget ? (
                        <span className="text-amber-300" title="A zero budget has no percentage.">n/a</span>
                      ) : (
                        <Ratio value={varLine?.variance_pct} />
                      )}
                    </td>
                    <td>{varLine?.favourability ? <Pill value={varLine.favourability} /> : <span className="text-slate-500">—</span>}</td>
                    <td>
                      <button
                        type="button"
                        className="rounded border border-white/15 px-2 py-1 text-xs text-slate-300 hover:bg-white/5"
                        onClick={() => open(line.cell_key)}
                      >
                        View
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="mt-3 flex flex-wrap gap-4 text-xs text-slate-500">
          <span>Articulation residual (actual): {pnl.articulation.actual ?? "unavailable"}</span>
          <span>Articulation residual (budget): {pnl.articulation.budget ?? "unavailable"}</span>
          <span>Variance percentages are exact kernel ratios; a zero budget has no percentage.</span>
        </div>
      </Card>
      {drawer}
    </div>
  );
}
