export interface Account {
  code: string;
  name: string;
  type: string;
  sign_rule: string;
  ordinal: number;
  derived: boolean;
  category?: string | null;
}

export interface DatasetInfo {
  batch_id: string;
  kind: string;
  format: string;
  rows: number;
  source_sha256: string;
  mapping_digest: string;
  imported_at: string;
  status: string;
}

export interface SnapshotInfo {
  snapshot_id: string;
  model_version: string;
  state_digest: string;
  created_at: string;
  periods: string[];
}

export interface WorkspaceSummary {
  workspace_id: string;
  name: string;
  currency: string;
  currency_exponent: number;
  fiscal_year_start_month: number;
  model_version: string;
  created_at: string;
  accounts: Account[];
  periods: string[];
  datasets: DatasetInfo[];
  snapshots: SnapshotInfo[];
  status?: string;
}

export interface EvidenceRef {
  batch_ids: string[];
  row_ids: string[];
  source_sha256s: string[];
}

export interface PnlLine {
  cell_key: string;
  metric_identity: string;
  account_id: string | null;
  account_code: string | null;
  account_name: string;
  account_type: string;
  sign_rule: string;
  kind: "leaf" | "gross_profit" | "operating_result";
  period: string;
  currency: string;
  actual: string | null;
  budget: string | null;
  missing_reason: string | null;
  formula: string;
  evidence: EvidenceRef;
}

export interface PnlPayload {
  snapshot_id: string;
  period: string;
  currency: string;
  comparison_basis: string;
  lines: PnlLine[];
  articulation: { actual: string | null; budget: string | null };
}

export interface VarianceLine extends PnlLine {
  variance: string | null;
  variance_pct: string | null;
  variance_pct_presented: string | null;
  favourability: string | null;
  zero_budget: boolean;
  comparison_basis: string;
}

export interface VariancePayload {
  snapshot_id: string;
  period: string;
  currency: string;
  comparison_basis: string;
  lines: VarianceLine[];
}

export interface MarginLine {
  cell_key: string;
  metric_identity: string;
  kind: "gross_margin" | "operating_margin";
  period: string;
  currency: string;
  comparison_basis: string;
  actual: string | null;
  budget: string | null;
  difference: string | null;
  difference_presented: string | null;
  reason_actual: string | null;
  reason_budget: string | null;
  favourability: string | null;
  profit_actual: string | null;
  profit_budget: string | null;
  revenue_actual: string | null;
  revenue_budget: string | null;
  formula: string;
  evidence: EvidenceRef;
}

export interface MarginsPayload {
  snapshot_id: string;
  period: string;
  currency: string;
  lines: MarginLine[];
}

export interface Contribution {
  contribution_id: string;
  rank: number | null;
  is_other: boolean;
  account_id: string | null;
  account_code: string | null;
  account_name: string;
  account_type: string;
  period: string;
  currency: string;
  impact_sign: number | null;
  actual: string | null;
  budget: string | null;
  variance: string | null;
  signed_contribution: string | null;
  favourability: string;
  evidence_status: string;
  reason: string | null;
  evidence_row_ids: string[];
}

export interface DriversPayload {
  period: string;
  selected_account: string;
  selected_account_name: string;
  currency: string;
  comparison_basis: string;
  status: string;
  missing_reason: string | null;
  materiality_threshold: string | null;
  materiality_rate: string | null;
  top_n: number | null;
  total_variance: string | null;
  total_presented: string | null;
  sum_presented: string | null;
  rounding_residual: string | null;
  residual_bound_minor_units: string | null;
  neutral_count: number;
  items: Contribution[];
  interpretation_warning: string;
}

export interface Decomposition {
  period: string;
  account_id: string;
  account_code: string;
  account_name: string;
  currency: string;
  unit: string | null;
  comparison_basis: string;
  has_drivers: boolean;
  missing_reason: string | null;
  actual_amount: string | null;
  budget_amount: string | null;
  total_variance: string | null;
  actual_quantity: string | null;
  budget_quantity: string | null;
  actual_rate: string | null;
  budget_rate: string | null;
  rate_variance: string | null;
  volume_variance: string | null;
  unexplained: string | null;
  rounding_residual: string | null;
  residual_bound_minor_units: string | null;
  favourability: string | null;
  assumption_ids: string[];
  evidence_row_ids: string[];
  formula: string;
}

export interface QualityDataset {
  dataset: string;
  rows_read: number | null;
  accepted: number | null;
  warning: number | null;
  blocked: number | null;
  status: string;
  available: boolean;
  source_counts_available: boolean;
  missing_dimensions: number;
  missing_periods: string[];
  findings: [string, number][];
  notes: string[];
}

export interface QualityPayload {
  period: string;
  datasets: QualityDataset[];
  counts: { rows_read: number; accepted: number; warning: number; blocked: number };
  counts_complete: boolean;
  zero_is_measured: boolean;
}

export interface OverviewKpi {
  actual: string | null;
  budget: string | null;
  variance: string | null;
  variance_pct: string | null;
  variance_pct_presented: string | null;
  favourability: string | null;
  zero_budget: boolean;
  missing_reason: string | null;
  metric_identity: string;
  comparison_basis: string;
}

export interface OverviewPayload {
  snapshot_id: string;
  period: string;
  currency: string;
  comparison_basis: string;
  state_digest: string;
  revenue: OverviewKpi;
  gross_profit: OverviewKpi;
  operating_result: OverviewKpi;
  margins: Record<
    string,
    {
      actual: string | null;
      budget: string | null;
      difference: string | null;
      difference_presented: string | null;
      favourability: string | null;
      reason_actual: string | null;
      reason_budget: string | null;
    }
  >;
  top_favourable: Contribution[];
  top_unfavourable: Contribution[];
  ranking_status: string;
  ranking_missing_reason: string | null;
  rounding_residual: string | null;
  data_quality: {
    counts: {
      counts: { rows_read: number; accepted: number; warning: number; blocked: number };
      counts_complete: boolean;
    };
  };
  verification: Record<string, number>;
}

export interface EvidenceRow {
  row_id: string;
  dataset?: string | null;
  batch_id: string;
  account_id: string;
  period: string;
  currency: string;
  amount: string;
  source_sha256: string;
  row_status: string;
  dimensions: Record<string, string>;
  description?: string | null;
}

export interface EvidencePayload {
  snapshot_id: string;
  cell: {
    cell_key: string;
    metric_identity: string;
    account_id: string | null;
    period: string;
    currency: string;
    unit: { kind: string; scale: number };
    comparison_basis: string;
    direction: string;
    value: string | null;
    value_reason: string | null;
    formula: string;
  };
  lineage: {
    batch_ids: string[];
    source_sha256s: string[];
    row_ids: string[];
    model_version: string | null;
    available: boolean;
  };
  evidence_available: boolean;
  missing_row_ids: string[];
  missing_row_count: number;
  page: number;
  page_size: number;
  row_count: number;
  rows: EvidenceRow[];
  has_more: boolean;
}

export interface VerifiedFact {
  claim_id: string;
  metric_identity: string;
  account: string | null;
  account_name: string | null;
  metric_label: string;
  period: string;
  currency: string;
  comparison_basis: string;
  direction: string;
  value: string;
  formatted_value: string;
  unit: string;
  text: string;
  cell_ids: string[];
  evidence_note: string;
}

export interface ClaimView {
  claim_id: string;
  claim_type: string;
  status: string;
  text: string;
  reasons: string[];
}

export interface AgentResponse {
  request_id: string;
  status: string;
  answer_kind?: string;
  summary: string;
  verified_facts: VerifiedFact[];
  unsupported_claims: ClaimView[];
  unverifiable_claims: ClaimView[];
  rejected_claims: ClaimView[];
  interpretations: string[];
  hypotheses: string[];
  recommendations: string[];
  kernel_observations: string[];
  data_quality_limitations: string[];
  counts: Record<string, number>;
  verification: {
    snapshot_id: string;
    fact_pack_digest: string;
    verification_version: string;
    authenticated: boolean;
    verified_count: number;
  } | null;
}

export interface AgentRunResult {
  run_id: string;
  question: string;
  snapshot_id: string;
  period: string | null;
  provider: { id: string; mode: string; label: string };
  stop_reason: string;
  response: AgentResponse;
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
  audit: Record<string, unknown>;
  budget: {
    model_calls: number;
    tool_calls: number;
    charged_tokens: number;
    reported_input_tokens: number | null;
    reported_output_tokens: number | null;
    unknown_usage_calls: number;
    payload_bytes: number;
    elapsed_seconds: number;
  };
}

export interface ClaimEntry {
  claim_id: string;
  claim_type: string;
  text: string;
  typed: {
    value: string;
    metric_identity: string;
    account: string | null;
    period: string;
    currency: string;
    unit: { kind: string; scale: number };
    comparison_basis: string;
    direction: string;
    cell_ids: string[];
    row_ids: string[];
  };
  original_status: string;
  effective_status: string;
  reasons: string[];
  reason: string | null;
  snapshot_id: string;
  fact_pack_digest: string;
  verification_version: string;
  verified_statement: string | null;
  verified_statement_exact: string | null;
  reviews: {
    review_id: string;
    reviewer: string;
    decision: string;
    reason: string;
    created_at: string;
  }[];
  created_at: string;
  model_id: string | null;
  prompt_version: string | null;
}

export interface ProviderInfo {
  id: string;
  label: string;
  mode: string;
  configured: boolean;
  live_compatibility_tested: boolean;
  requires_egress: boolean;
  note: string;
}

export interface MappingInfo {
  mapping_id: string;
  kind: string | null;
  format: string | null;
  schema_version: string | null;
  columns: string[];
  dimensions: string[];
}
