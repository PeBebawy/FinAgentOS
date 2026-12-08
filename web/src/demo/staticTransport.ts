/**
 * The static demo transport.
 *
 * It answers the same paths the local HTTP API serves, from a precomputed
 * fixture document. Keeping the transport (rather than the pages) pluggable
 * means the demo reuses the exact components, types and formatting of the
 * local application, and cannot drift into a second implementation.
 *
 * Operations that need the local application — importing, recomputing,
 * persisting a human review, running a live model — throw a labelled
 * `DemoUnsupportedError` instead of pretending to work.
 */
import { ApiError, DemoUnsupportedError, type Transport } from "../api";
import type { AgentRunResult } from "../types";
import type { DemoAgentScenario, DemoFixture } from "./fixture";

export const SCRIPTED_QUESTION_POLICY =
  "The static demonstration answers only the listed questions. Arbitrary questions require the local application with an approved provider.";

function query(path: string): URLSearchParams {
  const marker = path.indexOf("?");
  return new URLSearchParams(marker >= 0 ? path.slice(marker + 1) : "");
}

function withoutQuery(path: string): string {
  const marker = path.indexOf("?");
  return marker >= 0 ? path.slice(0, marker) : path;
}

function asObject(value: unknown, what: string): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new ApiError("E_DEMO_FIXTURE", `the precomputed fixture has no ${what}`, 500);
  }
  return value as Record<string, unknown>;
}

function periodOf(fixture: DemoFixture, requested: string | null): string {
  const available = Object.keys(fixture.periods).sort();
  if (requested && available.includes(requested)) return requested;
  const latest = available.at(-1);
  if (latest === undefined) {
    throw new ApiError("E_DEMO_FIXTURE", "the fixture carries no financial period", 500);
  }
  return latest;
}

function scriptedScenario(fixture: DemoFixture, question: string): DemoAgentScenario | null {
  const wanted = question.trim().toLowerCase().replace(/\?$/, "").replace(/\s+/g, " ");
  for (const scenario of fixture.agent.scenarios) {
    const candidate = scenario.question
      .trim()
      .toLowerCase()
      .replace(/\?$/, "")
      .replace(/\s+/g, " ");
    if (candidate === wanted) return scenario;
  }
  return null;
}

function runResult(scenario: DemoAgentScenario): AgentRunResult & { schema_version: string } {
  const response = asObject(scenario.response, `response for ${scenario.key}`);
  return {
    schema_version: "1.0.0",
    run_id: scenario.audit_run_id,
    question: scenario.question,
    snapshot_id: String((response["verification"] as { snapshot_id?: string } | null)?.snapshot_id ?? ""),
    period: null,
    provider: {
      id: "scripted",
      mode: "simulated",
      label: "Scripted demonstration (no model contacted)",
    },
    stop_reason: scenario.stop_reason,
    response: response as unknown as AgentRunResult["response"],
    tool_results: scenario.tool_results,
    audit: {
      precomputed: true,
      scenario: scenario.key,
      tool_summaries: scenario.tool_summaries,
    },
    budget: {
      model_calls: scenario.budget.model_calls,
      tool_calls: scenario.budget.tool_calls,
      charged_tokens: scenario.budget.charged_tokens,
      reported_input_tokens: null,
      reported_output_tokens: null,
      unknown_usage_calls: 0,
      payload_bytes: scenario.budget.payload_bytes,
      elapsed_seconds: 0,
    },
  };
}

async function reportBlob(assetBase: string, format: string, fixture: DemoFixture): Promise<Blob> {
  const entry =
    fixture.reports.find((report) => report.format === format) ??
    fixture.reports.find((report) => report.format === "html");
  if (!entry) throw new DemoUnsupportedError("this demonstration carries no downloadable report");
  const response = await fetch(`${assetBase}${entry.file}`, { credentials: "omit" });
  if (!response.ok) {
    throw new ApiError("E_DEMO_ASSET", "the precomputed report could not be loaded", response.status);
  }
  return response.blob();
}

export interface StaticTransportOptions {
  /** Loader for the fixture document (resolved once and cached by the caller). */
  load: () => Promise<DemoFixture>;
  /** Base URL that static assets are served from, with a trailing slash. */
  assetBase?: string;
}

export function createStaticTransport(options: StaticTransportOptions): Transport {
  const assetBase = options.assetBase ?? "/";

  return async (path, init, _unsafe) => {
    const fixture = await options.load();
    const clean = withoutQuery(path);
    const search = query(path);
    const method = (init?.method ?? "GET").toUpperCase();

    if (method !== "GET") {
      if (/\/agent\/runs$/.test(clean)) {
        const body = typeof init?.body === "string" ? JSON.parse(init.body) : {};
        const question = String((body as { question?: unknown }).question ?? "");
        const scenario = scriptedScenario(fixture, question);
        if (!scenario) throw new DemoUnsupportedError(SCRIPTED_QUESTION_POLICY);
        return runResult(scenario);
      }
      if (/\/claims\/[^/]+\/reviews$/.test(clean)) {
        throw new DemoUnsupportedError(
          "Human review writes need the local application; the demonstration shows recorded reviews only.",
        );
      }
      if (/\/recompute$/.test(clean)) {
        throw new DemoUnsupportedError(
          "Independent recomputation runs in the Python kernel; it is not available in the static demo.",
        );
      }
      if (/\/imports$/.test(clean) || /\/compute$/.test(clean) || /\/workspaces(\/demo)?$/.test(clean)) {
        throw new DemoUnsupportedError(
          "Importing financial data and creating workspaces need the local application.",
        );
      }
      throw new DemoUnsupportedError("This operation is not available in the static demonstration.");
    }

    if (clean === "/health") {
      return {
        status: "precomputed",
        version: String(fixture.generated_by["finagentos_version"] ?? ""),
      };
    }
    if (clean === "/providers") return { providers: fixture.providers };
    if (clean === "/mappings") return { mappings: [] };
    if (clean === "/workspaces") return { workspaces: [fixture.workspace] };
    if (clean === "/agent/questions") {
      return {
        provider: fixture.agent.provider,
        questions: fixture.agent.scenarios.map((scenario) => ({
          key: scenario.key,
          question: scenario.question,
        })),
        unsupported_question_policy: SCRIPTED_QUESTION_POLICY,
      };
    }
    if (clean === "/agent/runs" || /^\/workspaces\/[^/]+\/agent\/runs$/.test(clean)) {
      return {
        runs: fixture.agent.scenarios.map((scenario) => ({
          run_id: scenario.audit_run_id,
          request_id: `request-${scenario.key}`,
          workspace_id: fixture.workspace.workspace_id,
          snapshot_id: fixture.provenance.snapshot_id,
          state_digest: fixture.provenance.state_digest,
          provider_name: "scripted-fake",
          model_id: "fake-model",
          prompt_version: "1.0.0",
          registry_version: fixture.provenance.registry_version,
          verification_version: fixture.provenance.verification_version,
          stop_reason: scenario.stop_reason,
          started_at: null,
          finished_at: null,
          tool_calls: scenario.tool_results.map((result, index) => ({
            seq: index + 1,
            call_id: result.call_id,
            name: result.name,
            outcome: result.status,
            error_code: result.error_code,
            payload_bytes: result.payload_bytes,
          })),
          provider_calls: [],
          claims: {
            ids: scenario.proposed_claims,
            verified_ids: scenario.proposed_claims.filter((claim) =>
              (scenario.unsupported_claims ?? []).every((row) => row.claim_id !== claim),
            ),
            rejected: scenario.rejected_claims,
          },
          budget: {
            model_calls: scenario.budget.model_calls,
            tool_calls: scenario.budget.tool_calls,
            charged_tokens: scenario.budget.charged_tokens,
            reported_input_tokens: null,
            reported_output_tokens: null,
            unknown_usage_calls: 0,
            payload_bytes: scenario.budget.payload_bytes,
            elapsed_seconds: 0,
          },
          containment: { executed_violations: 0, rejected_attempts: 0 },
          precomputed: true,
        })),
      };
    }
    if (/^\/workspaces\/[^/]+$/.test(clean)) return { workspace: fixture.workspace };
    if (/^\/workspaces\/[^/]+\/snapshots$/.test(clean)) {
      return { snapshots: fixture.workspace.snapshots };
    }
    if (/^\/workspaces\/[^/]+\/claims$/.test(clean)) {
      return fixture.claims;
    }
    if (/\/report$/.test(clean)) {
      return reportBlob(assetBase, search.get("format") ?? "html", fixture);
    }

    const snapshotMatch = clean.match(
      /^\/workspaces\/[^/]+\/snapshots\/[^/]+\/(overview|pnl|variance|margins|drivers|decomposition|data-quality|evidence|drivers\/evidence)$/,
    );
    if (snapshotMatch) {
      const kind = snapshotMatch[1];
      const period = periodOf(fixture, search.get("period"));
      const payload = fixture.periods[period];
      if (!payload) {
        throw new ApiError("E_DEMO_FIXTURE", `the fixture has no period ${period}`, 404);
      }
      switch (kind) {
        case "overview":
          return { overview: payload.overview };
        case "pnl":
          return { pnl: payload.pnl };
        case "variance":
          return { variance: payload.variance };
        case "margins":
          return { margins: payload.margins };
        case "drivers":
          return { drivers: payload.drivers };
        case "data-quality":
          return { quality: payload.quality };
        case "decomposition": {
          const account = search.get("account") ?? "REV-SUB";
          const decomposition = payload.decomposition[account];
          if (!decomposition) {
            throw new ApiError(
              "E_DEMO_FIXTURE",
              `no precomputed decomposition for ${account}`,
              404,
            );
          }
          return { decomposition };
        }
        case "evidence": {
          const cellKey = search.get("cell_key") ?? "";
          const evidence = payload.evidence[cellKey];
          if (!evidence) {
            throw new ApiError("E_DEMO_FIXTURE", "no precomputed evidence for that cell", 404);
          }
          return { evidence };
        }
        case "drivers/evidence": {
          const contributionId = search.get("contribution_id") ?? "";
          const evidence = payload.contribution_evidence[contributionId];
          if (!evidence) {
            throw new ApiError(
              "E_DEMO_FIXTURE",
              "no precomputed evidence for that contribution",
              404,
            );
          }
          return { contribution_evidence: evidence };
        }
        default:
          break;
      }
    }
    throw new ApiError("E_DEMO_ROUTE", `the static demo does not serve ${clean}`, 404);
  };
}
