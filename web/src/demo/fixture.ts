/**
 * The static public-demo fixture contract.
 *
 * The document is produced by the Python generator (`finagentos public-demo`)
 * from the deterministic kernel. It is precomputed data: nothing here is
 * calculated or verified in the browser.
 */
import type { ProviderInfo, WorkspaceSummary } from "../types";

export interface DemoProvenance {
  company: string;
  source: string;
  currency: string;
  model_version: string;
  snapshot_id: string;
  state_digest: string;
  registry_version: string;
  verification_version: string;
  periods: string[];
}

export interface DemoMode {
  local_application: string;
  public_demo: string;
  ai: string;
}

export interface DemoAgentScenario {
  key: string;
  question: string;
  provider: string;
  tool_calls: { name: string; arguments: Record<string, unknown> }[];
  tool_summaries: string[];
  tool_results: {
    call_id: string;
    name: string;
    version: string;
    status: string;
    payload_bytes: number;
    complete: boolean;
    omitted_records: number;
    error_code: string | null;
  }[];
  kernel_observations: string[];
  proposed_claims: string[];
  verified_facts: string[];
  unsupported_claims: { claim_id: string; reasons: string[] }[];
  rejected_claims: { claim_id: string; reasons: string[] }[];
  final_summary: string;
  stop_reason: string;
  audit_run_id: string;
  budget: {
    model_calls: number;
    tool_calls: number;
    charged_tokens: number;
    payload_bytes: number;
  };
  response: Record<string, unknown>;
}

export interface DemoPeriod {
  overview: Record<string, unknown>;
  pnl: Record<string, unknown>;
  variance: Record<string, unknown>;
  margins: Record<string, unknown>;
  drivers: Record<string, unknown>;
  quality: Record<string, unknown>;
  decomposition: Record<string, Record<string, unknown>>;
  evidence: Record<string, Record<string, unknown>>;
  contribution_evidence: Record<string, Record<string, unknown>>;
}

export interface DemoReport {
  format: string;
  label: string;
  file: string;
}

export interface DemoFixture {
  schema_version: string;
  fixture_kind: string;
  generated_by: Record<string, string>;
  provenance: DemoProvenance;
  mode: DemoMode;
  workspace: WorkspaceSummary;
  snapshot: Record<string, unknown>;
  providers: ProviderInfo[];
  periods: Record<string, DemoPeriod>;
  claims: {
    counts: Record<string, number>;
    total: number;
    claims: Record<string, unknown>[];
  };
  agent: { provider: string; generated_at: string; scenarios: DemoAgentScenario[] };
  verification_example: Record<string, unknown>;
  reports: DemoReport[];
  limitations: string[];
}
