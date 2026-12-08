import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import {
  Card,
  EmptyState,
  FavourabilityTag,
  Loading,
  MetricCard,
  Money,
  PageHeader,
  Pill,
  Points,
  Ratio,
  SectionTitle,
  VarianceBar,
  useEvidenceDrawer,
} from "../components/ui";
import { periodLabel, toChartNumber } from "../format";
import { useApp } from "../store";
import type { Contribution, OverviewKpi, OverviewPayload, PnlLine, PnlPayload, QualityPayload } from "../types";

export default function OverviewPage() {
  const { workspaceId, snapshotId, period, workspace } = useApp();
  const [overview, setOverview] = useState<OverviewPayload | null>(null);
  const [quality, setQuality] = useState<QualityPayload | null>(null);
  const [pnl, setPnl] = useState<PnlPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const { open, drawer } = useEvidenceDrawer();

  useEffect(() => {
    if (!workspaceId || !snapshotId || !period) return;
    let cancelled = false;
    setLoading(true);
    Promise.all([
      api.overview(workspaceId, snapshotId, period),
      api.quality(workspaceId, snapshotId, period),
      api.pnl(workspaceId, snapshotId, period),
    ])
      .then(([overviewBody, qualityBody, pnlBody]) => {
        if (cancelled) return;
        setOverview(overviewBody.overview);
        setQuality(qualityBody.quality);
        setPnl(pnlBody.pnl);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "the overview could not be loaded");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, snapshotId, period]);

  const revenueLines = useMemo(
    () => (pnl?.lines ?? []).filter((line) => line.kind === "leaf" && line.account_type === "revenue"),
    [pnl],
  );

  if (!workspaceId || !snapshotId || !period) {
    return (
      <EmptyState
        title="No financial context selected"
        body="Select or initialise a workspace to load the executive overview."
      />
    );
  }
  if (loading) return <Loading label="Loading executive overview…" />;
  if (error) return <p className="rounded border border-rose-400/40 bg-rose-400/10 p-4 text-sm text-rose-200">{error}</p>;
  if (!overview) return null;

  const currency = overview.currency;
  const exponent = workspace?.currency_exponent ?? 2;
  const grossMargin = overview.margins.gross_margin;
  const operatingMargin = overview.margins.operating_margin;
  const qualityCounts = overview.data_quality.counts;
  const verification = overview.verification;
  const grossCell = pnl?.lines.find((line) => line.kind === "gross_profit")?.cell_key;
  const operatingCell = pnl?.lines.find((line) => line.kind === "operating_result")?.cell_key;
  const axis = Math.max(
    Math.abs(toChartNumber(overview.gross_profit.variance) ?? 0),
    Math.abs(toChartNumber(overview.operating_result.variance) ?? 0),
    Math.abs(toChartNumber(overview.revenue.variance) ?? 0),
    1,
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title="Executive overview"
        description={`${workspace?.name ?? "Workspace"} · ${periodLabel(period)} · actual vs budget on the kernel's exact values.`}
        actions={
          <>
            <Pill value={overview.comparison_basis} tone="border-sky-400/40 bg-sky-400/10 text-sky-300" />
            <span className="hidden text-xs text-slate-500 md:inline">
              Snapshot <span className="font-mono">{overview.snapshot_id}</span>
            </span>
          </>
        }
      />

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-5">
        <MetricCard
          label="Revenue (total)"
          value={<Money value={overview.revenue.actual} currency={currency} exponent={exponent} />}
          actual={overview.revenue.actual}
          budget={overview.revenue.budget}
          variance={overview.revenue.variance}
          variancePct={overview.revenue.variance_pct}
          varianceUnavailable={overview.revenue.missing_reason}
          favourability={overview.revenue.favourability}
          statusNote={
            overview.revenue.actual === null
              ? `unavailable (${overview.revenue.missing_reason ?? "missing input"})`
              : null
          }
          onOpenEvidence={() =>
            document.getElementById("revenue-composition")?.scrollIntoView({ behavior: "smooth" })
          }
        />
        <MetricCard
          label="Gross profit"
          value={<Money value={overview.gross_profit.actual} currency={currency} exponent={exponent} />}
          actual={overview.gross_profit.actual}
          budget={overview.gross_profit.budget}
          variance={overview.gross_profit.variance}
          variancePct={overview.gross_profit.variance_pct}
          varianceUnavailable={overview.gross_profit.missing_reason}
          favourability={overview.gross_profit.favourability}
          onOpenEvidence={grossCell ? () => open(grossCell) : undefined}
        />
        <MetricCard
          label="Operating result"
          value={<Money value={overview.operating_result.actual} currency={currency} exponent={exponent} />}
          actual={overview.operating_result.actual}
          budget={overview.operating_result.budget}
          variance={overview.operating_result.variance}
          variancePct={overview.operating_result.variance_pct}
          varianceUnavailable={overview.operating_result.missing_reason}
          favourability={overview.operating_result.favourability}
          onOpenEvidence={operatingCell ? () => open(operatingCell) : undefined}
        />
        <MarginCard title="Gross margin" currency={currency} margin={grossMargin} />
        <MarginCard title="Operating margin" currency={currency} margin={operatingMargin} />
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <SectionTitle
            title="Actual vs budget"
            hint="Each row is one aggregate metric: variance = actual − budget, variance % = variance / |budget|."
          />
          <div className="overflow-x-auto">
            <table className="financial">
              <thead>
                <tr>
                  <th>Metric</th>
                  <th className="text-right">Actual</th>
                  <th className="text-right">Budget</th>
                  <th className="text-right">Variance</th>
                  <th className="text-right">Variance %</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["Revenue", overview.revenue],
                    ["Gross profit", overview.gross_profit],
                    ["Operating result", overview.operating_result],
                  ] as [string, OverviewKpi][]
                ).map(([label, kpi]) => (
                  <tr key={label}>
                    <td className="text-slate-200">{label}</td>
                    <td className="num whitespace-nowrap">
                      {kpi.actual === null ? <Missing /> : <Money value={kpi.actual} currency={currency} exponent={exponent} />}
                    </td>
                    <td className="num whitespace-nowrap">
                      {kpi.budget === null ? <Missing /> : <Money value={kpi.budget} currency={currency} exponent={exponent} />}
                    </td>
                    <td className="num whitespace-nowrap">
                      {kpi.variance === null ? (
                        <Missing reason={kpi.missing_reason} />
                      ) : (
                        <Money value={kpi.variance} currency={currency} exponent={exponent} signed />
                      )}
                    </td>
                    <td className="num whitespace-nowrap">
                      {kpi.variance_pct === null ? (
                        <span className="text-amber-300">
                          {kpi.zero_budget ? "no ratio (zero budget)" : "unavailable"}
                        </span>
                      ) : (
                        <Ratio value={kpi.variance_pct} />
                      )}
                    </td>
                    <td>
                      <FavourabilityTag value={kpi.favourability} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card>
          <SectionTitle
            title="Signed variance"
            hint="Bars share one axis and a true zero baseline; sign and favourability come from the kernel."
          />
          <div className="space-y-3">
            {(
              [
                ["Revenue", overview.revenue],
                ["Gross profit", overview.gross_profit],
                ["Operating result", overview.operating_result],
              ] as [string, OverviewKpi][]
            ).map(([label, kpi]) => {
              const numeric = toChartNumber(kpi.variance);
              return (
                <div key={label}>
                  <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                    <span className="text-slate-300">{label}</span>
                    <span className="flex items-center gap-2 tabular text-slate-200">
                      {numeric === null ? (
                        <span className="text-amber-300">unavailable</span>
                      ) : (
                        <Money value={kpi.variance} currency={currency} exponent={exponent} signed />
                      )}
                      <FavourabilityTag value={kpi.favourability} />
                    </span>
                  </div>
                  <VarianceBar
                    value={numeric}
                    axis={axis}
                    tone={kpi.favourability === "unfavourable" ? "rose" : kpi.favourability ? "emerald" : "slate"}
                    label={`${label} variance bar`}
                  />
                </div>
              );
            })}
          </div>
          <p className="mt-3 text-xs text-slate-500">
            This snapshot covers one reporting period, so no trend series is shown or invented.
          </p>
        </Card>
      </div>

      <Card className="scroll-mt-20" as="section">
        <div id="revenue-composition" />
        <SectionTitle
          title="Revenue composition (account level)"
          hint="Leaf accounts behind the aggregate. These are individual accounts, not the total above."
          right={<Pill value={`${revenueLines.length} accounts`} />}
        />
        <div className="overflow-x-auto">
          <table className="financial">
            <thead>
              <tr>
                <th>Account</th>
                <th className="text-right">Actual</th>
                <th className="text-right">Budget</th>
                <th>Evidence</th>
              </tr>
            </thead>
            <tbody>
              {revenueLines.map((line: PnlLine) => (
                <tr key={line.cell_key}>
                  <td>
                    <span className="text-slate-200">{line.account_name}</span>
                    <span className="ml-2 font-mono text-[10px] text-slate-500">{line.account_code}</span>
                  </td>
                  <td className="num whitespace-nowrap">{line.actual === null ? <Missing /> : <Money value={line.actual} currency={currency} exponent={exponent} />}</td>
                  <td className="num whitespace-nowrap">{line.budget === null ? <Missing /> : <Money value={line.budget} currency={currency} exponent={exponent} />}</td>
                  <td>
                    <button
                      type="button"
                      className="rounded border border-white/15 px-2 py-0.5 text-[11px] text-slate-300 hover:bg-white/5"
                      onClick={() => open(line.cell_key)}
                    >
                      Open
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <ContributionList
          title="Largest favourable contributions"
          rows={overview.top_favourable}
          currency={currency}
          exponent={exponent}
          empty="No favourable contributions are recorded for this period."
        />
        <ContributionList
          title="Largest unfavourable contributions"
          rows={overview.top_unfavourable}
          currency={currency}
          exponent={exponent}
          empty="No unfavourable contributions are recorded for this period."
        />
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <SectionTitle title="Data quality" hint="Counts describe stored rows; unavailable is never reported as zero." />
          {quality ? (
            <div className="space-y-2">
              <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
                {[
                  ["Rows read", quality.counts.rows_read],
                  ["Accepted", quality.counts.accepted],
                  ["Warnings", quality.counts.warning],
                  ["Blocked", quality.counts.blocked],
                ].map(([label, value]) => (
                  <div key={label as string} className="rounded border border-white/10 bg-navy-950/50 p-2">
                    <p className="label">{label as string}</p>
                    <p className="mt-0.5 text-lg font-semibold tabular text-slate-100">{value as number}</p>
                  </div>
                ))}
              </div>
              {quality.datasets.map((row) => (
                <div key={row.dataset} className="flex items-center justify-between gap-2 text-sm">
                  <span className="text-slate-300">{row.dataset}</span>
                  <span className="flex items-center gap-2 text-xs text-slate-400">
                    {row.rows_read ?? "unavailable"} stored rows
                    <Pill value={row.status} />
                  </span>
                </div>
              ))}
              {qualityCounts.counts_complete ? (
                <p className="text-xs text-emerald-300">All datasets reported measured counts.</p>
              ) : (
                <p className="text-xs text-amber-300">At least one dataset count is unavailable.</p>
              )}
            </div>
          ) : (
            <p className="text-sm text-slate-400">Data quality could not be loaded.</p>
          )}
        </Card>

        <Card>
          <SectionTitle
            title="Verification summary"
            hint="Machine verification only; human annotations never create a verified status."
            right={<a className="text-xs text-sky-300 underline" href="#/verification">Open centre</a>}
          />
          <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-3">
            {["verified", "unsupported", "unverifiable", "human_annotated", "rejected"].map((status) => (
              <div key={status} className="rounded border border-white/10 bg-navy-950/50 px-2 py-1.5">
                <Pill value={status} />
                <p className="mt-1 tabular text-lg font-semibold text-slate-100">{verification[status] ?? 0}</p>
              </div>
            ))}
          </div>
          <p className="mt-2 text-xs text-slate-500">
            Counts are for this snapshot&apos;s ledger entries; a model response is never described as
            wholly verified.
          </p>
        </Card>
      </div>
      {drawer}
    </div>
  );
}

function Missing({ reason }: { reason?: string | null }) {
  return <span className="text-amber-300">{reason ? reason.replace(/_/g, " ") : "unavailable"}</span>;
}

function MarginCard({
  title,
  margin,
  currency,
}: {
  title: string;
  currency: string;
  margin: OverviewPayload["margins"][string] | undefined;
}) {
  if (!margin) {
    return (
      <div className="card p-3.5">
        <p className="label">{title}</p>
        <p className="mt-2 text-sm text-amber-300">unavailable</p>
      </div>
    );
  }
  return (
    <div className="card p-3.5">
      <p className="label">{title}</p>
      <p className="mt-1.5 text-2xl font-semibold tabular text-slate-50">
        {margin.actual === null ? <span className="text-sm text-amber-300">unavailable</span> : <Ratio value={margin.actual} />}
      </p>
      <dl className="mt-2 space-y-1 text-xs">
        <div className="flex items-baseline justify-between gap-2">
          <dt className="text-slate-500">Budget</dt>
          <dd className="tabular text-slate-300">
            {margin.budget === null ? (
              <span className="text-amber-300">{margin.reason_budget?.replace(/_/g, " ") ?? "unavailable"}</span>
            ) : (
              <Ratio value={margin.budget} />
            )}
          </dd>
        </div>
        <div className="flex items-baseline justify-between gap-2">
          <dt className="text-slate-500">Change</dt>
          <dd className="tabular text-slate-200">
            {margin.difference === null ? (
              <span className="text-amber-300">unavailable</span>
            ) : (
              <Points value={margin.difference} />
            )}
          </dd>
        </div>
      </dl>
      <div className="mt-2">
        <FavourabilityTag value={margin.favourability} />
      </div>
      <p className="mt-1 text-[10px] text-slate-500">{currency} · margin of revenue</p>
    </div>
  );
}

function ContributionList({
  title,
  rows,
  currency,
  exponent,
  empty,
}: {
  title: string;
  rows: Contribution[];
  currency: string;
  exponent: number;
  empty: string;
}) {
  return (
    <Card>
      <SectionTitle title={title} hint="Account-level variance decomposition — not a proven business cause." />
      {rows.length === 0 ? (
        <p className="text-sm text-slate-400">{empty}</p>
      ) : (
        <div className="space-y-1.5">
          {rows.map((row) => (
            <div key={row.contribution_id} className="flex items-center justify-between gap-3 border-b border-white/5 pb-1.5 text-sm last:border-0">
              <div className="min-w-0">
                <p className="truncate text-slate-200">{row.account_name}</p>
                <p className="text-[11px] text-slate-500">
                  {row.account_code ?? "—"} · {row.evidence_row_ids.length} source row(s)
                </p>
              </div>
              <div className="shrink-0 text-right">
                <Money value={row.signed_contribution} currency={currency} exponent={exponent} signed />
                <div className="mt-0.5">
                  <FavourabilityTag value={row.favourability} />
                </div>
              </div>
            </div>
          ))}
          <a className="inline-block pt-1 text-xs text-sky-300 underline" href="#/drivers">
            Investigate all drivers
          </a>
        </div>
      )}
    </Card>
  );
}
