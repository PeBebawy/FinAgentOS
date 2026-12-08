import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import { Card, EmptyState, Loading, Money, PageHeader, Pill, SectionTitle, useEvidenceDrawer } from "../components/ui";
import { periodLabel } from "../format";
import { useApp } from "../store";
import { DEMO_MODE } from "../demo";
import type { ClaimEntry } from "../types";

const STATUSES = ["all", "verified", "unsupported", "unverifiable", "human_annotated", "rejected"];
const PAGE_SIZE = 25;

/** Human labels for the verifier's technical reason codes. */
const REASON_LABELS: Record<string, string> = {
  not_machine_verifiable: "Not machine-verifiable",
  uncited_number: "Number without a cited cell",
  value_mismatch: "Value differs from the kernel",
  metric_mismatch: "Different metric",
  account_mismatch: "Different account",
  direction_mismatch: "Different direction",
  currency_mismatch: "Different currency",
  period_mismatch: "Different period",
  unit_mismatch: "Different unit or scale",
  comparison_basis_mismatch: "Different comparison basis",
  missing_evidence: "No evidence attached",
  unknown_metric: "Unknown metric",
  snapshot_mismatch: "Different snapshot",
  non_finite_value: "Non-finite value",
  unauthenticated_fact_pack: "Fact pack failed authentication",
};

function reasonLabel(code: string): string {
  return REASON_LABELS[code] ?? code.replace(/_/g, " ");
}

/** A short human title instead of a 40-character technical identifier. */
function claimTitle(claim: ClaimEntry, accountNames: Record<string, string>): string {
  const identity = claim.typed.metric_identity;
  const account = claim.typed.account;
  const accountName = account ? accountNames[account] ?? account : null;
  const period = claim.typed.period;
  if (identity.startsWith("contribution:")) {
    return `Contribution · ${accountName ?? "account"} · ${period}`;
  }
  if (identity.startsWith("margin:")) {
    const kind = identity.split(":")[1] ?? "margin";
    return `${kind.replace(/_/g, " ")} · ${period}`;
  }
  if (accountName) {
    return `${accountName} · ${period}`;
  }
  return `${claim.claim_type} · ${period}`;
}

export default function VerificationPage() {
  const { workspaceId, snapshotId, period, workspace } = useApp();
  const [claims, setClaims] = useState<ClaimEntry[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [total, setTotal] = useState(0);
  const [truncated, setTruncated] = useState(false);
  const [status, setStatus] = useState("all");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<ClaimEntry | null>(null);
  const [expandedReasons, setExpandedReasons] = useState<Record<string, boolean>>({});
  const [reason, setReason] = useState("");
  const [decision, setDecision] = useState<"annotate" | "reject">("annotate");
  const [message, setMessage] = useState<string | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const { open, drawer } = useEvidenceDrawer();

  const accountNames = useMemo(() => {
    const map: Record<string, string> = {};
    for (const account of workspace?.accounts ?? []) map[account.code] = account.name;
    return map;
  }, [workspace]);

  const load = useCallback(async () => {
    if (!workspaceId) return;
    setLoading(true);
    try {
      const body = await api.claims(workspaceId, {
        status: status === "all" ? undefined : status,
        search: search || undefined,
        snapshotId: snapshotId ?? undefined,
        limit: 500,
      });
      setClaims(body.claims);
      setCounts(body.counts);
      setTotal(body.total);
      setTruncated(body.truncated);
      setLocalError(null);
    } catch (err) {
      setLocalError(err instanceof ApiError ? err.message : "the claim ledger could not be loaded");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, snapshotId, status, search]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    setPage(1);
  }, [status, search, snapshotId]);

  const current = useMemo(
    () => (selected ? claims.find((row) => row.claim_id === selected.claim_id) ?? selected : null),
    [claims, selected],
  );
  const pageCount = Math.max(1, Math.ceil(claims.length / PAGE_SIZE));
  const windowed = claims.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  const review = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!workspaceId || !current) return;
    setMessage(null);
    setLocalError(null);
    try {
      const body = await api.review(workspaceId, current.claim_id, decision, reason);
      setMessage(
        `Original ${body.review.original_status} → effective ${body.review.effective_status}. Reviewers cannot create a verified status.`,
      );
      setReason("");
      await load();
    } catch (err) {
      setLocalError(err instanceof ApiError ? `${err.message} (${err.code})` : "the review could not be recorded");
    }
  };

  if (!workspaceId) {
    return <EmptyState title="No workspace" body="Select a workspace to inspect its claim ledger." />;
  }

  return (
    <div className="space-y-3">
      <PageHeader
        title="Verification centre"
        description={`Immutable claims; reviewer actions are append-only and can only annotate or reject. ${periodLabel(period ?? "")}.`}
        actions={<Pill value={snapshotId ?? "no snapshot"} tone="border-sky-400/40 bg-sky-400/10 text-sky-300" />}
      />

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        <button
          type="button"
          onClick={() => setStatus("all")}
          aria-pressed={status === "all"}
          className={`card flex items-center justify-between p-2.5 text-left ${status === "all" ? "ring-1 ring-emerald-400/50" : ""}`}
        >
          <span className="text-xs text-slate-400">All claims</span>
          <span className="tabular text-lg font-semibold text-slate-100">{total}</span>
        </button>
        {["verified", "unsupported", "unverifiable", "human_annotated", "rejected"].map((key) => (
          <button
            key={key}
            type="button"
            onClick={() => setStatus(status === key ? "all" : key)}
            aria-pressed={status === key}
            className={`card flex items-center justify-between p-2.5 text-left ${status === key ? "ring-1 ring-emerald-400/50" : ""}`}
          >
            <Pill value={key} />
            <span className="tabular text-lg font-semibold text-slate-100">{counts[key] ?? 0}</span>
          </button>
        ))}
      </div>

      <Card>
        <div className="mb-3 flex flex-wrap items-end gap-3">
          <label className="text-xs text-slate-400">
            Status
            <select className="ml-2" value={status} onChange={(event) => setStatus(event.target.value)}>
              {STATUSES.map((value) => (
                <option key={value} value={value}>
                  {value === "all" ? "All" : value}
                </option>
              ))}
            </select>
          </label>
          <label className="flex min-w-[16rem] flex-1 flex-col text-xs text-slate-400 sm:max-w-md">
            Search
            <input
              className="mt-1 w-full"
              placeholder="claim id, text or verified statement"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </label>
          <span className="text-xs text-slate-500">
            {claims.length} of {total} claim(s)
            {truncated ? " · server limit reached" : ""}
          </span>
        </div>

        {localError ? <p className="mb-3 rounded border border-rose-400/40 bg-rose-400/10 p-2 text-sm text-rose-200">{localError}</p> : null}
        {message ? <p className="mb-3 rounded border border-emerald-400/40 bg-emerald-400/10 p-2 text-sm text-emerald-200">{message}</p> : null}
        {loading ? <Loading label="Loading the claim ledger…" /> : null}

        {!loading ? (
          <div className="overflow-x-auto">
            <table className="financial">
              <thead>
                <tr>
                  <th style={{ minWidth: 260 }}>Claim</th>
                  <th>Original</th>
                  <th>Effective</th>
                  <th>Reasons</th>
                  <th>Verified statement</th>
                </tr>
              </thead>
              <tbody>
                {windowed.map((claim) => (
                  <tr
                    key={claim.claim_id}
                    className={current?.claim_id === claim.claim_id ? "bg-white/[0.06]" : undefined}
                  >
                    <td>
                      <button
                        type="button"
                        className="block text-left"
                        onClick={() => setSelected(claim)}
                        aria-label={`Inspect claim ${claim.claim_id}`}
                      >
                        <span className="block text-sm text-sky-300 underline-offset-2 hover:underline">
                          {claimTitle(claim, accountNames)}
                        </span>
                        <span className="block max-w-xs truncate text-[11px] text-slate-500">
                          {claim.claim_type} · {claim.claim_id}
                        </span>
                      </button>
                    </td>
                    <td><Pill value={claim.original_status} /></td>
                    <td>
                      {claim.effective_status === claim.original_status ? (
                        <span className="text-[11px] text-slate-500">unchanged</span>
                      ) : (
                        <Pill value={claim.effective_status} />
                      )}
                    </td>
                    <td className="max-w-[16rem] text-xs">
                      {claim.reasons.length === 0 ? (
                        <span className="text-slate-500">—</span>
                      ) : (
                        <div>
                          <span className="text-amber-300">{reasonLabel(claim.reasons[0] ?? "")}</span>
                          {claim.reasons.length > 1 ? (
                            <>
                              <button
                                type="button"
                                className="ml-2 text-sky-300 underline"
                                aria-expanded={Boolean(expandedReasons[claim.claim_id])}
                                onClick={() =>
                                  setExpandedReasons((current) => ({
                                    ...current,
                                    [claim.claim_id]: !current[claim.claim_id],
                                  }))
                                }
                              >
                                {expandedReasons[claim.claim_id] ? "less" : `+${claim.reasons.length - 1} more`}
                              </button>
                              {expandedReasons[claim.claim_id] ? (
                                <ul className="mt-1 space-y-0.5">
                                  {claim.reasons.slice(1).map((code) => (
                                    <li key={code} className="text-amber-200">
                                      {reasonLabel(code)}{" "}
                                      <code className="text-[10px] text-slate-500">{code}</code>
                                    </li>
                                  ))}
                                </ul>
                              ) : null}
                            </>
                          ) : null}
                        </div>
                      )}
                    </td>
                    <td className="max-w-md text-xs text-slate-300">{claim.verified_statement ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}

        {!loading && claims.length === 0 ? (
          <p className="py-6 text-center text-sm text-slate-400">No claim matches this filter.</p>
        ) : null}

        {pageCount > 1 ? (
          <div className="mt-3 flex items-center justify-between text-xs text-slate-400">
            <span>
              Page {page} of {pageCount}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={page <= 1}
                className="rounded border border-white/15 px-2 py-1 disabled:opacity-40"
                onClick={() => setPage((value) => Math.max(1, value - 1))}
              >
                Previous
              </button>
              <button
                type="button"
                disabled={page >= pageCount}
                className="rounded border border-white/15 px-2 py-1 disabled:opacity-40"
                onClick={() => setPage((value) => Math.min(pageCount, value + 1))}
              >
                Next
              </button>
            </div>
          </div>
        ) : null}
      </Card>

      {current ? (
        <Card>
          <SectionTitle
            title={claimTitle(current, accountNames)}
            hint="The original submitted text is preserved verbatim for audit."
            right={<button type="button" className="rounded border border-white/15 px-2 py-1 text-xs" onClick={() => setSelected(null)}>Close</button>}
          />
          <div className="grid gap-4 xl:grid-cols-2">
            <div className="min-w-0 space-y-2 text-sm">
              <p className="label">Original submitted claim text</p>
              <blockquote className="rounded border border-white/10 bg-navy-950/50 p-2 text-slate-200">
                {current.text}
              </blockquote>
              {current.verified_statement ? (
                <p className="rounded border border-emerald-400/30 bg-emerald-400/[0.06] p-2 text-emerald-100">
                  {current.verified_statement}
                </p>
              ) : null}
              <dl className="rounded border border-white/10 bg-navy-950/50 p-3 text-xs">
                <Row label="Original (immutable) status"><Pill value={current.original_status} /></Row>
                <Row label="Effective status"><Pill value={current.effective_status} /></Row>
                <Row label="Claim id"><span className="break-all font-mono text-[10px]">{current.claim_id}</span></Row>
                <Row label="Metric"><span className="break-all font-mono text-[10px]">{current.typed.metric_identity}</span></Row>
                <Row label="Comparative basis">{current.typed.comparison_basis}</Row>
                <Row label="Account">{current.typed.account ?? "—"}</Row>
                <Row label="Period">{current.typed.period}</Row>
                <Row label="Unit">{current.typed.unit.kind} / 10^{current.typed.unit.scale}</Row>
                <Row label="Exact value"><Money value={current.typed.value} currency={current.typed.currency} exponent={workspace?.currency_exponent ?? 2} signed /></Row>
                <Row label="Fact-pack digest"><span className="break-all font-mono text-[10px]">{current.fact_pack_digest}</span></Row>
                <Row label="Verification version">{current.verification_version}</Row>
                <Row label="Reason codes">
                  {current.reasons.length === 0 ? (
                    "—"
                  ) : (
                    <span>
                      {current.reasons.map(reasonLabel).join(", ")}
                      <span className="mt-1 block break-all font-mono text-[10px] text-slate-500">
                        {current.reasons.join(", ")}
                      </span>
                    </span>
                  )}
                </Row>
              </dl>
              <div>
                <p className="label mb-1">Evidence references</p>
                {current.typed.cell_ids.length === 0 ? (
                  <p className="text-xs text-slate-500">No model cell is cited.</p>
                ) : (
                  <ul className="space-y-1 text-xs">
                    {current.typed.cell_ids.map((cell) => (
                      <li key={cell} className="flex items-center justify-between gap-2 rounded border border-white/10 bg-navy-950/40 px-2 py-1">
                        <span className="break-all font-mono text-slate-300">{cell}</span>
                        <button
                          type="button"
                          className="shrink-0 rounded border border-white/15 px-2 py-0.5 text-slate-200 hover:bg-white/5"
                          onClick={() => open(cell)}
                        >
                          Open evidence
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <p className="mt-1 text-[11px] text-slate-500">
                  {current.typed.row_ids.length} cited source row(s). Reviewer actions never change these references.
                </p>
              </div>
              {current.reviews.length > 0 ? (
                <div>
                  <p className="label mb-1">Review history</p>
                  <ul className="space-y-1 text-xs text-sky-200">
                    {current.reviews.map((row) => (
                      <li key={row.review_id} className="rounded border border-sky-400/30 bg-sky-400/10 p-2">
                        <strong>{row.decision}</strong> by {row.reviewer}: {row.reason}
                        <span className="mt-0.5 block text-[10px] text-slate-400">{row.created_at}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>

            <form className="space-y-2" onSubmit={review}>
              {DEMO_MODE ? (
                <p className="rounded border border-amber-400/40 bg-amber-400/10 p-2 text-[11px] text-amber-200">
                  Static demonstration: recorded reviews are shown above, but a new review needs the
                  local application and is disabled here.
                </p>
              ) : null}
              <label className="block text-xs text-slate-400">
                Reviewer action
                <select className="ml-2" value={decision} onChange={(event) => setDecision(event.target.value as "annotate" | "reject")}>
                  <option value="annotate">Annotate (human-annotated)</option>
                  <option value="reject">Reject</option>
                </select>
              </label>
              <label className="block text-xs text-slate-400">
                Reason (recorded verbatim and rendered as inert text)
                <textarea className="mt-1 h-24 w-full" value={reason} minLength={3} maxLength={1000} onChange={(event) => setReason(event.target.value)} />
              </label>
              <button
                type="submit"
                className="rounded bg-sky-500 px-3 py-2 text-sm font-medium text-sky-950 hover:bg-sky-400 disabled:opacity-50"
                disabled={reason.trim().length < 3 || DEMO_MODE}
              >
                Record review
              </button>
              <p className="text-xs text-slate-500">
                A reviewer action cannot produce <em>verified</em>. A verified claim is not annotated by policy;
                only a verification failure can be annotated or rejected.
              </p>
            </form>
          </div>
        </Card>
      ) : null}
      {drawer}
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-white/5 py-1 last:border-0">
      <dt className="shrink-0 text-slate-400">{label}</dt>
      <dd className="max-w-[65%] break-words text-right text-slate-200">{children}</dd>
    </div>
  );
}
