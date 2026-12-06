FAOS-002 - MARKET & COMPETITIVE RESEARCH: FinAgentOS
Date: 6 December 2026 | Scope: AI-powered FP&A platforms, agentic finance platforms,
open-source financial analytics software, open-source financial AI agents, relevant GitHub
repositories, and prior art named FinAgentOS.

Evidence convention used throughout:
  [n]      claim traceable to a primary source listed in section 9
  (infer)  my synthesis of cited facts (not itself a sourced claim)
  (assum)  planning assumption, unverified
GitHub repository URLs are given inline where a repository is discussed; their star counts
and licences were read from the GitHub REST API and each project's LICENSE file on
2026-12-06.

================================================================================
1. EXECUTIVE SUMMARY
================================================================================

* Commercial FP&A has converged on "AI agents inside a governed, cloud-hosted planning
  model". Anaplan ships role-based agents - CoModeler plus Finance, Sales, Supply Chain and
  Workforce Analyst agents - as part of "Anaplan Intelligence" [1]. Pigment ships Modeler,
  Analyst and Planner Agents that work "directly inside your planning environment" against
  governed models with auditable change history [3]. Planful embeds Planner, Analyst, Help,
  Projections and Signals across its FP&A suite and markets "bring your own AI to your
  data" [4]. Datarails sells an AI Suite plus a "FinanceOS AI Connector" [12]. Drivetrain
  calls itself AI-native FP&A with source citations and an audit trail [13].
* Agentic finance is no longer a distinct category. BlackLine's Verity AI platform ships a
  Finance Control Console, agentic orchestration and MCP connectivity, serving roughly
  4,300 customers [5]. FloQast's Close AI builds agents from a close you have already done
  and attaches documentation to every entry [11]. Numeric calls itself an "agent-first
  system of record" that can replace NetSuite, with Prism surfacing daily agent items for
  review [6]. Basis runs client month-end close, tax preparation and audit testing agents
  for accounting firms [14]. Ramp's agents are trained on each customer's policy and
  controls across 85,000+ businesses [7][8].
* Pricing is almost uniformly quote-based and enterprise-priced. A secondary benchmark
  report puts Anaplan at $500K-$2.5M+ in year one, Planful at $200K-$750K over three years,
  FloQast at roughly $25K-$100K+ and Numeric at roughly $20K-$80K+ [20]; only spend
  management publishes per-user prices (Ramp Plus $15/user/month, Brex $12/user/month)
  [7][9].
* Open-source AI finance is entirely investing/trading oriented. TradingAgents (125,565
  stars, Apache-2.0) is "Towards Agentic Finance Research" [16]; ai-hedge-fund (65,012
  stars, MIT) describes itself as "a proof of concept for an AI-powered hedge fund" that
  is "not intended for real trading" and needs a paid market-data API key [17]; FinGPT
  (21,773 stars, MIT) is an open-source financial LLM project [18]; Microsoft's RD-Agent
  (15,647 stars, MIT) automates quant R&D.
* Open-source finance *applications* are personal finance (Actual "a local-first personal
  finance app", Firefly III "a personal finances manager", Maybe "personal finance app for
  everyone"), small self-hosted accounting cores (beancount-io 808 stars MIT, LedgerForge
  284 stars Apache-2.0), or very small agent-native accounting projects (financeos 3 stars
  AGPL-3.0 [19], boki 10 stars AGPL-3.0, Accounting-Ops 5 stars Apache-2.0,
  franken_accounting 32 stars). See the table in section 2.
* Consequence (infer): the intersection "open source + managerial finance (FP&A) +
  agentic + local-first + deterministic core" is effectively unoccupied. The closest
  artefacts are financeos (AGPL-3.0, double-entry ledger, Ollama/LM Studio support, MCP
  server, audit trail, deterministic fallback when the model refuses) [19] and
  RZ-Logic/finagent-os (MIT, 3 stars, "governance-first AI agent platform ... deterministic
  policy spine, MCP read surface, audit trail", branded "FinAgent OS"). OpenBB remains the
  strongest OSS financial-software brand (76,102 stars, Apache-2.0 LICENSE), but it is an
  investment-research data and agent platform, not a management-finance workbench [15].
* Name availability is mixed. "finagentos" is free on PyPI, npm, crates.io, Docker Hub and
  Hugging Face, and the GitHub organisation name is free; but finagentos.com is REGISTERED
  and runs a live Latvian-language product literally named "FinAgent OS" (SIA tax calendar,
  PEPPOL BIS 3.0 e-invoice XML, online audits, a construction estimating OS) [23][24].
  "FINANCEOS" is a live registered US trademark of Datarails Ltd. [12][22].
* A USPTO wordmark search returns no "FINAGENTOS" and no "FINAGENT" records, while a control
  query returns hits, so the search itself executed correctly [22]. EUIPO/WIPO, national
  registries and common-law use were not searched, so clearance is still outstanding
  (infer). None of this is legal advice.
* Bottom line: the product gap is real and narrow - a verifiable, deterministic,
  local-first financial model with optional AI narration - but the name needs a decision
  before any public launch.

================================================================================
2. COMPETITIVE COMPARISON (10 relevant commercial products)
================================================================================

TABLE 2A - Profile: customers, core functionality, pricing/licensing, AI capability
(all rows verified from the vendor's own pages unless flagged)

Product | Target customers | Core functionality | Pricing & licensing | AI capability (verified)
--------|------------------|--------------------|----------------------|------------------------
Anaplan | Large enterprise, multi-function | Connected planning across finance, sales, supply chain, workforce | Quote-based, enterprise; no public list price [20] | Role-based agents; CoModeler turns plain language into model specs and "never makes changes automatically" - a human approves the build plan [1][2]
Pigment | Enterprise | AI-first business planning and performance management, shared across teams | Quote-based, enterprise (no list price published) | Modeler Agent (intent modelling), Analyst Agent (conversational, with code execution), Planner Agent (scenarios), Custom Agents; governed models, role-based permissions, auditable change history [3]
Planful | Mid-market and enterprise | Planning, close, consolidation and reporting in one suite | Quote-based; secondary estimate $200K-$750K three-year TCO [20] | Planner/Analyst/Help Agents, ML Projections, anomaly Signals, "bring your own AI to your data" [4]
Drivetrain | Mid-market finance teams | Budgeting, headcount, revenue and scenario planning, cash forecasting, 800+ connectors | Quote-based (no list price published) | Scenario, Modeling, Formula, BvA, Reporting and data-transformation agents; audit trail, source citations, MCP server; "without hallucinated numbers ... reviewable, versioned, and traceable to its source" [13]
Datarails | SMB to mid-market | Excel-native reporting, close and planning; FinanceOS connector to external AI tools | Professional / Premium / Expert tiers, all quote-only [12] | AI Suite (chat, agents, custom agents) plus FinanceOS AI Connector into consolidated, audit-ready financials [12]
BlackLine | Enterprise CFO and controllers (approx. 4,300 customers) | Record-to-report and invoice-to-cash: reconciliations, accruals, consolidation, collections; agentic orchestration; MCP | Quote-based, enterprise (no list price published) | Verity AI multi-agent close (Verity Prepare GA July 2026), Verity Match, Verity Score, Verity Retrieve; Finance Control Console with deterministic guardrails and human-in-the-loop approvals; Databricks OpenSharing [5]
FloQast | Mid-market and enterprise | Close management: checklists, reconciliations, accounting operations | "Pricing Built Around Value, Not Headcount" - quote-based, not per-seat [10] | Close AI agents built from your own closes or a prebuilt library; documentation attached to every entry; locked approved journals; COSO-aligned AI governance and a prebuilt AI risk and control matrix [11]
Numeric | Scale-ups and VC-backed companies | Close management, cash and billing, ERP replacement, analytics | Custom - based on transaction volume and seats [6] | "Agent-first system of record"; in-app Prism AI surfacing daily agent items for review; AI parsing of bank statements for cash reconciliation; auto-reconciliations [6]
Basis | Accounting firms (CAS, tax, audit) and corporate accounting teams | AI agents running client month-end close, tax return preparation, audit testing | No published price; demo or waitlist, sales-led [14] | Agents that cite evidence behind every conclusion; end-to-end tax platform announced; reviewer-in-the-loop - agents do the work, humans judge [14]
Ramp | 85,000+ SMB and mid-market businesses [8] | Corporate cards, spend management, expense review | Ramp Free $0/user/month; Plus $15/user/month; Enterprise custom [7] | Ramp Intelligence agents trained on your policy and controls; low-risk approvals handled, risky or ambiguous transactions flagged to a human; expense-review and compliance agents [8]
Brex | Startups and SMB | Corporate cards, spend management, startup banking | $0 and $12/user/month plus custom tiers [9] | Brex AI expense assistant with auto-filled expense reports; AI-powered compliance audit detection and insights; AI rule suggestions on mapping [9]

TABLE 2B - Architecture (where public), strengths, limitations, and the gap we can attack

Product | Architecture (publicly documented) | Strengths | Limitations vs FinAgentOS | Our differentiation
--------|------------------------------------|-----------|-------------------------|---------------------
Anaplan [1][2] | Cloud SaaS; "all AI processing happens securely inside the Anaplan Cloud"; agent output combined with Anaplan's own calculation engine | Scale, governance, agent roster, transparent build plans, human approval on model changes | Cloud-only, enterprise price, quote-only, no local or offline mode | Local-first, zero seat cost, BYOK or Ollama, deterministic ledger the user owns
Pigment [3] | Cloud; agents operate "directly inside your planning environment", with role-based permissions | Governed models, auditable change history, scenario exploration, code execution in conversations | Cloud-only, quote-only, enterprise scale, no BYOK | Self-hostable model + agent layer under an OSI licence, no cloud dependency
Planful [4] | Cloud FPM suite with AI embedded across roles | Planning, close and consolidation in one place; explicit BYO-AI story | Quote-based, AI sold as add-ons, mid-market TCO | Permissive-licensed open core, LLM optional, runs on a laptop, Excel-friendly exports
Drivetrain [13] | Cloud; multi-dimensional model, MCP server, Slack bot, 800+ connectors, access control | Agent roster, source citations, audit trail, connector breadth | Cloud-only, quote-only, needs a connector estate to be useful | Open calculation kernel with verifiable claims and no vendor dependency
Datarails [12] | Cloud with an Excel/Sheets layer; FinanceOS connector to third-party AI tools | Excel continuity, AI agents, permission-based governance | Quote-only; the "FinanceOS" name is already a Datarails trademark [22] | Distinct namespace, per-cell citation ledger, deterministic recomputation checks
BlackLine [5] | Cloud platform (Studio360) + Verity AI; MCP agent connectivity; Databricks OpenSharing | Enterprise control layer, 25 years of accounting process IP | Expensive, long enterprise sales cycle, closed source | The same control primitives (deterministic guardrails, append-only audit) in an OSS self-hosted stack
FloQast [10][11] | Cloud; agent library and governance matrix on one platform | Agent library, COSO governance, auditable entries, evidence capture | Quote-based, not local, closed source | Governance artefacts (risk and control matrix) plus a deterministic engine in one open project
Numeric [6] | Cloud; agent-first data platform with Prism in-app AI | Close plus ERP replacement, agent work queue, bank-statement AI parsing | Custom pricing, cloud, ERP replacement complexity | Local-first close data model with no ERP replacement needed for MVP
Basis [14] | Cloud; agent platform across CAS, tax and audit practices | Long-horizon workflows, cited evidence, reviewer-first design | Sales-only, no public price, cloud, aimed at firms not in-house FP&A | Same evidence-first workflow model, but open, self-hosted, controller-focused
Ramp [7][8] | Cloud plus an "AI operating system" layer across products; agents trained on customer policy | Transparent published pricing, policy-aware agents, human escalation | Spend domain only, cloud, per-user seat pricing | Same model choice (BYOK/local) aimed at the analyst and model layer, free to run
Brex [9] | Cloud; AI across rules, approval chains and compliance | Low entry price, AI expense assist | Cards and spend only, cloud, per-user pricing | Local analysis of the numbers the team already owns

TABLE 2C - Open-source landscape: what exists and why it does not close the gap

Project (URL) | Stars / licence | What it is | Why it is not the competitor
------------------|------------------|-----------|------------------------------
github.com/OpenBB-finance/OpenBB | 76,102 / Apache-2.0 (repository LICENSE states all files Apache-2.0) [15] | "Open Data Platform for analysts, quants and AI agents"; agents-for-openbb (MIT, 416 stars) and backends-for-openbb (MIT, 222 stars) | Investment-research data and agent layer; the company is commercialising the workspace [21]; no FP&A model, no deterministic financial kernel [15]
github.com/TauricResearch/TradingAgents | 125,565 / Apache-2.0 | "Towards Agentic Finance Research"; multi-agent research with compute tools; supports OpenAI, Anthropic, Google, DeepSeek, OpenRouter plus self-hosted vLLM and Ollama; a Tauric API key now provides filings, statements and news | Trading research, not management finance; part of the data path now runs through a vendor key [16]
github.com/virattt/ai-hedge-fund | 65,012 / MIT | "Proof of concept for an AI-powered hedge fund"; needs a Financial Datasets API key or a funded wallet; multiple model providers | Investment decisions only; no ledger, no budget-vs-actual model [17]
github.com/AI4Finance-Foundation/FinGPT | 21,773 / MIT | Open-source financial LLMs and data pipelines | Model and benchmark project, not an FP&A application [18]
github.com/microsoft/RD-Agent | 15,647 / MIT | Agentic R&D automation; R&D-Agent-Quant (NeurIPS 2025), FT-Dojo (ICML 2026) | Research automation for quant and ML engineering, not finance-team workflows
github.com/shimentosh/financeos | 3 / AGPL-3.0 | Self-hosted double-entry ledger, integer money, Ollama/LM Studio/any OpenAI-compatible endpoint, MCP server, audit trail, deterministic fallback when the model refuses | Closest philosophical match, but personal/SMB ledger, no FP&A planning, tiny community, copyleft [19]
github.com/RZ-Logic/finagent-os | 3 / MIT | "Governance-first AI agent platform for SOX-regulated crypto finance"; deterministic policy spine, MCP read surface, append-only audit | Same brand word ("FinAgent OS"), crypto/SOX niche, tiny - a name collision to avoid
github.com/bex-co/beancount-io | 808 / MIT | Plain-text double-entry bookkeeping "for humans and AI agents" | Accounting substrate, no management reporting or agents
github.com/devaccuracy/ledgerforge | 284 / Apache-2.0 | Double-entry ledger for agent money movement; integer money, verifiable audit chain, server-enforced limits and approvals, MCP server | Payments/ledger primitive, not FP&A
github.com/actualbudget/actual | 30,725 / MIT | "A local-first personal finance app" (zero-sum budgets) | Personal finance; demonstrates local-first UX, not corporate FP&A
github.com/apache/superset | 75,810 / Apache-2.0 | Data exploration and BI | BI layer only; no financial semantics, no agent governance
github.com/grafana/grafana | 78,477 / AGPL-3.0 | Observability and dashboards | Infrastructure, not finance
github.com/metabase/metabase | 50,814 | OSS BI; AGPL outside the top-level "enterprise" directory, Metabase Commercial License inside it | BI layer with licence asymmetry
github.com/firefly-iii/firefly-iii | 25,415 / AGPL-3.0 | Personal finance manager | Personal finance
github.com/maybe-finance/maybe | 54,169 / AGPL-3.0 | Personal finance app for everyone | Personal finance; last push 2025-07
github.com/edrin09/boki | 10 / AGPL-3.0 | Offline-first accounting, BYO LLM (local Ollama), read-only MCP, AI writes drafts only and humans approve | Very close to our stance, but accounting not FP&A, and no financial-analysis kernel
github.com/Unicorn-Commander/Accounting-Ops | 5 / Apache-2.0 | Self-hosted agent-native accounting; 78 MCP tools; Ollama in the stack | Multi-tenant platform project, not a single-user FP&A workbench
github.com/Dicklesworthstone/franken_accounting | 32 / non-standard | Evidence-native, bitemporal append-only double-entry ledger in Rust with MCP | Ledger primitive; no FP&A layer, licence not OSI-standard

================================================================================
3. FIVE EVIDENCE-SUPPORTED MARKET GAPS
================================================================================

GAP 1 - No open-source FP&A workbench for the money side of the business.
  Evidence: the large OSS AI-finance projects are trading and research oriented - TradingAgents
  is "Towards Agentic Finance Research" [16], ai-hedge-fund is a "proof of concept ... not
  intended for real trading" [17], FinGPT is financial LLMs [18] - while OSS finance
  applications are personal finance (Actual, Firefly III, Maybe) or small accounting cores
  (beancount-io, LedgerForge). Commercial FP&A is quote-only and priced at $20K-$2.5M+ [20].
  Nobody serves the controller with an OSS, self-hosted, budget-vs-actual and driver-based
  planning workbench. (infer)

GAP 2 - "Deterministic core, AI at the edge" is a commercial feature, not an open standard.
  Evidence: Anaplan sells the combination of AI with its own calculation engine as a
  differentiator and keeps all processing in its cloud [2]; BlackLine sells "deterministic
  guardrails" and a control console [5]; Drivetrain sells traceability of every change to
  its source [13]. OSS AI-finance projects have no equivalent discipline - ai-hedge-fund lets
  agents decide trades [17], and the only OSS project stating a deterministic fallback rule is
  financeos with 3 stars [19]. An open, auditable calculation kernel with the LLM demoted to
  narration is unclaimed. (infer)

GAP 3 - Claim verification is proprietary and incomplete.
  Evidence: the strongest verification stories are commercial - Drivetrain's source citations
  and audit trail [13], Basis agents that cite evidence behind every conclusion [14],
  BlackLine's Finance Control Console with real-time agent observability and human-in-the-
  loop approvals [5]. No OSS project guarantees the combination we want: every AI-generated
  financial statement traceable to a specific model cell and independently recomputable.
  (infer)

GAP 4 - Data sovereignty and model optionality are enterprise-only.
  Evidence: Anaplan states all AI processing happens inside its cloud [2]; BlackLine,
  FloQast, Numeric, Basis and Datarails are all cloud SaaS with no offline or on-prem
  option [5][11][6][14][12]. The OSS projects that do offer local models are tiny - financeos
  with 3 stars and Ollama/LM Studio support [19], boki with 10 stars, Accounting-Ops with
  5 stars. Enterprise buyers are told they must buy governance consoles because there is no
  local-first, model-agnostic alternative to buy. (infer)

GAP 5 - The agent-native finance stack is fragmented, and the namespace is already crowded.
  Evidence: MCP is being adopted as the integration surface by vendors (BlackLine's
  agent-ready connectivity via MCP [5], Drivetrain's MCP server [13], OpenBB's agents and
  backends repositories [15], plus read-only MCP tools in boki, LedgerForge and
  beancount-io). There is no portable open contract for finance-model questions such as
  "gross margin by segment under scenario B, with the source rows attached". Meanwhile the
  name space is contested: "FINANCEOS" is Datarails' live registered trademark [12][22],
  "FinAgent OS" is already an open-source project brand (RZ-Logic/finagent-os), and
  finagentos.com runs a live Latvian product of that name [23][24]. (infer)

================================================================================
4. FIVE POTENTIAL DIFFERENTIATING FEATURES
================================================================================

D1 - Calculation kernel first, model second. The LLM never produces a number; it may only
  narrate values that already exist in the deterministic model. Every figure carries a cell
  id, formula, input versions and a recomputation check. This is the open, verifiable version
  of what Anaplan, BlackLine and Drivetrain sell inside their closed platforms [2][5][13].

D2 - Machine-checkable AI claims ("verifiable financial claims"). Each narrative sentence is
  attached to the cells and rows it used, and the platform recomputes and flags any claim
  that does not tie out; an exportable claim ledger goes to reviewers. This is the OSS
  equivalent of Drivetrain's source citations [13] and Basis's evidence citations [14], but
  enforced by the kernel rather than asserted by the vendor.

D3 - Local-first with zero mandatory infrastructure and optional models. A single-file
  SQLite/DuckDB database, runs offline on a laptop, Docker optional, no telemetry, no seat
  fees; BYOK for hosted models and Ollama / LM Studio / vLLM for local ones; the numeric
  product is fully usable with no key at all. This attacks the enterprise-only sovereignty
  gap (GAP 4) and the $20K-$2.5M+ price band [20].

D4 - Open agent interop via MCP in both directions. Expose the financial model as read-only
  MCP tools so Claude, ChatGPT or an OpenBB/TradingAgents-style agent can query governed
  numbers [15][16], and ingest agent-produced drafts as proposals with provenance. Vendors
  are already standardising on MCP [5][13], so an open implementation of it is positioning
  rather than a bet.

D5 - The management-finance layer that OSS accounting projects lack: driver-based plan,
  budget versus actuals with variance decomposition, 13-week cash flow and runway, ARR/MRR
  and unit-economics metrics, three-statement-style output, and Excel/CSV/beancount
  interchange so finance keeps its existing tools. OSS alternatives stop at the ledger
  (beancount-io, LedgerForge) or at personal budgets (Actual, Firefly III) - nobody serves
  the FP&A manager.

================================================================================
5. RECOMMENDED MVP SCOPE
================================================================================

Principle: ship a narrow vertical slice a controller can use on Monday - budget versus
actuals with trustworthy, cited commentary - and make every architectural constraint of the
brief provable in the demo (offline, no key, deterministic, cited).

Core (must have)
 1. Local-first engine: single-file SQLite with money as integer minor units or decimals
    (never float), chart of accounts, cost centres, one entity, append-only change log,
    CSV/Excel import and export.
 2. Management model: monthly actuals plus an annual budget by driver (revenue, price,
    volume, headcount, opex category), budget-versus-actual with variance decomposition
    (volume, price, mix, rate), 13-week cash flow with runway, ARR/MRR and gross margin,
    and scenario comparison.
 3. Deterministic report layer: versioned model snapshots, reproducible runs, PDF/HTML
    packs, and a "recompute and diff" command that proves two runs agree.
 4. Optional AI layer: BYOK (Anthropic, OpenAI, Gemini, OpenRouter) or a local
    Ollama/LM Studio/vLLM endpoint via any OpenAI-compatible interface. Capabilities:
    variance commentary, anomaly flagging, board-summary drafting, "why did gross margin
    move?". Every output carries citations to cells and rows plus a recomputation verdict;
    unverified claims are visibly marked and can be rejected by the reviewer.
 5. No-LLM guarantee: with no key and no local model the entire numeric product works and a
    banner states which AI features are unavailable.
 6. Interop: read-only MCP server exposing model queries, a stable CLI for CI and
    reproducible report builds, and a JSON/CSV API.
 7. Demo kit: one-command local start, a seeded demo company (a 40-person SaaS business
    with three years of monthly actuals, a budget and two scenarios), a scripted 5-minute
    demo path, documentation with an architecture diagram, and a test suite asserting
    determinism and citation validity.

Should have (only if the core lands early)
 8. Excel round-trip for budget owners; scenario manager UI; scheduled report delivery.

Not in MVP - see section 6.
Licence: Apache-2.0, to maximise corporate adoption and reuse, and to avoid the AGPL
friction the closest OSS analogue already carries [19].

================================================================================
6. FEATURES TO DELIBERATELY EXCLUDE FROM THE MVP
================================================================================

Exclude, and why
 - ERP / general-ledger replacement. Numeric and BlackLine win here with integrations and
   accumulated IP [6][5]; replacing the GL is a multi-year program, not an MVP.
 - Accounting-firm product: client books, tax returns, audit testing. Basis owns that
   position and sells to firms rather than to in-house FP&A [14].
 - Transaction-level spend automation, cards, reimbursements, payroll, AP/AR. Ramp and Brex
   own it with per-user economics [7][8][9].
 - Multi-entity consolidation, FX revaluation, statutory reporting. Complexity without
   differentiator.
 - Budget-approval workflow and multi-user collaboration. Local-first single-analyst is the
   wedge; collaboration invites the enterprise sales motion we are avoiding.
 - ML forecasting beyond transparent baselines. Driver-based forecasts plus simple
   regression/seasonality baselines are auditable; a black-box forecaster contradicts the
   verification promise [4][13].
 - Agent marketplace, plugin ecosystem, agent-to-agent negotiation. Engineering cost with no
   user value at MVP; an MCP read surface is enough [5][13].
 - Trading, brokerage, payment execution, crypto. Regulatory surface and reputational
   risk, and the OSS AI-finance crowd is already there without us [16][17].
 - Hosted SaaS, cloud accounts, multi-tenant hosting. Breaks "no mandatory recurring
   infrastructure cost" and the local-first story; possible later via sponsorship.
 - Enterprise controls as a sales feature (SSO/SCIM, SOC 2 / ISO 27001 / ISO 42001, ERP
   connectors). Instead ship the *substance* of controls - append-only audit, segregation of
   duties, deterministic guardrails - in code that an auditor can read.
 - Mobile apps, document-heavy RAG over PDFs, in-app spreadsheet editor.

================================================================================
7. TECHNICAL AND COMMERCIAL RISKS
================================================================================

Technical
 T1 LLM creep into numbers. Highest-severity risk: the moment the model asserts a figure,
    the verification promise dies. Mitigation: hard module boundary, kernel-only numbers, a
    CI invariant that no model call may produce a numeric claim, and a recomputation gate.
 T2 Financial-model credibility. Getting plan/actual/variance semantics wrong is worse than
    having no product - a finance user audits the first report. Mitigation: narrow,
    opinionated finance semantics; document assumptions; get five finance reviewers
    (assum: obtainable via community and recruiter network).
 T3 Ledger-versus-management tension. Accountants think in debits and credits, FP&A in
    drivers; a wrong underlying model poisons everything. Mitigation: one explicit
    double-entry substrate with a management view over it, or an honest management-only
    model with clearly labelled non-GAAP semantics.
 T4 Connector debt. CSV is easy; ERP realism is not. Risk of over-promising integrations.
    Mitigation: CSV/Excel/API first, and publish an integration protocol (MCP plus a
    documented schema) instead of many brittle connectors [5][13].
 T5 Single-user local-first limits collaboration, and shared-state sync is a rewrite.
    Accept for MVP; position as an analyst workstation plus CI-friendly CLI.
 T6 Model quality variance. BYOK means uneven provider behaviour and local models are
    weaker on reasoning. Mitigation: the deterministic path must cover everything that
    matters; AI only drafts language; ship a reference prompt suite.
 T7 Reproducibility. Pin dependencies, use decimal money, freeze fixtures, ship a
    determinism test (same input gives same bytes).
 T8 MCP and agent standards churn. Treat MCP as an adapter layer, not core.

Commercial and legal
 C1 Name collision (see section 8). finagentos.com is taken and in active use by a Latvian
    product in an adjacent SME-accounting space [23][24]; "FINANCEOS" is Datarails'
    registered trademark [12][22]; "FinAgent OS" is already an OSS project brand.
    Consequences: search confusion, a weak first impression for recruiters, and potential
    objections from adjacent vendors. Mitigation: decide the name now, before the first
    public demo.
 C2 Sustainability without infrastructure revenue. Funding must come from sponsorship,
    support and an optional hosted tier. Risks: maintenance drag and bus factor one.
 C3 Crowding. Well-funded agentic accounting startups and incumbents that now ship agents
    inside existing contracts (Anaplan, Pigment, Planful, BlackLine) [1][3][4][5].
 C4 Demand risk (infer): the absence of a leading OSS FP&A project can mean low demand, not
    only low supply. Mitigation: validate with ten finance professionals and a public demo
    before building breadth.
 C5 Liability and regulation. Outputs could be construed as financial advice or accounting
    opinions; EU AI Act transparency duties if hosted; data-protection rules for personal
    data in expense or payroll inputs. Mitigation: no auto-posting, human approval, an
    explicit "not accounting advice" scope, EU-first compliance posture.
 C6 Thin moat. If a large vendor open-sources a demo-grade version, the product is
    commoditised. Mitigation: the moat is the verification kernel plus the community around
    the model format and MCP contracts, not the UI.
 C7 Connector and data liability. Mitigation: a data-quality report per import,
    reconciliation checks, and refuse to publish AI commentary over unreconciled data.

================================================================================
8. FINAGENTOS NAME AVAILABILITY FINDINGS
================================================================================

Domains
 - finagentos.com: REGISTERED. RDAP record: registration 2026-10-23, expiration 2027-10-23,
   registrar Cloudflare, Inc., status "client transfer prohibited", nameservers
   guy/ingrid.ns.cloudflare.com, A record 185.158.133.1 [23].
 - finagentos.com is LIVE and is a Latvian-language product named "FinAgent OS": SIA and
   self-employed tax calendar, invoice extraction with VAT grouping and PEPPOL BIS 3.0 UBL
   XML e-invoice output, online audits and registry checks, plus a construction-industry
   estimating OS [24]. It sits in the same SME-accounting problem space we intend to enter.
 - Alternative TLDs where RDAP returned "not found" (no registration found): .org, .net,
   .dev, .ai, .app, .xyz, .finance, and .io and .sh via the Identity Digital RDAP endpoint.
   .co, .eu and .sh could not be verified (no RDAP bootstrap entry) - confirm with a
   registrar before relying on them.
 - Recommendation: assume .com is unavailable and the exact string is in live use in
   Latvia. If the name is kept, secure .org/.dev/.ai immediately; a .com redirect is only
   possible by agreement with the current owner.

Package and registry names (all clear as of 2026-12-06)
 - PyPI: finagentos, fin-agent-os, finagentos-cli - 404 not found.
 - npm: finagentos, fin-agent-os, finagentos-cli - 404 not found; npm already carries an
   unrelated package named "finagent" (0.0.13).
 - crates.io: finagentos, fin-agent-os - 404 not found.
 - Docker Hub: finagentos, finagentosorg, finagent-os - 0 repositories.
 - Hugging Face models: no match for finagentos or fin-agent-os.
 - GitHub: the "finagentos" user or organisation name is free (404). Repository names are
   taken by small projects - FinAgentOS x3 (goeldaksh06 1 star, PRAFULPAWAR8888 0 stars,
   ryanzht 1 star Apache-2.0) and finagent-os x5, including RZ-Logic/finagent-os (MIT, 3
   stars), which brands itself "FinAgent OS". No organisation-level conflict.

Trademarks (USPTO wordmark search, 2026-12-06) [22]
 - "finagentos": no results. "finagent": no results. Control query "blackline": many hits,
   which confirms the search executed.
 - "fin agent os": only unrelated marks (AGENT OS - live/pending, class 041; FIN OS -
   dead/abandoned, class 009).
 - "finance os": FINANCEOS - LIVE/REGISTERED, serial 97734138, Datarails Ltd. (Israel),
   class 042 (SaaS). A real collision in the adjacent "finance OS" phrase.
 - Not searched: EUIPO, WIPO Global Brand Database, national registries, company-name
   registries, common-law use. No legal opinion is offered here; a formal clearance search
   by counsel is required before a public launch.
 - Conclusion (infer): "FinAgentOS" is not currently blocked as a US wordmark and is
   technically free on the major package registries, but the .com domain and the visible
   product name are already in use by a Latvian vendor in an adjacent market, and the
   neighbouring "FinanceOS" mark is registered to Datarails. Recommendation: run formal
   clearance and treat a rename as a live possibility - for example, keep "FinAgentOS" as
   the project name but publish under a distinctive product mark.

================================================================================
9. SOURCES
================================================================================

Primary evidence base: 24 registered sources. Source 20 is a secondary benchmark report
and is labelled as such wherever quoted. The machine-readable list of all numbered sources
used in this report is at the end of the document.

Supporting pages consulted and cited inline (not numbered above):
  https://openbb.co/                                    (OpenBB commercial direction)
  https://github.com/microsoft/RD-Agent
  https://github.com/RZ-Logic/finagent-os
  https://github.com/bex-co/beancount-io
  https://github.com/devaccuracy/ledgerforge
  https://github.com/actualbudget/actual
  https://github.com/apache/superset
  https://github.com/grafana/grafana
  https://github.com/metabase/metabase
  https://github.com/firefly-iii/firefly-iii
  https://github.com/maybe-finance/maybe
  https://github.com/edrin09/boki
  https://github.com/Unicorn-Commander/Accounting-Ops
  https://github.com/Dicklesworthstone/franken_accounting
  https://github.com/nyx-builds/agent-ledger

Method note: star counts and licences were read from the GitHub REST API and each
project's LICENSE file on 2026-12-06; pricing was read from vendor pricing pages, except
source 20, a secondary benchmark report, which is labelled as such wherever quoted.
One licensing discrepancy worth flagging: a third-party directory lists OpenBB as
AGPL-3.0, while the repository's own LICENSE file and pyproject both state Apache-2.0 [15];
the repository is the authoritative source here.

================================================================================
10. FINAL PRODUCT POSITIONING RECOMMENDATION
================================================================================

Position: "The verifiable financial operating system for FP&A - an open-source financial
model that computes, and an optional AI layer that explains. Every claim traceable to a
cell, every run reproducible on your own machine, no seat fees."

Why this position wins (infer)
 - It occupies an intersection nobody has claimed: open source + managerial finance +
   agentic + local-first + deterministic, with the verification promise enforced by the
   kernel rather than by a vendor's audit console [2][5][13][19].
 - It attacks the two axes buyers feel most: price ($20K-$2.5M+ enterprise quotes [20]) and
   data sovereignty ("all AI processing happens securely inside the Anaplan Cloud" [2]).
 - It is demoable in minutes for recruiters: clone, seed, run, show a variance explanation
   with a cited cell, show the same answer with the LLM disabled.

Message pillars, in order
 1. Deterministic by construction - the model never lets the LLM do arithmetic.
 2. Verifiable - every AI statement links to cells and is recomputed; a claim ledger ships
    with the report.
 3. Local-first and free - your data never leaves the machine; BYOK or Ollama; zero seat
    cost; no mandatory infrastructure for the maintainer.
 4. Open and interoperable - MCP in and out, Excel/CSV/beancount interchange, Apache-2.0.

Beachhead: FP&A analysts and controllers at 20-500 employee companies, plus fractional CFOs
and finance teams that currently work in Excel plus a spreadsheet-based close tool. Avoid
the enterprise EPM battle entirely.

Sequencing
 - MVP as in section 5: one entity, one currency, monthly actuals plus annual budget,
   variance with commentary, 13-week cash, SaaS metrics, MCP read surface, demo kit.
 - Next: scenario planning, Excel round-trip, multi-entity consolidation, connectors
   delivered over MCP, an optional hosted tier for convenience (never required).
 - Later: collaboration, budget workflow, statutory packs, agent ecosystem.

Commercial model
 - Apache-2.0 core. Revenue from an optional hosted convenience tier, enterprise support
   and SLA, and later an audited or certified commercial distribution. Sponsorship and a
   public-good foundation angle fit the "no mandatory recurring cost" constraint. No
   per-seat pricing, which is the differentiation against Ramp and Brex-style economics
   [7][9].

Naming decision required before public launch (section 8): "FINAGENTOS" is free as a US
wordmark and on the package registries, but finagentos.com is taken and operated by a
Latvian product in an adjacent space, "FinAgent OS" is an existing OSS brand, and
"FINANCEOS" is Datarails' registered trademark. Either formal clearance succeeds and we
secure .org/.dev/.ai, or we rename. Do not defer this past the first public demo.

Sources:
[1] https://www.anaplan.com/news/anaplan-introduces-new-suite-role-based-ai-agents
[2] https://www.anaplan.com/platform/anaplan-comodeler
[3] https://www.pigment.com/ai-info-about-pigment
[4] https://planful.com/ai
[5] https://blacklinesystemsinc.gcs-web.com/news-releases/news-release-details/blackline-advances-future-finance-groundbreaking-agentic
[6] https://www.numeric.io/pricing
[7] https://ramp.com/pricing
[8] https://ramp.com/intelligence
[9] https://www.brex.com/pricing
[10] https://www.floqast.com/pricing
[11] https://www.floqast.com/close-ai
[12] https://www.datarails.com/pricing
[13] https://www.drivetrain.ai
[14] https://www.getbasis.ai
[15] https://github.com/OpenBB-finance/OpenBB
[16] https://github.com/TauricResearch/TradingAgents
[17] https://github.com/virattt/ai-hedge-fund
[18] https://github.com/AI4Finance-Foundation/FinGPT
[19] https://github.com/shimentosh/financeos
[20] https://www.cfoshortlist.com/reports/fpa-software-pricing-benchmarks
[21] https://openbb.co
[22] https://tmsearch.uspto.gov/search/search-results
[23] https://rdap.org/domain/finagentos.com
[24] https://finagentos.com
