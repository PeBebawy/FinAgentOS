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
  // The demo configuration must work from a clean checkout, without an
  // ignored .env.demo file or a developer's shell environment.
  define: {
    "import.meta.env.VITE_FAOS_DEMO": JSON.stringify("1"),
  },
  build: {
    outDir: "../demo_site/dist",
    // Generated fixture data lives under demo_site/dist/data and is produced by
    // `finagentos public-demo`, not by Vite.  An emptying rebuild would delete
    // it and leave a bundle that renders an empty demo.  Keep the directory and
    // let the deterministic build script (scripts/build_demo.py) remove stale
    // output first when a fully clean build is required.
    emptyOutDir: false,
    sourcemap: false,
    target: "es2022",
  },
});
