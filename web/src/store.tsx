import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { api, ApiError } from "./api";
import type { ProviderInfo, WorkspaceSummary } from "./types";

interface AppContextValue {
  loading: boolean;
  error: string | null;
  workspaces: WorkspaceSummary[];
  workspace: WorkspaceSummary | null;
  workspaceId: string | null;
  snapshotId: string | null;
  period: string | null;
  providers: ProviderInfo[];
  theme: "dark" | "light";
  clearError: () => void;
  setError: (message: string | null) => void;
  refresh: () => Promise<void>;
  selectWorkspace: (id: string) => Promise<void>;
  selectSnapshot: (id: string) => void;
  selectPeriod: (period: string) => void;
  initializeDemo: (id?: string) => Promise<void>;
  toggleTheme: () => void;
}

const AppContext = createContext<AppContextValue | null>(null);

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return `${error.message} (${error.code})`;
  if (error instanceof Error) return error.message;
  return "an unexpected error occurred";
}

function choosePeriod(workspace: WorkspaceSummary | null): string | null {
  if (!workspace) return null;
  const latest = workspace.snapshots[workspace.snapshots.length - 1];
  if (latest && latest.periods.length > 0) return latest.periods[0] ?? null;
  return workspace.periods[workspace.periods.length - 1] ?? null;
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [workspaces, setWorkspaces] = useState<WorkspaceSummary[]>([]);
  const [workspace, setWorkspace] = useState<WorkspaceSummary | null>(null);
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [snapshotId, setSnapshotId] = useState<string | null>(null);
  const [period, setPeriod] = useState<string | null>(null);
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    const stored = window.localStorage.getItem("faos-theme");
    return stored === "light" ? "light" : "dark";
  });

  useEffect(() => {
    document.documentElement.classList.toggle("light", theme === "light");
    document.documentElement.classList.toggle("dark", theme === "dark");
    window.localStorage.setItem("faos-theme", theme);
  }, [theme]);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const [list, providerBody] = await Promise.all([api.workspaces(), api.providers()]);
      setProviders(providerBody.providers);
      setWorkspaces(list.workspaces.filter((row) => row.status !== "unreadable"));
      const current = list.workspaces.find((row) => row.workspace_id === workspace?.workspace_id);
      const chosen = current ?? list.workspaces[0] ?? null;
      if (chosen) {
        const detail = await api.workspace(chosen.workspace_id);
        setWorkspace(detail.workspace);
        const latest = detail.workspace.snapshots[detail.workspace.snapshots.length - 1];
        setSnapshotId((existing) =>
          existing && detail.workspace.snapshots.some((row) => row.snapshot_id === existing)
            ? existing
            : (latest?.snapshot_id ?? null),
        );
        setPeriod((existing) =>
          existing ?? choosePeriod(detail.workspace),
        );
      } else {
        setWorkspace(null);
        setSnapshotId(null);
        setPeriod(null);
      }
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [workspace?.workspace_id]);

  useEffect(() => {
    void refresh();
    // Intentionally run once; refresh keeps the current selection.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selectWorkspace = useCallback(async (id: string) => {
    setLoading(true);
    try {
      const detail = await api.workspace(id);
      setWorkspace(detail.workspace);
      const latest = detail.workspace.snapshots[detail.workspace.snapshots.length - 1];
      setSnapshotId(latest?.snapshot_id ?? null);
      setPeriod(choosePeriod(detail.workspace));
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  const initializeDemo = useCallback(
    async (id = "northwind-demo") => {
      setLoading(true);
      try {
        await api.initializeDemo(id);
        await refresh();
      } catch (err) {
        setError(errorMessage(err));
        setLoading(false);
      }
    },
    [refresh],
  );

  const value = useMemo<AppContextValue>(
    () => ({
      loading,
      error,
      workspaces,
      workspace,
      workspaceId: workspace?.workspace_id ?? null,
      snapshotId,
      period,
      providers,
      theme,
      clearError: () => setError(null),
      setError,
      refresh,
      selectWorkspace,
      selectSnapshot: setSnapshotId,
      selectPeriod: setPeriod,
      initializeDemo,
      toggleTheme: () => setTheme((current) => (current === "dark" ? "light" : "dark")),
    }),
    [loading, error, workspaces, workspace, snapshotId, period, providers, theme, refresh, selectWorkspace, initializeDemo],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppContextValue {
  const context = useContext(AppContext);
  if (!context) throw new Error("useApp must be used inside AppProvider");
  return context;
}
