import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import { Card, EmptyState, PageHeader, Pill, SectionTitle } from "../components/ui";
import { DEMO_MODE } from "../demo";
import { useApp } from "../store";
import type { DatasetInfo, MappingInfo } from "../types";

interface ImportOutcome {
  batch_id: string | null;
  kind: string;
  committed: boolean;
  rows_written: number;
  source_sha256: string;
  mapping_digest: string;
  quality: Record<string, number>;
  stored_quality: { counts: Record<string, number>; datasets: { dataset: string; status: string }[] } | null;
}

export default function DataImportsPage() {
  const { workspaceId, workspace, refresh, setError, period } = useApp();
  const [mappings, setMappings] = useState<MappingInfo[]>([]);
  const [kind, setKind] = useState<"actual" | "budget">("actual");
  const [mappingId, setMappingId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<ImportOutcome | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [actualBatch, setActualBatch] = useState("");
  const [budgetBatch, setBudgetBatch] = useState("");
  const [computePeriod, setComputePeriod] = useState(period ?? "");
  const [computeResult, setComputeResult] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    api
      .mappings()
      .then((body) => setMappings(body.mappings))
      .catch(() => setError("the committed mappings could not be listed"));
  }, [setError]);

  useEffect(() => {
    if (!workspace) return;
    const actual = workspace.datasets.find((row) => row.kind === "actual");
    const budget = workspace.datasets.find((row) => row.kind === "budget");
    setActualBatch((current) => current || actual?.batch_id || "");
    setBudgetBatch((current) => current || budget?.batch_id || "");
    setComputePeriod((current) => current || period || workspace.periods[workspace.periods.length - 1] || "");
  }, [workspace, period]);

  const filteredMappings = useMemo(
    () => mappings.filter((row) => row.kind === kind),
    [mappings, kind],
  );

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!workspaceId || !file || !mappingId) {
      setLocalError("Choose a file and a committed mapping first.");
      return;
    }
    setBusy(true);
    setOutcome(null);
    setLocalError(null);
    try {
      const form = new FormData();
      form.set("kind", kind);
      form.set("mapping_id", mappingId);
      form.set("file", file);
      const body = await api.uploadImport(workspaceId, form);
      setOutcome(body.import as unknown as ImportOutcome);
      await refresh();
    } catch (err) {
      setLocalError(err instanceof ApiError ? `${err.message} (${err.code})` : "the import failed");
    } finally {
      setBusy(false);
    }
  };

  const compute = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!workspaceId || !actualBatch || !budgetBatch || !computePeriod) {
      setLocalError("Select both datasets and a period.");
      return;
    }
    setBusy(true);
    setLocalError(null);
    try {
      const result = await api.compute(workspaceId, {
        period: computePeriod,
        actual_batch: actualBatch,
        budget_batch: budgetBatch,
      });
      setComputeResult(result);
      await refresh();
    } catch (err) {
      setLocalError(err instanceof ApiError ? `${err.message} (${err.code})` : "the computation failed");
    } finally {
      setBusy(false);
    }
  };

  if (!workspaceId || !workspace) {
    return <EmptyState title="No workspace" body="Select or initialise a workspace to import financial data." />;
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Data and imports"
        description="Upload, validate and import CSV/XLSX sources; then compute a versioned snapshot. Upload, validation and import are distinct outcomes."
      />

      {DEMO_MODE ? (
        <p className="rounded border border-amber-400/40 bg-amber-400/10 p-3 text-sm text-amber-200">
          Static demonstration: the recorded import history and snapshots below are precomputed.
          Importing a file, computing a snapshot or creating a workspace needs the local FinAgentOS
          application; those controls are disabled here.
        </p>
      ) : null}

      {localError ? (
        <p className="rounded border border-rose-400/40 bg-rose-400/10 p-3 text-sm text-rose-200">{localError}</p>
      ) : null}

      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <SectionTitle title="Import a source file" hint="Files are streamed with a hard size cap; formulas are never executed." />
          <form className="space-y-3" onSubmit={submit}>
            <label className="block text-xs text-slate-400">
              Dataset
              <select
                className="mt-1 w-full"
                value={kind}
                onChange={(event) => {
                  setKind(event.target.value as "actual" | "budget");
                  setMappingId("");
                }}
              >
                <option value="actual">Actual</option>
                <option value="budget">Budget</option>
              </select>
            </label>
            <label className="block text-xs text-slate-400">
              Committed mapping
              <select
                className="mt-1 w-full"
                value={mappingId}
                onChange={(event) => setMappingId(event.target.value)}
              >
                <option value="">Select a mapping…</option>
                {filteredMappings.map((mapping) => (
                  <option key={mapping.mapping_id} value={mapping.mapping_id}>
                    {mapping.mapping_id} · {mapping.format}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-xs text-slate-400">
              Source file (.csv or .xlsx)
              <input
                className="mt-1 w-full"
                type="file"
                accept=".csv,.xlsx"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
            </label>
            <button
              type="submit"
              disabled={busy || DEMO_MODE}
              className="rounded bg-emerald-500 px-3 py-2 text-sm font-medium text-emerald-950 hover:bg-emerald-400 disabled:opacity-50"
            >
              {busy ? "Working…" : "Upload and import"}
            </button>
          </form>

          {outcome ? (
            <div className="mt-4 space-y-2 rounded border border-white/10 bg-navy-950/50 p-3 text-sm">
              <div className="flex items-center justify-between">
                <span className="text-slate-300">Upload</span>
                <Pill value="uploaded" tone="border-emerald-400/40 bg-emerald-400/10 text-emerald-300" />
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-300">Validation</span>
                <span className="text-xs text-slate-400">
                  {outcome.quality.rows_read ?? 0} rows read · {outcome.quality.blocked ?? 0} blocked
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-300">Import</span>
                <Pill value={outcome.committed ? "committed" : "blocked"} />
              </div>
              <dl className="mt-2 grid grid-cols-2 gap-2 text-xs text-slate-400">
                <div><dt className="label">Batch</dt><dd>{outcome.batch_id ?? "not committed"}</dd></div>
                <div><dt className="label">Rows written</dt><dd>{outcome.rows_written}</dd></div>
                <div className="col-span-2"><dt className="label">Source SHA-256</dt><dd className="break-all font-mono">{outcome.source_sha256}</dd></div>
              </dl>
              {outcome.stored_quality ? (
                <p className="text-xs text-slate-500">
                  Stored quality: {outcome.stored_quality.counts.rows_read} rows ·
                  accepted {outcome.stored_quality.counts.accepted} ·
                  warnings {outcome.stored_quality.counts.warning}
                </p>
              ) : null}
            </div>
          ) : null}
        </Card>

        <Card>
          <SectionTitle title="Compute a snapshot" hint="The kernel recomputes and persists a digest-identified snapshot." />
          <form className="space-y-3" onSubmit={compute}>
            <label className="block text-xs text-slate-400">
              Period
              <select
                className="mt-1 w-full"
                value={computePeriod}
                onChange={(event) => setComputePeriod(event.target.value)}
              >
                {workspace.periods.map((value) => (
                  <option key={value} value={value}>{value}</option>
                ))}
              </select>
            </label>
            <label className="block text-xs text-slate-400">
              Actual dataset
              <select className="mt-1 w-full" value={actualBatch} onChange={(event) => setActualBatch(event.target.value)}>
                <option value="">Select…</option>
                {workspace.datasets.filter((row) => row.kind === "actual").map((row) => (
                  <option key={row.batch_id} value={row.batch_id}>{row.batch_id} ({row.rows} rows)</option>
                ))}
              </select>
            </label>
            <label className="block text-xs text-slate-400">
              Budget dataset
              <select className="mt-1 w-full" value={budgetBatch} onChange={(event) => setBudgetBatch(event.target.value)}>
                <option value="">Select…</option>
                {workspace.datasets.filter((row) => row.kind === "budget").map((row) => (
                  <option key={row.batch_id} value={row.batch_id}>{row.batch_id} ({row.rows} rows)</option>
                ))}
              </select>
            </label>
            <button
              type="submit"
              disabled={busy || DEMO_MODE}
              className="rounded bg-sky-500 px-3 py-2 text-sm font-medium text-sky-950 hover:bg-sky-400 disabled:opacity-50"
            >
              {busy ? "Computing…" : "Compute snapshot"}
            </button>
          </form>
          {computeResult ? (
            <dl className="mt-4 space-y-1 rounded border border-white/10 bg-navy-950/50 p-3 text-xs">
              <div className="flex justify-between"><dt className="text-slate-400">Snapshot</dt><dd className="font-mono text-slate-200">{String(computeResult.snapshot_id)}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-400">Created</dt><dd>{String(computeResult.created)}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-400">Cells</dt><dd>{String(computeResult.cells)}</dd></div>
              <div className="break-all"><dt className="text-slate-400">State digest</dt><dd className="font-mono text-slate-300">{String(computeResult.state_digest)}</dd></div>
            </dl>
          ) : null}
        </Card>
      </div>

      <Card>
        <SectionTitle title="Dataset history" hint="Every batch is append-only; the source digest proves the file." />
        {workspace.datasets.length === 0 ? (
          <p className="text-sm text-slate-400">No datasets have been imported into this workspace.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="financial">
              <thead>
                <tr>
                  <th>Batch</th>
                  <th>Kind</th>
                  <th>Format</th>
                  <th className="text-right">Rows</th>
                  <th>Status</th>
                  <th>Source SHA-256</th>
                  <th>Imported</th>
                </tr>
              </thead>
              <tbody>
                {workspace.datasets.map((row: DatasetInfo) => (
                  <tr key={row.batch_id}>
                    <td className="font-mono text-xs">{row.batch_id}</td>
                    <td className="text-xs">{row.kind}</td>
                    <td className="text-xs">{row.format}</td>
                    <td className="num">{row.rows}</td>
                    <td><Pill value={row.status} /></td>
                    <td className="font-mono text-[11px] text-slate-400">{row.source_sha256.slice(0, 16)}…</td>
                    <td className="text-xs text-slate-400">{row.imported_at}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card>
        <SectionTitle title="Snapshots" hint="Snapshots are versioned, digest-verified computation results." />
        {workspace.snapshots.length === 0 ? (
          <p className="text-sm text-slate-400">No snapshot has been computed yet.</p>
        ) : (
          <ul className="space-y-2 text-sm">
            {workspace.snapshots.map((snapshot) => (
              <li key={snapshot.snapshot_id} className="flex flex-col justify-between gap-1 border-b border-white/5 pb-2 last:border-0 sm:flex-row">
                <span className="font-mono text-xs text-slate-200">{snapshot.snapshot_id}</span>
                <span className="text-xs text-slate-400">
                  {snapshot.model_version} · {snapshot.periods.join(", ") || "—"} · {snapshot.state_digest.slice(0, 12)}…
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
