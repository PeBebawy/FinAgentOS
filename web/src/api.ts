import type {
  AgentRunResult,
  ClaimEntry,
  Decomposition,
  DriversPayload,
  EvidencePayload,
  MappingInfo,
  MarginsPayload,
  OverviewPayload,
  PnlPayload,
  ProviderInfo,
  QualityPayload,
  SnapshotInfo,
  VariancePayload,
  WorkspaceSummary,
} from "./types";
import type { AggregatePayload, AuditPayload, ReviewResult, StoredAuditRun } from "./types-advanced";

const BASE = "/api/v1";
let token: string | null = null;

// Read the build flag directly (rather than importing the demo module) so the
// static demo bundle can drop the HTTP transport entirely: with the flag set,
// `localOnlyTransport` is the only transport this module can hand out and the
// fetch/session code below is unreachable.
const STATIC_BUILD = import.meta.env.VITE_FAOS_DEMO === "1";

/** A transport turns an API path into a parsed payload (or a Blob). */
export type Transport = (
  path: string,
  init: RequestInit | undefined,
  unsafe: boolean,
) => Promise<unknown>;

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly detail: unknown;

  constructor(code: string, message: string, status: number, detail?: unknown) {
    super(message);
    this.code = code;
    this.status = status;
    this.detail = detail;
  }
}

/**
 * Raised when the static public demo is asked for an operation that only the
 * local application can perform (import, recompute, human review, live model).
 */
export class DemoUnsupportedError extends Error {
  readonly code = "E_DEMO_UNSUPPORTED";

  constructor(message: string) {
    super(message);
  }
}

async function sessionToken(): Promise<string> {
  if (token) return token;
  const response = await fetch(`${BASE}/session`, { credentials: "same-origin" });
  if (!response.ok) throw new ApiError("E_SESSION", "cannot open a local session", response.status);
  const body = (await response.json()) as { token: string };
  token = body.token;
  return token;
}

async function httpTransport(
  path: string,
  init: RequestInit = {},
  unsafe = false,
): Promise<unknown> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (unsafe) headers.set("X-FinAgentOS-Token", await sessionToken());
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    headers,
    credentials: "same-origin",
  });
  const contentType = response.headers.get("content-type") ?? "";
  if (!response.ok) {
    let code = "E_HTTP";
    let message = `request failed (${response.status})`;
    let detail: unknown = undefined;
    if (contentType.includes("application/json")) {
      const body = (await response.json()) as {
        error?: { code?: string; message?: string; detail?: unknown };
      };
      code = body.error?.code ?? code;
      message = body.error?.message ?? message;
      detail = body.error?.detail;
    }
    throw new ApiError(code, message, response.status, detail);
  }
  return (await response.json()) as unknown;
}

let transport: Transport = STATIC_BUILD
  ? () => {
      throw new DemoUnsupportedError(
        "The static demonstration has no backend; run the local application for this operation.",
      );
    }
  : httpTransport;

/** Replace the data transport (used by the static public demo build). */
export function setTransport(next: Transport): void {
  transport = next;
}

async function request<T>(path: string, init: RequestInit = {}, unsafe = false): Promise<T> {
  return (await transport(path, init, unsafe)) as T;
}

function qs(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const api = {
  health: () => request<{ status: string; version: string }>("/health"),
  providers: () => request<{ providers: ProviderInfo[] }>("/providers"),
  workspaces: () => request<{ workspaces: WorkspaceSummary[] }>("/workspaces"),
  workspace: (id: string) =>
    request<{ workspace: WorkspaceSummary }>(`/workspaces/${encodeURIComponent(id)}`),
  initializeDemo: (workspaceId = "northwind-demo") =>
    request<{ workspace: WorkspaceSummary; demo: Record<string, unknown> }>(
      "/workspaces/demo",
      { method: "POST", body: JSON.stringify({ workspace_id: workspaceId }) },
      true,
    ),
  createWorkspace: (body: unknown) =>
    request<{ workspace_id: string }>(
      "/workspaces",
      { method: "POST", body: JSON.stringify(body) },
      true,
    ),
  mappings: () => request<{ mappings: MappingInfo[] }>("/mappings"),
  snapshots: (workspaceId: string) =>
    request<{ snapshots: (SnapshotInfo & { periods: string[] })[] }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots`,
    ),
  pnl: (workspaceId: string, snapshotId: string, period: string) =>
    request<{ pnl: PnlPayload }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/pnl${qs({ period })}`,
    ),
  aggregate: (workspaceId: string, snapshotId: string, params: { metric: string; start: string; end: string }) =>
    request<{ aggregate: AggregatePayload }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/aggregate${qs(params)}`,
    ),
  auditControls: (workspaceId: string, snapshotId: string, params: { start: string; end: string }) =>
    request<{ audit: AuditPayload }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/audit-controls${qs(params)}`,
    ),
  persistAuditControls: (
    workspaceId: string,
    snapshotId: string,
    body: { start: string; end: string; dimension?: string | null; now: string },
  ) =>
    request<{ audit_run: { run_id: string; findings: number } }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/audit-controls/persist`,
      { method: "POST", body: JSON.stringify(body) },
      true,
    ),
  auditFindings: (workspaceId: string, snapshotId: string) =>
    request<{ audit_runs: StoredAuditRun[] }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/audit-findings`,
    ),
  reviewFinding: (
    workspaceId: string,
    findingId: string,
    body: { decision: string; reason: string; reviewer: string; now: string },
  ) =>
    request<{ review: ReviewResult }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/audit-findings/${encodeURIComponent(findingId)}/review`,
      { method: "POST", body: JSON.stringify(body) },
      true,
    ),
  variance: (workspaceId: string, snapshotId: string, period: string) =>
    request<{ variance: VariancePayload }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/variance${qs({ period })}`,
    ),
  margins: (workspaceId: string, snapshotId: string, period: string) =>
    request<{ margins: MarginsPayload }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/margins${qs({ period })}`,
    ),
  drivers: (
    workspaceId: string,
    snapshotId: string,
    period: string,
    account = "operating_result",
    topN?: number,
  ) =>
    request<{ drivers: DriversPayload }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/drivers${qs({ period, account, top_n: topN })}`,
    ),
  decomposition: (workspaceId: string, snapshotId: string, period: string, account: string) =>
    request<{ decomposition: Decomposition }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/decomposition${qs({ period, account })}`,
    ),
  contributionEvidence: (
    workspaceId: string,
    snapshotId: string,
    period: string,
    account: string,
    contributionId: string,
    page = 1,
    pageSize = 50,
  ) =>
    request<{ contribution_evidence: Record<string, unknown> }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/drivers/evidence${qs({
        period,
        account,
        contribution_id: contributionId,
        page,
        page_size: pageSize,
      })}`,
    ),
  quality: (workspaceId: string, snapshotId: string, period: string) =>
    request<{ quality: QualityPayload }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/data-quality${qs({ period })}`,
    ),
  overview: (workspaceId: string, snapshotId: string, period: string) =>
    request<{ overview: OverviewPayload }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/overview${qs({ period })}`,
    ),
  evidence: (
    workspaceId: string,
    snapshotId: string,
    cellKey: string,
    page = 1,
    pageSize = 25,
  ) =>
    request<{ evidence: EvidencePayload }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/evidence${qs({ cell_key: cellKey, page, page_size: pageSize })}`,
    ),
  recompute: (workspaceId: string, snapshotId: string) =>
    request<{ recompute: Record<string, unknown> }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/recompute`,
      { method: "POST" },
      true,
    ),
  compute: (workspaceId: string, body: unknown) =>
    request<{ snapshot_id: string; created: boolean; cells: number; state_digest: string }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/compute`,
      { method: "POST", body: JSON.stringify(body) },
      true,
    ),
  uploadImport: async (workspaceId: string, form: FormData) => {
    const payload = await transport(
      `/workspaces/${encodeURIComponent(workspaceId)}/imports`,
      { method: "POST", body: form },
      true,
    );
    return payload as { import: Record<string, unknown> };
  },
  claims: (
    workspaceId: string,
    filters: { status?: string; snapshotId?: string; search?: string; limit?: number } = {},
  ) =>
    request<{
      counts: Record<string, number>;
      total: number;
      claims: ClaimEntry[];
      truncated: boolean;
    }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/claims${qs({
        status: filters.status,
        snapshot_id: filters.snapshotId,
        search: filters.search,
        limit: filters.limit,
      })}`,
    ),
  review: (workspaceId: string, claimId: string, decision: "annotate" | "reject", reason: string) =>
    request<{
      review: {
        claim_id: string;
        decision: string;
        effective_status: string;
        original_status: string;
        review_id: string;
      };
    }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/claims/${encodeURIComponent(claimId)}/reviews`,
      { method: "POST", body: JSON.stringify({ decision, reason }) },
      true,
    ),
  agentQuestions: () =>
    request<{
      provider: string;
      questions: { key: string; question: string }[];
      unsupported_question_policy: string;
    }>("/agent/questions"),
  runAgent: (workspaceId: string, body: unknown) =>
    request<AgentRunResult & { schema_version: string }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/agent/runs`,
      { method: "POST", body: JSON.stringify(body) },
      true,
    ),
  runs: (workspaceId: string, limit = 25) =>
    request<{ runs: Record<string, unknown>[] }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/agent/runs${qs({ limit })}`,
    ),
  runDetail: (workspaceId: string, runId: string) =>
    request<{ run: Record<string, unknown> }>(
      `/workspaces/${encodeURIComponent(workspaceId)}/agent/runs/${encodeURIComponent(runId)}`,
    ),
  report: async (
    workspaceId: string,
    snapshotId: string,
    period: string,
    format: string,
  ): Promise<Blob> => {
    const payload = await transport(
      `/workspaces/${encodeURIComponent(workspaceId)}/snapshots/${encodeURIComponent(snapshotId)}/report${qs({ period, format })}`,
      undefined,
      false,
    );
    return payload as Blob;
  },
};
