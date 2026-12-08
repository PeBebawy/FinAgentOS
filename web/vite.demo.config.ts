import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The config runs in Node; declare the one global we read so the file needs no
// @types/node dependency.
declare const process: { env: Record<string, string | undefined> };

/**
 * Static public-demo build (B13).
 *
 * The same React application, built with `VITE_FAOS_DEMO=1`, reading a
 * precomputed fixture instead of a local API. `FAOS_DEMO_BASE` sets the
 * deployment subpath (e.g. "/finagentos/") so the bundle works from a GitHub
 * Pages project URL; it defaults to "/" for a local static server.
 */
const base = process.env.FAOS_DEMO_BASE ?? "/";

export default defineConfig({
  plugins: [react()],
  base,
  build: {
    outDir: "../demo_site/dist",
    emptyOutDir: true,
    sourcemap: false,
    target: "es2022",
  },
});
