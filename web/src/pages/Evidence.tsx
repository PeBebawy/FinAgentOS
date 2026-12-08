import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import { Card, EmptyState, Loading, Money, PageHeader, SectionTitle, useEvidenceDrawer } from "../components/ui";
import { periodLabel } from "../format";
import { useApp } from "../store";
import type { PnlPayload } from "../types";

export default function EvidencePage() {
  const { workspaceId, snapshotId, period, workspace } = useApp();
  const [pnl, setPnl] = useState<PnlPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("");
  const { open, drawer } = useEvidenceDrawer();

  useEffect(() => {
    if (!workspaceId || !snapshotId || !period) return;
    let cancelled = false;
    setLoading(true);
    api
      .pnl(workspaceId, snapshotId, period)
      .then((body) => {
        if (!cancelled) {
          setPnl(body.pnl);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "the evidence index could not be loaded");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, snapshotId, period]);

  const lines = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    return (pnl?.lines ?? []).filter((line) =>
      needle === "" ? true : `${line.account_name} ${line.account_code ?? ""}`.toLowerCase().includes(needle),
    );
  }, [pnl, filter]);

  if (!workspaceId || !snapshotId || !period) {
    return <EmptyState title="No financial context" body="Select a workspace and snapshot to inspect source evidence." />;
  }
  if (loading) return <Loading label="Loading the evidence index…" />;
  if (error) return <p className="rounded border border-rose-400/40 bg-rose-400/10 p-4 text-sm text-rose-200">{error}</p>;
  if (!pnl) return null;

  const exponent = workspace?.currency_exponent ?? 2;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Source evidence"
        description={`Bounded drill-through from an authorised financial cell to stored import rows · ${periodLabel(period)}.`}
      />
      <Card>
        <SectionTitle
          title="Financial cells"
          hint="Only cells of this verified snapshot are listed; no filesystem navigation is exposed."
          right={
            <input
              placeholder="Filter cells"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
            />
          }
        />
        <div className="overflow-x-auto">
          <table className="financial">
            <thead>
              <tr>
                <th style={{ minWidth: 250 }}>Cell</th>
                <th>Period</th>
                <th className="text-right">Value</th>
                <th>Unavailable reason</th>
                <th>Source rows</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {lines.map((line) => (
                <tr key={line.cell_key}>
                  <td>
                    <div className="text-slate-200">{line.account_name}</div>
                    <div className="break-all font-mono text-[11px] text-slate-500">{line.cell_key}</div>
                  </td>
                  <td className="text-xs">{line.period}</td>
                  <td className="num">
                    {line.actual === null ? (
                      <span className="text-amber-300">unavailable</span>
                    ) : (
                      <Money value={line.actual} currency={line.currency} exponent={exponent} />
                    )}
                  </td>
                  <td className="text-xs text-amber-300">{line.missing_reason ?? "—"}</td>
                  <td className="text-xs">{line.evidence.row_ids.length}</td>
                  <td>
                    <button
                      type="button"
                      className="rounded border border-white/15 px-2 py-1 text-xs text-slate-300 hover:bg-white/5"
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
      {drawer}
    </div>
  );
}
