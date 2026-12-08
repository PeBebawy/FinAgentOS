import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, ApiError } from "../api";
import {
  classNames,
  formatMoney,
  formatPctPoints,
  formatRatioPercent,
  labelToken,
  STATUS_TONE,
} from "../format";
import { useApp } from "../store";
import type { EvidencePayload } from "../types";

export function Card({
  children,
  className,
  as: Tag = "section",
}: {
  children: ReactNode;
  className?: string;
  as?: "section" | "div" | "article";
}) {
  return <Tag className={classNames("card min-w-0 p-4", className)}>{children}</Tag>;
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="flex flex-col gap-3 border-b border-white/10 pb-4 md:flex-row md:items-end md:justify-between">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-50">{title}</h1>
        {description ? <p className="mt-1 max-w-3xl text-sm text-slate-400">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}

export function SectionTitle({
  title,
  hint,
  right,
}: {
  title: string;
  hint?: string;
  right?: ReactNode;
}) {
  return (
    <div className="mb-3 flex items-start justify-between gap-3">
      <div>
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">{title}</h2>
        {hint ? <p className="mt-1 text-xs text-slate-500">{hint}</p> : null}
      </div>
      {right}
    </div>
  );
}

export function Pill({ value, tone }: { value: string; tone?: string }) {
  const classes = tone ?? STATUS_TONE[value] ?? "border-slate-500/40 bg-slate-500/10 text-slate-300";
  return (
    <span
      className={classNames(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium",
        classes,
      )}
    >
      {labelToken(value)}
    </span>
  );
}

const FAVOURABILITY: Record<string, { symbol: string; tone: string }> = {
  favourable: { symbol: "▲", tone: "border-emerald-400/40 bg-emerald-400/10 text-emerald-300" },
  unfavourable: { symbol: "▼", tone: "border-rose-400/40 bg-rose-400/10 text-rose-300" },
  neutral: { symbol: "■", tone: "border-slate-400/40 bg-slate-400/10 text-slate-300" },
};

/**
 * Variance favourability, taken verbatim from the kernel. The glyph keeps the
 * status readable without colour; colour only reinforces it.
 */
export function FavourabilityTag({ value }: { value: string | null | undefined }) {
  if (!value) {
    return <span className="text-xs text-slate-500">no comparison</span>;
  }
  const meta = FAVOURABILITY[value] ?? {
    symbol: "■",
    tone: "border-slate-400/40 bg-slate-400/10 text-slate-300",
  };
  return (
    <span
      className={classNames(
        "inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-0.5 text-[11px] font-medium",
        meta.tone,
      )}
    >
      <span aria-hidden="true">{meta.symbol}</span>
      {value}
    </span>
  );
}

export function Money({
  value,
  currency,
  exponent,
  signed,
  className,
}: {
  value: string | null | undefined;
  currency?: string;
  exponent?: number;
  signed?: boolean;
  className?: string;
}) {
  const { workspace } = useApp();
  return (
    <span className={classNames("tabular", className)}>
      {formatMoney(value, currency ?? workspace?.currency, exponent ?? workspace?.currency_exponent ?? 2, {
        signed,
      })}
    </span>
  );
}

export function Ratio({ value, className }: { value: string | null | undefined; className?: string }) {
  return <span className={classNames("tabular", className)}>{formatRatioPercent(value)}</span>;
}

export function Points({ value, className }: { value: string | null | undefined; className?: string }) {
  return <span className={classNames("tabular", className)}>{formatPctPoints(value)}</span>;
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-3 rounded-lg border border-white/10 bg-navy-900/60 p-6 text-sm text-slate-400">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-600 border-t-emerald-400" />
      {label}
    </div>
  );
}

export function EmptyState({ title, body, action }: { title: string; body: string; action?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-white/15 bg-navy-900/40 p-8 text-center">
      <p className="text-sm font-medium text-slate-200">{title}</p>
      <p className="mx-auto mt-1 max-w-lg text-sm text-slate-400">{body}</p>
      {action ? <div className="mt-4 flex justify-center">{action}</div> : null}
    </div>
  );
}

export function ErrorBanner() {
  const { error, clearError } = useApp();
  if (!error) return null;
  return (
    <div
      role="alert"
      className="flex items-start justify-between gap-3 rounded-lg border border-rose-400/40 bg-rose-400/10 px-4 py-3 text-sm text-rose-200"
    >
      <span>{error}</span>
      <button type="button" className="shrink-0 text-rose-200 underline" onClick={clearError}>
        Dismiss
      </button>
    </div>
  );
}

/**
 * One headline metric with its comparison facts.
 *
 * The headline colour describes the *actual* result, so a loss is never
 * painted as profit. Favourability of the comparison is a separate,
 * text-labelled tag supplied by the kernel. The two are deliberately
 * independent, and unavailable values stay unavailable rather than 0.
 */
export function MetricCard({
  label,
  value,
  valueKind = "amount",
  currency,
  exponent,
  actual,
  budget,
  variance,
  variancePct,
  varianceUnavailable,
  favourability,
  statusNote,
  onOpenEvidence,
}: {
  label: string;
  value: ReactNode;
  valueKind?: "amount" | "ratio";
  currency?: string;
  exponent?: number;
  actual?: string | null;
  budget?: string | null;
  variance?: string | null;
  variancePct?: string | null;
  varianceUnavailable?: string | null;
  favourability?: string | null;
  statusNote?: string | null;
  onOpenEvidence?: () => void;
}) {
  const negativeActual =
    valueKind === "amount" && actual !== null && actual !== undefined ? actual.startsWith("-") : false;
  return (
    <div className="card p-3.5">
      <div className="flex items-center justify-between gap-2">
        <p className="label truncate">{label}</p>
        {negativeActual ? (
          <span className="rounded border border-rose-400/40 bg-rose-400/10 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-rose-300">
            loss
          </span>
        ) : null}
      </div>
      <p
        className={classNames(
          "mt-1.5 text-2xl font-semibold tabular",
          negativeActual ? "text-rose-200" : "text-slate-50",
        )}
      >
        {value}
      </p>
      <dl className="mt-2 space-y-1 text-xs">
        <div className="flex items-baseline justify-between gap-2">
          <dt className="text-slate-500">Budget</dt>
          <dd className="tabular text-slate-300">
            {budget === null || budget === undefined ? (
              <span className="text-amber-300">unavailable</span>
            ) : (
              <Money value={budget} currency={currency} exponent={exponent} />
            )}
          </dd>
        </div>
        <div className="flex items-baseline justify-between gap-2">
          <dt className="text-slate-500">Variance</dt>
          <dd className="tabular text-slate-200">
            {variance === null || variance === undefined ? (
              <span className="text-amber-300">{labelToken(varianceUnavailable) || "unavailable"}</span>
            ) : (
              <Money value={variance} currency={currency} exponent={exponent} signed />
            )}
          </dd>
        </div>
        <div className="flex items-baseline justify-between gap-2">
          <dt className="text-slate-500">Variance %</dt>
          <dd className="tabular text-slate-300">
            {variancePct === null || variancePct === undefined ? (
              <span className="text-amber-300">
                {varianceUnavailable === "zero_budget" ? "no ratio (zero budget)" : "unavailable"}
              </span>
            ) : (
              formatRatioPercent(variancePct)
            )}
          </dd>
        </div>
      </dl>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <FavourabilityTag value={favourability} />
        {onOpenEvidence ? (
          <button
            type="button"
            className="rounded border border-white/15 px-2 py-0.5 text-[11px] text-slate-300 hover:bg-white/5"
            onClick={onOpenEvidence}
          >
            Evidence
          </button>
        ) : null}
      </div>
      {statusNote ? <p className="mt-2 text-[11px] text-amber-300">{statusNote}</p> : null}
    </div>
  );
}

/**
 * Presentation-only diverging bar with a real zero baseline.
 *
 * `value` and `axis` are plain numbers converted by `toChartNumber` from the
 * kernel's decimal strings; no authoritative figure is recomputed here.
 */
export function VarianceBar({
  value,
  axis,
  tone,
  label,
}: {
  value: number | null;
  axis: number;
  tone?: "emerald" | "rose" | "slate";
  label?: string;
}) {
  if (value === null || axis <= 0) {
    return <div className="h-2 w-full rounded bg-white/5" aria-hidden="true" />;
  }
  const pct = Math.min(50, (Math.abs(value) / axis) * 50);
  const colour =
    tone === "rose" ? "bg-rose-400/80" : tone === "slate" ? "bg-slate-500/70" : "bg-emerald-400/80";
  return (
    <div
      className="relative h-2 w-full rounded bg-white/5"
      role="img"
      aria-label={label ?? `signed variance bar, ${value}`}
    >
      <span className="absolute inset-y-0 left-1/2 w-px bg-white/20" aria-hidden="true" />
      <span
        className={classNames("absolute inset-y-0 rounded", colour)}
        style={value >= 0 ? { left: "50%", width: `${pct}%` } : { right: "50%", width: `${pct}%` }}
      />
    </div>
  );
}

export function Bar({
  value,
  max,
  tone = "emerald",
}: {
  value: number | null;
  max: number;
  tone?: "emerald" | "rose" | "slate";
}) {
  const width = value === null || max <= 0 ? 0 : Math.min(100, (Math.abs(value) / max) * 100);
  const colour =
    tone === "rose" ? "bg-rose-400/70" : tone === "slate" ? "bg-slate-500/70" : "bg-emerald-400/70";
  return (
    <div className="h-2 w-full rounded bg-white/5" aria-hidden="true">
      <div className={classNames("h-2 rounded", colour)} style={{ width: `${width}%` }} />
    </div>
  );
}

export function KeyValue({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-white/5 py-1.5 text-sm last:border-0">
      <dt className="text-slate-400">{label}</dt>
      <dd className="max-w-[65%] break-words text-right text-slate-200">{children}</dd>
    </div>
  );
}

const PAGE_SIZE = 25;

export function EvidenceDrawer({
  cellKey,
  onClose,
}: {
  cellKey: string | null;
  onClose: () => void;
}) {
  const { workspaceId, snapshotId, workspace, period } = useApp();
  const [page, setPage] = useState(1);
  const [data, setData] = useState<EvidencePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setPage(1);
  }, [cellKey]);

  useEffect(() => {
    if (!cellKey || !workspaceId || !snapshotId) return;
    let cancelled = false;
    setLoading(true);
    api
      .evidence(workspaceId, snapshotId, cellKey, page, PAGE_SIZE)
      .then((body) => {
        if (!cancelled) {
          setData(body.evidence);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "evidence unavailable");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [cellKey, workspaceId, snapshotId, page]);

  useEffect(() => {
    if (!cellKey) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [cellKey, onClose]);

  if (!cellKey) return null;

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/50" role="dialog" aria-modal="true" aria-label="Source evidence">
      <button type="button" className="flex-1 cursor-default" aria-label="Close evidence" onClick={onClose} />
      <aside className="flex h-full w-full max-w-2xl flex-col overflow-y-auto border-l border-white/10 bg-navy-900 p-5 shadow-2xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="label">Source evidence</p>
            <h2 className="mt-1 break-all text-sm font-semibold text-slate-100">{cellKey}</h2>
          </div>
          <button
            type="button"
            className="rounded border border-white/15 px-2 py-1 text-xs text-slate-300 hover:bg-white/5"
            onClick={onClose}
          >
            Close
          </button>
        </div>

        {loading ? <div className="mt-6"><Loading label="Loading evidence…" /></div> : null}
        {error ? <p className="mt-6 rounded border border-rose-400/40 bg-rose-400/10 p-3 text-sm text-rose-200">{error}</p> : null}

        {data ? (
          <div className="mt-5 space-y-5">
            <dl className="rounded border border-white/10 bg-navy-950/60 p-3">
              <KeyValue label="Snapshot">
                <span className="font-mono text-xs">{snapshotId}</span>
              </KeyValue>
              <KeyValue label="Workspace">{workspace?.name ?? workspaceId}</KeyValue>
              <KeyValue label="Dataset">
                {data.rows[0]?.dataset ?? "—"}
                {data.rows[0]?.batch_id ? (
                  <span className="block font-mono text-[10px] text-slate-500">{data.rows[0].batch_id}</span>
                ) : null}
              </KeyValue>
              <KeyValue label="Account">{data.cell.account_id ?? "—"}</KeyValue>
              <KeyValue label="Period">{data.cell.period ?? period ?? "—"}</KeyValue>
              <KeyValue label="Currency">{data.cell.currency}</KeyValue>
              <KeyValue label="Comparison basis">{labelToken(data.cell.comparison_basis)}</KeyValue>
              <KeyValue label="Unit">
                {data.cell.unit.kind} / 10^{data.cell.unit.scale}
              </KeyValue>
              <KeyValue label="Authoritative value">
                {data.cell.value === null ? (
                  <span className="text-amber-300">unavailable ({labelToken(data.cell.value_reason)})</span>
                ) : (
                  <Money value={data.cell.value} currency={data.cell.currency} signed />
                )}
              </KeyValue>
              <KeyValue label="Formula">{data.cell.formula}</KeyValue>
              <KeyValue label="Evidence available">
                {data.evidence_available ? "yes" : "incomplete"}
              </KeyValue>
              <KeyValue label="Source rows">{data.row_count}</KeyValue>
              <KeyValue label="Source digest">
                <span className="break-all font-mono text-[10px]">
                  {data.lineage.source_sha256s[0] ?? "—"}
                </span>
              </KeyValue>
            </dl>

            {data.missing_row_count > 0 ? (
              <p className="rounded border border-amber-400/40 bg-amber-400/10 p-3 text-xs text-amber-200">
                {data.missing_row_count} cited source row(s) are no longer stored; the evidence is incomplete.
              </p>
            ) : null}

            <div className="overflow-x-auto rounded border border-white/10">
              <table className="financial">
                <thead>
                  <tr>
                    <th>Row</th>
                    <th>Dataset</th>
                    <th>Period</th>
                    <th className="text-right">Amount</th>
                    <th>Source SHA-256</th>
                    <th>Dimensions</th>
                  </tr>
                </thead>
                <tbody>
                  {data.rows.map((row) => (
                    <tr key={row.row_id}>
                      <td className="font-mono text-xs">{row.row_id}</td>
                      <td className="text-xs">
                        {row.dataset ?? "—"}
                        <div className="text-[10px] text-slate-500">{row.batch_id}</div>
                      </td>
                      <td className="text-xs">{row.period}</td>
                      <td className="num">
                        <Money value={row.amount} currency={row.currency} />
                      </td>
                      <td className="max-w-[9rem] break-all font-mono text-[10px] text-slate-400">
                        {row.source_sha256 ? `${row.source_sha256.slice(0, 16)}…` : "—"}
                      </td>
                      <td className="text-xs text-slate-400">
                        {Object.entries(row.dimensions).map(([key, value]) => (
                          <div key={key}>
                            <span className="text-slate-500">{key}:</span> {value}
                          </div>
                        ))}
                        {row.description ? <div className="mt-1 italic text-slate-400">{row.description}</div> : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>
                Page {data.page} · {data.row_count} row(s)
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={data.page <= 1}
                  className="rounded border border-white/15 px-2 py-1 disabled:opacity-40"
                  onClick={() => setPage((current) => Math.max(1, current - 1))}
                >
                  Previous
                </button>
                <button
                  type="button"
                  disabled={!data.has_more}
                  className="rounded border border-white/15 px-2 py-1 disabled:opacity-40"
                  onClick={() => setPage((current) => current + 1)}
                >
                  Next
                </button>
              </div>
            </div>
          </div>
        ) : null}
      </aside>
    </div>
  );
}

export function useEvidenceDrawer() {
  const [cellKey, setCellKey] = useState<string | null>(null);
  const drawer = useMemo(
    () => <EvidenceDrawer cellKey={cellKey} onClose={() => setCellKey(null)} />,
    [cellKey],
  );
  return { open: setCellKey, drawer };
}
