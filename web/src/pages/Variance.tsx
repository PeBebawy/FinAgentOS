import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import {
  Bar,
  Card,
  EmptyState,
  Loading,
  Money,
  PageHeader,
  Pill,
  Ratio,
  SectionTitle,
  useEvidenceDrawer,
} from "../components/ui";
import { periodLabel, toChartNumber } from "../format";
import { useApp } from "../store";
import type { VarianceLine, VariancePayload } from "../types";

export default function VariancePage() {
  const { workspaceId, snapshotId, period, workspace } = useApp();
  const [variance, setVariance] = useState<VariancePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [favour, setFavour] = useState("all");
  const [minAbs, setMinAbs] = useState("");
  const { open, drawer } = useEvidenceDrawer();

  useEffect(() => {
    if (!workspaceId || !snapshotId || !period) return;
    let cancelled = false;
    setLoading(true);
    api
      .variance(workspaceId, snapshotId, period)
      .then((body) => {
        if (!cancelled) {
          setVariance(body.variance);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "the variance table could not be loaded");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, snapshotId, period]);

  const rows = useMemo(() => {
    const needle = search.trim().toLowerCase();
    const threshold = Number(minAbs);
    return (variance?.lines ?? [])
      .filter((line) => {
        if (needle && !`${line.account_name} ${line.account_code ?? ""}`.toLowerCase().includes(needle)) return false;
        if (favour !== "all" && (line.favourability ?? "neutral") !== favour) return false;
        if (Number.isFinite(threshold) && threshold > 0) {
          const value = Math.abs(toChartNumber(line.variance) ?? 0);
          if (value < threshold) return false;
        }
        return true;
      })
      .slice()
      .sort((a, b) => Math.abs(toChartNumber(b.variance) ?? 0) - Math.abs(toChartNumber(a.variance) ?? 0));
  }, [variance, search, favour, minAbs]);

  if (!workspaceId || !snapshotId || !period) {
    return <EmptyState title="No financial context" body="Select a workspace and snapshot to analyse variances." />;
  }
  if (loading) return <Loading label="Loading budget variance…" />;
  if (error) return <p className="rounded border border-rose-400/40 bg-rose-400/10 p-4 text-sm text-rose-200">{error}</p>;
  if (!variance) return null;

  const currency = variance.currency;
  const exponent = workspace?.currency_exponent ?? 2;
  const axis = Math.max(...rows.map((row) => Math.abs(toChartNumber(row.variance) ?? 0)), 1);

  return (
    <div className="space-y-4">
      <PageHeader
        title="Budget variance"
        description={`Actual vs budget · ${periodLabel(period)} · ranking and favourability are kernel output.`}
        actions={<Pill value={variance.comparison_basis} tone="border-sky-400/40 bg-sky-400/10 text-sky-300" />}
      />

      <Card>
        <div className="grid gap-3 md:grid-cols-3">
          <label className="text-xs text-slate-400">
            Filter account
            <input
              className="mt-1 w-full"
              placeholder="Name or code"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </label>
          <label className="text-xs text-slate-400">
            Favourability
            <select className="mt-1 w-full" value={favour} onChange={(event) => setFavour(event.target.value)}>
              <option value="all">All</option>
              <option value="favourable">Favourable</option>
              <option value="unfavourable">Unfavourable</option>
              <option value="neutral">Neutral</option>
            </select>
          </label>
          <label className="text-xs text-slate-400">
            Minimum absolute variance ({currency})
            <input
              className="mt-1 w-full"
              inputMode="decimal"
              placeholder="e.g. 500"
              value={minAbs}
              onChange={(event) => setMinAbs(event.target.value)}
            />
          </label>
        </div>
      </Card>

      <Card>
        <SectionTitle
          title="Variance contributions"
          hint="Sorted by absolute financial impact. Zero-budget percentages are reported as n/a, never as zero."
        />
        {rows.length === 0 ? (
          <p className="text-sm text-slate-400">No variance line matches the current filters.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="financial">
              <thead>
                <tr>
                  <th style={{ minWidth: 230 }}>Account</th>
                  <th className="text-right">Actual</th>
                  <th className="text-right">Budget</th>
                  <th className="text-right">Variance</th>
                  <th className="text-right">Variance %</th>
                  <th>Impact</th>
                  <th>Favourability</th>
                  <th>Evidence</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((line: VarianceLine) => (
                  <tr key={line.cell_key}>
                    <td>
                      <div className="text-slate-200">{line.account_name}</div>
                      <div className="text-xs text-slate-500">{line.account_code ?? line.kind}</div>
                    </td>
                    <td className="num">
                      {line.actual === null ? (
                        <span className="text-amber-300">{line.missing_reason ?? "unavailable"}</span>
                      ) : (
                        <Money value={line.actual} currency={currency} exponent={exponent} />
                      )}
                    </td>
                    <td className="num">
                      {line.budget === null ? (
                        <span className="text-amber-300">{line.missing_reason ?? "unavailable"}</span>
                      ) : (
                        <Money value={line.budget} currency={currency} exponent={exponent} />
                      )}
                    </td>
                    <td className="num">
                      {line.variance ? <Money value={line.variance} currency={currency} exponent={exponent} signed /> : "—"}
                    </td>
                    <td className="num">
                      {line.zero_budget ? <span className="text-amber-300">n/a</span> : <Ratio value={line.variance_pct} />}
                    </td>
                    <td className="w-32">
                      <Bar
                        value={toChartNumber(line.variance)}
                        max={axis}
                        tone={line.favourability === "unfavourable" ? "rose" : "emerald"}
                      />
                    </td>
                    <td>
                      <Pill value={line.favourability ?? "neutral"} />
                    </td>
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
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="mt-3 text-xs text-slate-500">{variance.comparison_basis} · {rows.length} line(s) shown.</p>
      </Card>
      {drawer}
    </div>
  );
}
