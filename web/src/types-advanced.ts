export interface AggregatePayload {
  metric: string;
  metric_identity: string;
  account_code: string | null;
  account_name: string;
  window_start: string;
  window_end: string;
  periods: string[];
  currency: string;
  actual_label: string;
  comparison_label: string;
  status: "complete" | "partial" | "missing";
  actual: string | null;
  comparison: string | null;
  variance: string | null;
  variance_pct_presented: string | null;
  favourability: string | null;
  missing_reason: string | null;
  missing_actual_periods: string[];
  missing_comparison_periods: string[];
  complete: boolean;
}

export interface AuditFindingPayload {
  finding_id: string;
  period: string;
  account_code: string | null;
  classification: "exception" | "warning" | "unavailable";
  status: string;
  observed: string | null;
  expected: string | null;
  reason: string;
  evidence_row_ids: string[];
  dimensions: Record<string, string>;
}

export interface AuditControlPayload {
  control_id: string;
  version: string;
  title: string;
  objective: string;
  rule: string;
  classification: string;
  threshold: string;
  missing_data_behavior: string;
  limitations: string;
  status: "pass" | "exception" | "warning" | "unavailable";
  evaluated: number;
  unavailable_reason: string | null;
  findings: AuditFindingPayload[];
}

export interface AuditPayload {
  snapshot_id: string;
  input_digest: string;
  model_version: string;
  currency: string;
  periods: string[];
  counts: Record<string, number>;
  limitations: string;
  controls: AuditControlPayload[];
}

export interface ReviewHistoryItem {
  id: string;
  finding_id: string;
  reviewer: string;
  decision: string;
  reason: string;
  previous_state: string;
  created_at: string;
}

export interface StoredFinding {
  finding_id: string;
  run_id: string;
  snapshot_id: string;
  control_id: string;
  control_version: string;
  period: string;
  account_code: string | null;
  classification: string;
  status: string;
  observed: string | null;
  expected: string | null;
  reason: string;
  currency: string;
  evidence_row_ids: string[];
  dimensions: Record<string, string>;
  review_state: string;
  review_history: ReviewHistoryItem[];
}

export interface StoredAuditRun {
  run_id: string;
  snapshot_id: string;
  input_digest: string;
  model_version: string;
  periods: string[];
  dimension: string | null;
  control_set_version: string;
  counts: Record<string, number>;
  created_at: string;
  findings: StoredFinding[];
}

export interface ReviewResult {
  review_id: string;
  finding_id: string;
  review_state: string;
  review_history: ReviewHistoryItem[];
  control_status: string;
  note: string;
}
