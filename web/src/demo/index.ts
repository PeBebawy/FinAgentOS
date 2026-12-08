/**
 * Static public-demo bootstrap.
 *
 * The build flag `VITE_FAOS_DEMO=1` selects demo mode. In that mode the whole
 * application runs from one precomputed fixture document loaded from the same
 * static host: no API server, no credential and no model endpoint is involved.
 */
import { setTransport } from "../api";
import type { DemoFixture } from "./fixture";
import { createStaticTransport } from "./staticTransport";

/** True when the bundle was built as the static public demonstration. */
export const DEMO_MODE = import.meta.env.VITE_FAOS_DEMO === "1";

/** Vite base path, always with a trailing slash (supports a repository subpath). */
export const ASSET_BASE = import.meta.env.BASE_URL;

let cached: Promise<DemoFixture> | null = null;

async function fetchFixture(): Promise<DemoFixture> {
  const response = await fetch(`${ASSET_BASE}data/demo-fixture.json`, { credentials: "omit" });
  if (!response.ok) {
    throw new Error(
      `the precomputed demo fixture is missing (${response.status}); run "finagentos public-demo"`,
    );
  }
  return (await response.json()) as DemoFixture;
}

/** Load the fixture once and reuse it for every page. */
export function loadFixture(): Promise<DemoFixture> {
  if (!cached) cached = fetchFixture();
  return cached;
}

/** Install the static transport. Called once, before the application renders. */
export function installDemoTransport(): void {
  setTransport(createStaticTransport({ load: loadFixture, assetBase: ASSET_BASE }));
}

/** The small, honest summary the landing page shows about the fixture. */
export interface DemoLandingSummary {
  company: string;
  currency: string;
  periods: string[];
  snapshot: string;
  digest: string;
  scenarios: number;
  limitations: string[];
}
