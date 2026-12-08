import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "./api";
import { ErrorBanner } from "./components/ui";
import { periodLabel } from "./format";
import { useApp } from "./store";
import { DEMO_MODE } from "./demo";
import { DemoLanding } from "./demo/DemoLanding";
import OverviewPage from "./pages/Overview";
import StatementsPage from "./pages/Statements";
import VariancePage from "./pages/Variance";
import DriversPage from "./pages/Drivers";
import EvidencePage from "./pages/Evidence";
import DataImportsPage from "./pages/DataImports";
import ReportsPage from "./pages/Reports";
import AssistantPage from "./pages/Assistant";
import VerificationPage from "./pages/Verification";
import AuditPage from "./pages/Audit";
import AdvancedPage from "./pages/Advanced";
import SettingsPage from "./pages/Settings";

type RouteKey =
  | "overview"
  | "statements"
  | "variance"
  | "drivers"
  | "evidence"
  | "data"
  | "reports"
  | "assistant"
  | "verification"
  | "audit"
  | "advanced"
  | "settings";

type Group = "Analytics" | "Intelligence" | "Management";

const ROUTES: { key: RouteKey; label: string; group: Group; element: () => React.ReactElement }[] = [
  { key: "overview", label: "Overview", group: "Analytics", element: () => <OverviewPage /> },
  { key: "statements", label: "Financial statements", group: "Analytics", element: () => <StatementsPage /> },
  { key: "variance", label: "Budget variance", group: "Analytics", element: () => <VariancePage /> },
  { key: "drivers", label: "Cost drivers", group: "Analytics", element: () => <DriversPage /> },
  { key: "assistant", label: "AI assistant", group: "Intelligence", element: () => <AssistantPage /> },
  { key: "verification", label: "Verification centre", group: "Intelligence", element: () => <VerificationPage /> },
  { key: "evidence", label: "Source evidence", group: "Intelligence", element: () => <EvidencePage /> },
  { key: "advanced", label: "Multi-period & controls", group: "Analytics", element: () => <AdvancedPage /> },
  { key: "audit", label: "Audit trail", group: "Intelligence", element: () => <AuditPage /> },
  { key: "data", label: "Data and imports", group: "Management", element: () => <DataImportsPage /> },
  { key: "reports", label: "Reports", group: "Management", element: () => <ReportsPage /> },
  { key: "settings", label: "Settings", group: "Management", element: () => <SettingsPage /> },
];

const GROUP_ORDER: Group[] = ["Analytics", "Intelligence", "Management"];

function currentRoute(): RouteKey {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const found = ROUTES.find((route) => route.key === raw);
  return found?.key ?? "overview";
}

export default function App() {
  const {
    loading,
    workspaces,
    workspace,
    workspaceId,
    snapshotId,
    period,
    theme,
    providers,
    selectWorkspace,
    selectSnapshot,
    selectPeriod,
    toggleTheme,
  } = useApp();
  const [route, setRoute] = useState<RouteKey>(currentRoute);
  const [entered, setEntered] = useState(
    () => window.location.hash.replace(/^#\/?/, "") !== "",
  );
  const [creating, setCreating] = useState(false);
  const [collapsed, setCollapsed] = useState(() => window.localStorage.getItem("faos-nav") === "collapsed");
  const [mobileNav, setMobileNav] = useState(false);
  const [showContext, setShowContext] = useState(false);
  const [health, setHealth] = useState<string>("checking");

  useEffect(() => {
    const handler = () => {
      setRoute(currentRoute());
      if (window.location.hash.replace(/^#\/?/, "") !== "") setEntered(true);
    };
    window.addEventListener("hashchange", handler);
    return () => window.removeEventListener("hashchange", handler);
  }, []);

  useEffect(() => {
    window.localStorage.setItem("faos-nav", collapsed ? "collapsed" : "expanded");
  }, [collapsed]);

  useEffect(() => {
    if (DEMO_MODE) {
      setHealth("static demo · precomputed");
      return;
    }
    api
      .health()
      .then((body) => setHealth(body.status === "ok" ? "local · loopback" : `local · ${body.status}`))
      .catch((err: unknown) => {
        setHealth(err instanceof ApiError ? `unavailable (${err.code})` : "unavailable");
      });
  }, []);

  const navigate = (key: RouteKey) => {
    window.location.hash = `#/${key}`;
    setRoute(key);
    setMobileNav(false);
  };

  const groups = useMemo(() => {
    return GROUP_ORDER.map((group) => ({
      group,
      items: ROUTES.filter((routeItem) => routeItem.group === group),
    }));
  }, []);

  if (DEMO_MODE && !entered) {
    return (
      <DemoLanding
        onEnter={() => {
          setEntered(true);
          navigate("overview");
        }}
      />
    );
  }

  if (loading && workspaces.length === 0) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-navy-950 text-sm text-slate-400">
        Opening the local FinAgentOS workspace…
      </div>
    );
  }

  if (workspaces.length === 0) {
    return <Onboarding creating={creating} setCreating={setCreating} />;
  }

  const snapshot = workspace?.snapshots.find((row) => row.snapshot_id === snapshotId);
  const periods = snapshot?.periods.length ? snapshot.periods : workspace?.periods ?? [];
  const Page = ROUTES.find((item) => item.key === route)?.element ?? (() => <OverviewPage />);
  const scripted = providers.find((row) => row.id === "scripted");
  const liveProviders = providers.filter(
    (row) => row.id !== "scripted" && row.id !== "live_configuration" && row.configured,
  );
  const providerSummary = liveProviders.length
    ? `live model configured (${liveProviders.map((row) => row.label).join(", ")})`
    : "no live model configured";
  const isDemo = (workspaceId ?? "").includes("demo") || (workspace?.name ?? "").toLowerCase().includes("northwind");

  return (
    <div className="min-h-screen bg-navy-950 text-slate-100">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded focus:bg-emerald-500 focus:px-3 focus:py-2 focus:text-sm focus:text-emerald-950"
      >
        Skip to main content
      </a>

      <header className="sticky top-0 z-30 border-b border-white/10 bg-navy-950/95 backdrop-blur">
        <div className="flex items-center gap-3 px-3 py-2">
          <button
            type="button"
            className="rounded border border-white/15 px-2 py-1 text-sm text-slate-300 hover:bg-white/5 lg:hidden"
            aria-label="Open navigation"
            aria-expanded={mobileNav}
            onClick={() => setMobileNav((value) => !value)}
          >
            ☰
          </button>
          <button
            type="button"
            className="hidden rounded border border-white/15 px-2 py-1 text-xs text-slate-400 hover:bg-white/5 lg:block"
            aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}
            aria-expanded={!collapsed}
            onClick={() => setCollapsed((value) => !value)}
          >
            {collapsed ? "»" : "«"}
          </button>

          <a href="#/overview" className="flex items-center gap-2" aria-label="FinAgentOS overview">
            <span className="grid h-7 w-7 place-items-center rounded bg-emerald-500 text-sm font-bold text-emerald-950">
              F
            </span>
            <span className="hidden sm:block">
              <span className="block text-sm font-semibold leading-tight">FinAgentOS</span>
              <span className="block text-[10px] uppercase tracking-wide text-slate-500">
                Deterministic finance
              </span>
            </span>
          </a>

          <div className="ml-auto flex flex-wrap items-center justify-end gap-1.5 text-xs">
            <label className="flex items-center gap-1 text-slate-500">
              <span className="hidden md:inline">Workspace</span>
              <select
                className="max-w-[10rem]"
                value={workspaceId ?? ""}
                onChange={(event) => void selectWorkspace(event.target.value)}
                aria-label="Workspace"
              >
                {workspaces.map((row) => (
                  <option key={row.workspace_id} value={row.workspace_id}>
                    {row.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-1 text-slate-500">
              <span className="hidden md:inline">Period</span>
              <select
                value={period ?? ""}
                onChange={(event) => selectPeriod(event.target.value)}
                aria-label="Financial period"
              >
                {periods.map((value) => (
                  <option key={value} value={value}>
                    {periodLabel(value)}
                  </option>
                ))}
              </select>
            </label>
            <span className="hidden rounded border border-white/15 px-1.5 py-1 text-[11px] text-slate-300 sm:inline">
              {workspace?.currency}
            </span>
            <span
              className={`hidden rounded border px-1.5 py-1 text-[11px] md:inline ${
                isDemo
                  ? "border-sky-400/40 bg-sky-400/10 text-sky-300"
                  : "border-emerald-400/40 bg-emerald-400/10 text-emerald-300"
              }`}
            >
              {DEMO_MODE ? "public demo · precomputed" : isDemo ? "synthetic demo" : "local workspace"}
            </span>
            <button
              type="button"
              className="rounded border border-white/15 px-2 py-1 text-[11px] text-slate-300 hover:bg-white/5"
              aria-expanded={showContext}
              aria-controls="context-panel"
              onClick={() => setShowContext((value) => !value)}
            >
              Context
            </button>
            <button
              type="button"
              className="rounded border border-white/15 px-2 py-1 text-[11px] text-slate-300 hover:bg-white/5"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
              title={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            >
              {theme === "dark" ? "☀" : "☾"}
            </button>
          </div>
        </div>

        {showContext ? (
          <div
            id="context-panel"
            className="border-t border-white/10 bg-navy-900/80 px-3 py-2 text-xs"
            role="region"
            aria-label="Workspace context"
          >
            <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-2 lg:grid-cols-4">
              <div className="flex gap-2">
                <dt className="text-slate-500">Snapshot</dt>
                <dd className="break-all font-mono text-slate-300">{snapshotId ?? "—"}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-slate-500">State digest</dt>
                <dd className="break-all font-mono text-slate-300">
                  {snapshot?.state_digest ? `${snapshot.state_digest.slice(0, 24)}…` : "—"}
                </dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-slate-500">Datasets</dt>
                <dd className="text-slate-300">
                  {(workspace?.datasets ?? []).map((row) => `${row.kind} (${row.rows} rows)`).join(", ") || "—"}
                </dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-slate-500">Model version</dt>
                <dd className="text-slate-300">{workspace?.model_version ?? "—"}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-slate-500">Application</dt>
                <dd className="text-slate-300">{health}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-slate-500">Provider</dt>
                <dd className="text-slate-300">
                  {providerSummary}
                  {scripted ? " · scripted demonstration available" : ""}
                </dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-slate-500">Egress</dt>
                <dd className="text-slate-300">none configured — offline operation</dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-slate-500">Snapshot select</dt>
                <dd>
                  <select
                    className="w-full"
                    value={snapshotId ?? ""}
                    onChange={(event) => {
                      selectSnapshot(event.target.value);
                      const chosen = workspace?.snapshots.find((row) => row.snapshot_id === event.target.value);
                      if (chosen?.periods[0]) selectPeriod(chosen.periods[0]);
                    }}
                    aria-label="Snapshot"
                  >
                    {workspace?.snapshots.map((row) => (
                      <option key={row.snapshot_id} value={row.snapshot_id}>
                        {row.snapshot_id}
                      </option>
                    ))}
                  </select>
                </dd>
              </div>
            </dl>
          </div>
        ) : null}
      </header>

      <div className="flex">
        <nav
          aria-label="Primary"
          className={`${
            collapsed ? "lg:w-14" : "lg:w-56"
          } hidden shrink-0 border-r border-white/10 lg:block`}
        >
          <div className="sticky top-14 max-h-[calc(100vh-3.5rem)] space-y-3 overflow-y-auto px-2 py-3">
            {groups.map(({ group, items }) => (
              <div key={group}>
                {collapsed ? (
                  <div className="mx-auto mb-1 h-px w-6 bg-white/10" aria-hidden="true" />
                ) : (
                  <p className="label px-2 pb-1">{group}</p>
                )}
                <ul className="space-y-0.5">
                  {items.map((item) => (
                    <li key={item.key}>
                      <button
                        type="button"
                        onClick={() => navigate(item.key)}
                        aria-current={route === item.key ? "page" : undefined}
                        title={collapsed ? item.label : undefined}
                        className={`w-full rounded px-2 py-1.5 text-left text-sm leading-tight ${
                          route === item.key
                            ? "bg-emerald-500/15 font-medium text-emerald-200"
                            : "text-slate-400 hover:bg-white/5 hover:text-slate-200"
                        }`}
                      >
                        {collapsed ? <span className="block text-center">{item.label.charAt(0)}</span> : item.label}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </nav>

        {mobileNav ? (
          <div className="fixed inset-0 z-40 lg:hidden">
            <button
              type="button"
              className="absolute inset-0 bg-black/60"
              aria-label="Close navigation"
              onClick={() => setMobileNav(false)}
            />
            <div className="absolute inset-y-0 left-0 w-64 overflow-y-auto border-r border-white/10 bg-navy-900 p-3">
              <p className="label mb-2">Navigation</p>
              {groups.map(({ group, items }) => (
                <div key={group} className="mb-3">
                  <p className="label px-1 pb-1">{group}</p>
                  <ul className="space-y-0.5">
                    {items.map((item) => (
                      <li key={item.key}>
                        <button
                          type="button"
                          onClick={() => navigate(item.key)}
                          aria-current={route === item.key ? "page" : undefined}
                          className={`w-full rounded px-2 py-1.5 text-left text-sm ${
                            route === item.key
                              ? "bg-emerald-500/15 font-medium text-emerald-200"
                              : "text-slate-300 hover:bg-white/5"
                          }`}
                        >
                          {item.label}
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </div>
        ) : null}

        <main id="main-content" className="min-w-0 flex-1 space-y-3 px-3 py-3 sm:px-4">
          <ErrorBanner />
          <Page />
        </main>
      </div>
    </div>
  );
}

function Onboarding({ creating, setCreating }: { creating: boolean; setCreating: (value: boolean) => void }) {
  const { initializeDemo, refresh, setError } = useApp();
  const [busy, setBusy] = useState(false);

  const initialise = async () => {
    setBusy(true);
    try {
      await initializeDemo("northwind-demo");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl px-4 py-16">
      <p className="label">FinAgentOS v0.2</p>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight text-slate-50">
        A deterministic financial workspace
      </h1>
      <p className="mt-2 max-w-2xl text-sm text-slate-400">
        The kernel computes every financial value. The independent verifier decides every numeric
        claim. Start with the synthetic Northwind Analytics demonstration, or create an empty
        workspace and import your own CSV/XLSX sources.
      </p>
      <ErrorBanner />
      <div className="mt-8 grid gap-4 md:grid-cols-2">
        <div className="card p-5">
          <h2 className="text-sm font-semibold text-slate-100">Initialize the demo</h2>
          <p className="mt-1 text-sm text-slate-400">
            Creates Northwind Analytics (fictional), imports actual and budget datasets, computes
            November 2026, records verified claims and generates reports. No AI account is needed.
          </p>
          <button
            type="button"
            className="mt-4 rounded bg-emerald-500 px-4 py-2 text-sm font-medium text-emerald-950 hover:bg-emerald-400 disabled:opacity-50"
            disabled={busy}
            onClick={() => void initialise()}
          >
            {busy ? "Initialising…" : "Initialize Northwind demo"}
          </button>
        </div>
        <div className="card p-5">
          <h2 className="text-sm font-semibold text-slate-100">Create an empty workspace</h2>
          <p className="mt-1 text-sm text-slate-400">
            Provide a chart of accounts, then import datasets. The workspace is created under the
            server-managed root; no filesystem path is accepted from the browser.
          </p>
          <button
            type="button"
            className="mt-4 rounded border border-white/20 px-4 py-2 text-sm text-slate-200 hover:bg-white/5"
            onClick={() => setCreating(!creating)}
          >
            {creating ? "Hide form" : "Open creation form"}
          </button>
        </div>
      </div>
      {creating ? <CreateWorkspace onDone={() => void refresh()} onError={setError} /> : null}
    </div>
  );
}

const TEMPLATE_ACCOUNTS = JSON.stringify(
  [
    { id: "acc_rev", code: "REV-001", name: "Revenue", type: "revenue", ordinal: 10 },
    { id: "acc_cogs", code: "COGS-001", name: "Cost of sales", type: "cogs", ordinal: 20 },
    { id: "acc_opex", code: "OPX-001", name: "Operating expenses", type: "opex", category: "people", ordinal: 30 },
    { id: "acc_gp", code: "GP-001", name: "Gross profit", type: "gross_profit", derived: true, ordinal: 90 },
  ],
  null,
  2,
);

function CreateWorkspace({ onDone, onError }: { onDone: () => void; onError: (message: string) => void }) {
  const [workspaceId, setWorkspaceId] = useState("my-workspace");
  const [name, setName] = useState("My finance workspace");
  const [currency, setCurrency] = useState("EUR");
  const [modelVersion, setModelVersion] = useState("0.6.0");
  const [periods, setPeriods] = useState("2026-01,2026-02,2026-03");
  const [accounts, setAccounts] = useState(TEMPLATE_ACCOUNTS);
  const [busy, setBusy] = useState(false);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      await api.createWorkspace({
        workspace_id: workspaceId,
        name,
        currency,
        fiscal_year_start_month: 1,
        model_version: modelVersion,
        periods: periods.split(",").map((item) => item.trim()).filter(Boolean),
        accounts: JSON.parse(accounts) as unknown[],
      });
      onDone();
    } catch (err) {
      onError(err instanceof ApiError ? `${err.message} (${err.code})` : "the workspace could not be created");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card mt-4 space-y-3 p-5" onSubmit={submit}>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="text-xs text-slate-400">
          Workspace id
          <input className="mt-1 w-full" value={workspaceId} onChange={(event) => setWorkspaceId(event.target.value)} />
        </label>
        <label className="text-xs text-slate-400">
          Display name
          <input className="mt-1 w-full" value={name} onChange={(event) => setName(event.target.value)} />
        </label>
        <label className="text-xs text-slate-400">
          Currency (ISO 4217)
          <input className="mt-1 w-full" value={currency} onChange={(event) => setCurrency(event.target.value.toUpperCase())} />
        </label>
        <label className="text-xs text-slate-400">
          Model version
          <input className="mt-1 w-full" value={modelVersion} onChange={(event) => setModelVersion(event.target.value)} />
        </label>
      </div>
      <label className="block text-xs text-slate-400">
        Periods (comma-separated YYYY-MM)
        <input className="mt-1 w-full" value={periods} onChange={(event) => setPeriods(event.target.value)} />
      </label>
      <label className="block text-xs text-slate-400">
        Chart of accounts (JSON)
        <textarea className="mt-1 h-48 w-full font-mono text-xs" value={accounts} onChange={(event) => setAccounts(event.target.value)} />
      </label>
      <button
        type="submit"
        disabled={busy}
        className="rounded bg-sky-500 px-4 py-2 text-sm font-medium text-sky-950 hover:bg-sky-400 disabled:opacity-50"
      >
        {busy ? "Creating…" : "Create workspace"}
      </button>
    </form>
  );
}
