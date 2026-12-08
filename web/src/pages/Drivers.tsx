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
  SectionTitle,
} from "../components/ui";
import { periodLabel, toChartNumber } from "../format";
import { useApp } from "../store";
import type { Decomposition, DriversPayload } from "../types";

interface ContributionEvidenceRow {
  row_id: string;
  dataset: string;
  batch_id: string;
  period: string;
  currency: string;
  amount: string;
  source_sha256: string | null;
  dimensions: Record<string, string>;
}

interface ContributionEvidence {
  contribution_id: string;
  account_name: string;
  signed_contribution: string | null;
  evidence_status: string;
  row_count: number;
  rows: ContributionEvidenceRow[];
}

export default function DriversPage() {
  const { workspaceId, snapshotId, period, workspace } = useApp();
  const [drivers, setDrivers] = useState<DriversPayload | null>(null);
  const [decomposition, setDecomposition] = useState<Decomposition | null>(null);
  const [selected, setSelected] = useState("operating_result");
  const [leaf, setLeaf] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [contribution, setContribution] = useState<ContributionEvidence | null>(null);

  const leafAccounts = useMemo(
    () =>
      (workspace?.accounts ?? []).filter(
        (account) => !account.derived && ["revenue", "cogs", "opex"].includes(account.type),
      ),
    [workspace],
  );

  useEffect(() => {
    if (leaf === "" && leafAccounts.length > 0) setLeaf(leafAccounts[0]?.code ?? "");
  }, [leaf, leafAccounts]);

  useEffect(() => {
    if (!workspaceId || !snapshotId || !period) return;
    let cancelled = false;
    setLoading(true);
    api
      .drivers(workspaceId, snapshotId, period, selected, 15)
      .then((body) => {
        if (!cancelled) {
          setDrivers(body.drivers);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "the ranking could not be loaded");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, snapshotId, period, selected]);

  useEffect(() => {
    if (!workspaceId || !snapshotId || !period || !leaf) return;
    let cancelled = false;
    api
      .decomposition(workspaceId, snapshotId, period, leaf)
      .then((body) => {
        if (!cancelled) setDecomposition(body.decomposition);
      })
      .catch(() => {
        if (!cancelled) setDecomposition(null);
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, snapshotId, period, leaf]);

  if (!workspaceId || !snapshotId || !period) {
    return <EmptyState title="No financial context" body="Select a workspace and snapshot to inspect cost drivers." />;
  }
  if (loading) return <Loading label="Loading contribution ranking…" />;
  if (error) return <p className="rounded border border-rose-400/40 bg-rose-400/10 p-4 text-sm text-rose-200">{error}</p>;
  if (!drivers) return null;

  const currency = drivers.currency;
  const exponent = workspace?.currency_exponent ?? 2;
  const axis = Math.max(...drivers.items.map((row) => Math.abs(toChartNumber(row.signed_contribution) ?? 0)), 1);
  const sections = [
    ["revenue", "Revenue"],
    ["cogs", "COGS"],
    ["opex", "Operating expenses"],
    ["operating_result", "Operating result"],
  ];

  return (
    <div className="space-y-4">
      <PageHeader
        title="Cost drivers"
        description={`Ranked contributions for ${periodLabel(period)} · these are variance decompositions, not proof of business causality.`}
        actions={
          <label className="text-xs text-slate-400">
            Selected line
            <select className="ml-2" value={selected} onChange={(event) => setSelected(event.target.value)}>
              {sections.map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </label>
        }
      />

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <SectionTitle
            title={`Ranked contributions · ${drivers.selected_account_name}`}
            hint={drivers.interpretation_warning}
            right={<Pill value={drivers.status} />}
          />
          <div className="overflow-x-auto">
            <table className="financial">
              <thead>
                <tr>
                  <th>#</th>
                  <th style={{ minWidth: 220 }}>Account</th>
                  <th className="text-right">Actual</th>
                  <th className="text-right">Budget</th>
                  <th className="text-right">Signed impact</th>
                  <th>Impact</th>
                  <th>Favourability</th>
                  <th>Evidence</th>
                </tr>
              </thead>
              <tbody>
                {drivers.items.map((row) => (
                  <tr key={row.contribution_id} className={row.is_other ? "bg-white/[0.03] font-medium" : undefined}>
                    <td className="text-xs text-slate-500">{row.rank ?? "other"}</td>
                    <td>
                      <div className="text-slate-200">{row.account_name}</div>
                      <div className="text-xs text-slate-500">{row.account_code ?? "signed other"}</div>
                    </td>
                    <td className="num">{row.actual ? <Money value={row.actual} currency={currency} exponent={exponent} /> : "—"}</td>
                    <td className="num">{row.budget ? <Money value={row.budget} currency={currency} exponent={exponent} /> : "—"}</td>
                    <td className="num">
                      <Money value={row.signed_contribution} currency={currency} exponent={exponent} signed />
                    </td>
                    <td className="w-28">
                      <Bar
                        value={toChartNumber(row.signed_contribution)}
                        max={axis}
                        tone={row.favourability === "unfavourable" ? "rose" : "emerald"}
                      />
                    </td>
                    <td><Pill value={row.favourability} /></td>
                    <td>
                      <button
                        type="button"
                        className="rounded border border-white/15 px-2 py-1 text-xs text-slate-300 hover:bg-white/5"
                        onClick={() => {
                          if (!workspaceId || !snapshotId || !period) return;
                          void api
                            .contributionEvidence(
                              workspaceId,
                              snapshotId,
                              period,
                              drivers.selected_account,
                              row.contribution_id,
                            )
                            .then((body) =>
                              setContribution(body.contribution_evidence as unknown as ContributionEvidence),
                            )
                            .catch(() => setError("the contribution evidence could not be loaded"));
                        }}
                        title={row.evidence_status}
                      >
                        {row.evidence_status}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <dl className="mt-3 grid gap-2 text-xs text-slate-400 sm:grid-cols-4">
            <div>
              <dt className="label">Total variance</dt>
              <dd><Money value={drivers.total_variance} currency={currency} exponent={exponent} signed /></dd>
            </div>
            <div>
              <dt className="label">Presented sum</dt>
              <dd><Money value={drivers.sum_presented} currency={currency} exponent={exponent} signed /></dd>
            </div>
            <div>
              <dt className="label">Rounding residual</dt>
              <dd><Money value={drivers.rounding_residual} currency={currency} exponent={exponent} signed /></dd>
            </div>
            <div>
              <dt className="label">Residual bound</dt>
              <dd>{drivers.residual_bound_minor_units ?? "—"} minor units</dd>
            </div>
          </dl>
        </Card>

        <Card>
          <SectionTitle title="Rate / volume decomposition" hint="Only supported when recorded driver assumptions exist." />
          <label className="text-xs text-slate-400">
            Leaf account
            <select className="mt-1 w-full" value={leaf} onChange={(event) => setLeaf(event.target.value)}>
              {leafAccounts.map((account) => (
                <option key={account.code} value={account.code}>{account.name}</option>
              ))}
            </select>
          </label>
          {!decomposition ? (
            <p className="mt-4 text-sm text-slate-400">No decomposition is available for this account.</p>
          ) : decomposition.has_drivers ? (
            <div className="mt-4 space-y-3 text-sm">
              <p className="text-xs text-slate-500">
                Unit: {decomposition.unit ?? "—"} · evidence rows {decomposition.evidence_row_ids.length}
              </p>
              <WaterfallRow label="Total variance" value={decomposition.total_variance} currency={currency} exponent={exponent} />
              <WaterfallRow label="Rate effect" value={decomposition.rate_variance} currency={currency} exponent={exponent} />
              <WaterfallRow label="Volume effect" value={decomposition.volume_variance} currency={currency} exponent={exponent} />
              <WaterfallRow label="Unexplained" value={decomposition.unexplained} currency={currency} exponent={exponent} />
              <WaterfallRow label="Rounding residual" value={decomposition.rounding_residual} currency={currency} exponent={exponent} />
              <div className="rounded border border-amber-400/30 bg-amber-400/10 p-2 text-xs text-amber-200">
                “Unexplained” is the exact residual after the supported rate/volume effects. It is not a cause.
              </div>
            </div>
          ) : (
            <div className="mt-4 rounded border border-amber-400/40 bg-amber-400/10 p-3 text-sm text-amber-200">
              Driver assumptions are unavailable for this account ({decomposition.missing_reason ?? "missing"}).
              The variance is not decomposed or invented.
            </div>
          )}
        </Card>
      </div>
      {contribution ? (
        <Card>
          <SectionTitle
            title={`Source evidence · ${contribution.account_name}`}
            hint={`${contribution.row_count} source row(s); ${contribution.evidence_status}`}
            right={
              <button
                type="button"
                className="rounded border border-white/15 px-2 py-1 text-xs text-slate-300"
                onClick={() => setContribution(null)}
              >
                Close
              </button>
            }
          />
          <div className="overflow-x-auto">
            <table className="financial">
              <thead>
                <tr>
                  <th>Row</th>
                  <th>Dataset</th>
                  <th>Batch</th>
                  <th>Period</th>
                  <th className="text-right">Amount</th>
                  <th>Dimensions</th>
                </tr>
              </thead>
              <tbody>
                {contribution.rows.map((row) => (
                  <tr key={row.row_id}>
                    <td className="font-mono text-xs">{row.row_id}</td>
                    <td className="text-xs">{row.dataset}</td>
                    <td className="text-xs">{row.batch_id}</td>
                    <td className="text-xs">{row.period}</td>
                    <td className="num"><Money value={row.amount} currency={row.currency} exponent={exponent} /></td>
                    <td className="text-xs text-slate-400">
                      {Object.entries(row.dimensions).map(([key, value]) => (
                        <div key={key}>
                          <span className="text-slate-500">{key}:</span> {value}
                        </div>
                      ))}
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

function WaterfallRow({
  label,
  value,
  currency,
  exponent,
}: {
  label: string;
  value: string | null;
  currency: string;
  exponent: number;
}) {
  return (
    <div className="flex items-center justify-between border-b border-white/5 pb-1">
      <span className="text-slate-400">{label}</span>
      <Money value={value} currency={currency} exponent={exponent} signed />
    </div>
  );
}
