import { useApp } from "../store";
import { Card, PageHeader, Pill, SectionTitle } from "../components/ui";

export default function SettingsPage() {
  const { providers, theme, toggleTheme, workspace } = useApp();

  return (
    <div className="space-y-4">
      <PageHeader
        title="Settings and model configuration"
        description="Provider status is read-only. Credentials are never exposed; no endpoint may be edited from the browser."
        actions={
          <button type="button" className="rounded border border-white/15 px-3 py-1.5 text-xs" onClick={toggleTheme}>
            Switch to {theme === "dark" ? "light" : "dark"} mode
          </button>
        }
      />

      <Card>
        <SectionTitle title="Providers" hint="The default posture is offline and deterministic." />
        <div className="overflow-x-auto">
          <table className="financial">
            <thead>
              <tr>
                <th>Provider</th>
                <th>Mode</th>
                <th>Configured</th>
                <th>Egress</th>
                <th>Live compatibility</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {providers.map((row) => (
                <tr key={row.id}>
                  <td className="text-slate-200">{row.label}</td>
                  <td className="text-xs">{row.mode.replace(/_/g, " ")}</td>
                  <td>
                    <Pill
                      value={row.configured ? "configured" : "not configured"}
                      tone={
                        row.configured
                          ? "border-emerald-400/40 bg-emerald-400/10 text-emerald-300"
                          : "border-slate-400/40 bg-slate-400/10 text-slate-300"
                      }
                    />
                  </td>
                  <td className="text-xs">{row.requires_egress ? "external (disabled)" : "loopback / none"}</td>
                  <td className="text-xs">{row.live_compatibility_tested ? "tested" : "not tested"}</td>
                  <td className="max-w-md text-xs text-slate-400">{row.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <SectionTitle title="Execution limits" hint="Documented bounds enforced by the runtime governor." />
          <dl className="space-y-1 text-sm">
            {[
              ["Tool calls per task", "20"],
              ["Model calls per task", "8"],
              ["Wall clock per task", "120 s"],
              ["Tokens per task", "32,000"],
              ["Per-tool payload", "256 KiB (registry limits are lower)"],
              ["Cumulative tool payload", "2 MiB"],
              ["Retries", "2"],
            ].map(([label, value]) => (
              <div key={label} className="flex justify-between border-b border-white/5 py-1 last:border-0">
                <dt className="text-slate-400">{label}</dt>
                <dd className="tabular text-slate-200">{value}</dd>
              </div>
            ))}
          </dl>
        </Card>
        <Card>
          <SectionTitle title="Local security posture" hint="Loopback only; explicit host and origin allowlists." />
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-300">
            <li>Server binds to <span className="font-mono">127.0.0.1</span> and rejects unexpected Host headers.</li>
            <li>State-changing requests require a per-process token header and an authorised Origin.</li>
            <li>CORS is not enabled; the browser uses the same-origin dev proxy or the served bundle.</li>
            <li>Workspaces are opaque ids mapped to server-managed directories; no browser path is accepted.</li>
            <li>Uploads are size-capped, extension-checked and stored inside the workspace.</li>
            <li>Live provider egress is disabled by default; the API returns a refusal without a network call.</li>
          </ul>
          {workspace ? (
            <p className="mt-3 text-xs text-slate-500">
              Selected workspace: {workspace.name} · {workspace.currency} · schema-managed by the kernel.
            </p>
          ) : null}
        </Card>
      </div>
    </div>
  );
}
