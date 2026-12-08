import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { Card, EmptyState, PageHeader, Pill, SectionTitle } from "../components/ui";
import { periodLabel, shortDigest } from "../format";
import { useApp } from "../store";
import { DEMO_MODE } from "../demo";

const FORMATS: { value: string; label: string; extension: string; description: string }[] = [
  { value: "html", label: "HTML management report", extension: "html", description: "Self-contained, no scripts, escaped text." },
  { value: "markdown", label: "Markdown report", extension: "md", description: "Portable narrative with verification appendix." },
  { value: "variance_csv", label: "Variance CSV", extension: "csv", description: "Exact decimals; formula-injection neutralised." },
  { value: "claim_ledger_csv", label: "Claim ledger CSV", extension: "csv", description: "Original statuses and reason codes." },
  { value: "data_quality_csv", label: "Data-quality CSV", extension: "csv", description: "Recorded counts and notes." },
];

export default function ReportsPage() {
  const { workspaceId, snapshotId, period, workspace, setError } = useApp();
  const [busy, setBusy] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [recompute, setRecompute] = useState<Record<string, unknown> | null>(null);
  const [downloaded, setDownloaded] = useState<string | null>(null);

  useEffect(() => {
    setStatus(null);
    setDownloaded(null);
    setRecompute(null);
  }, [snapshotId, period]);

  if (!workspaceId || !snapshotId || !period) {
    return <EmptyState title="No financial context" body="Select a workspace and snapshot to generate reports." />;
  }

  const snapshot = workspace?.snapshots.find((row) => row.snapshot_id === snapshotId);

  const download = async (format: string, extension: string) => {
    setBusy(format);
    setStatus(null);
    try {
      const blob = await api.report(workspaceId, snapshotId, period, format);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `management-report-${snapshotId}.${extension}`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      setDownloaded(format);
      setStatus("Report generated from the existing deterministic exporter.");
    } catch (err) {
      setStatus(err instanceof ApiError ? `${err.message} (${err.code})` : "the report could not be generated");
    } finally {
      setBusy(null);
    }
  };

  const runRecompute = async () => {
    setBusy("recompute");
    try {
      const body = await api.recompute(workspaceId, snapshotId);
      setRecompute(body.recompute);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "recomputation failed");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Reports"
        description={`Generate the supported management-report artefacts · ${periodLabel(period)}.`}
        actions={<Pill value={snapshot?.model_version ?? "unknown"} tone="border-sky-400/40 bg-sky-400/10 text-sky-300" />}
      />

      <Card>
        <SectionTitle title="Selected snapshot" hint="Reports are built from the kernel snapshot and trusted verdicts only." />
        <dl className="grid gap-2 text-sm sm:grid-cols-3">
          <div><dt className="label">Snapshot</dt><dd className="font-mono text-xs">{snapshotId}</dd></div>
          <div><dt className="label">State digest</dt><dd className="font-mono text-xs">{shortDigest(snapshot?.state_digest, 16)}</dd></div>
          <div><dt className="label">Created</dt><dd className="text-xs">{snapshot?.created_at}</dd></div>
        </dl>
      </Card>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {FORMATS.map((format) => (
          <Card key={format.value}>
            <h3 className="text-sm font-medium text-slate-200">{format.label}</h3>
            <p className="mt-1 text-xs text-slate-500">{format.description}</p>
            <button
              type="button"
              className="mt-3 rounded bg-emerald-500 px-3 py-1.5 text-xs font-medium text-emerald-950 hover:bg-emerald-400 disabled:opacity-50"
              disabled={busy !== null}
              onClick={() => void download(format.value, format.extension)}
            >
              {busy === format.value ? "Generating…" : "Download"}
            </button>
          </Card>
        ))}
      </div>

      {status ? (
        <p className={`rounded border p-3 text-sm ${downloaded ? "border-emerald-400/40 bg-emerald-400/10 text-emerald-200" : "border-amber-400/40 bg-amber-400/10 text-amber-200"}`}>
          {status}
        </p>
      ) : null}

      <Card>
        <SectionTitle
          title="Independent recomputation"
          hint="The kernel rebuilds the model from stored inputs and compares digests."
          right={
            <button
              type="button"
              className="rounded border border-white/15 px-3 py-1.5 text-xs text-slate-200 hover:bg-white/5 disabled:opacity-50"
              disabled={busy !== null || DEMO_MODE}
              onClick={() => void runRecompute()}
            >
              {busy === "recompute" ? "Recomputing…" : "Recompute snapshot"}
            </button>
          }
        />
        {recompute ? (
          <div className="space-y-1 text-sm">
            <div className="flex items-center gap-2">
              <Pill value={String(recompute.status)} />
              <span className="text-xs text-slate-400">{recompute.matches ? "stored and recomputed digests match" : "digests differ"}</span>
            </div>
            <p className="break-all font-mono text-xs text-slate-400">stored: {String(recompute.stored_digest)}</p>
            <p className="break-all font-mono text-xs text-slate-400">recomputed: {String(recompute.recomputed_digest)}</p>
            {recompute.detail ? <p className="text-xs text-amber-300">{String(recompute.detail)}</p> : null}
          </div>
        ) : (
          <p className="text-sm text-slate-400">No recomputation has been run in this session.</p>
        )}
      </Card>
    </div>
  );
}
