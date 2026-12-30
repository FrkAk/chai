import { defineConfig } from "@playwright/test";
import { CAPTURE_CHANNEL } from "./scripts/capture.mjs";
import type { Options, WorkerOptions } from "./tests/fixtures";

// The global setup seeds one synthetic workspace; every worker serves its own
// copy and restores it before each test (tests/server.ts, tests/fixtures.ts),
// so tests run in parallel and in any order.
const CI = !!process.env.CI;
const PERFORMANCE = "performance.spec.ts";
const SCREENSHOTS = /(screenshots|pictures)\.spec\.ts$/;
// Start the browser with a Chromium-only option; WebKit refuses to start.
const CHROMIUM_ONLY = /(address|install)\.spec\.ts$/;
// PDF previews and installability checks need full Chromium, not the headless shell.
const chromium = { browserName: "chromium", channel: "chromium" } as const;
const desktop = { width: 1440, height: 1000 };
const mobile = { width: 390, height: 844 };
// The captures show the application's PDFs, so they run in a browser with a
// PDF viewer and fail without one (scripts/capture.mjs).
const capture = {
  browserName: "chromium" as const,
  channel: CAPTURE_CHANNEL,
  pdfViewer: true,
};

export default defineConfig<Options, WorkerOptions>({
  testDir: "./tests",
  testMatch: "*.spec.ts",
  fullyParallel: true,
  workers: CI ? 2 : undefined,
  // CI retries once to diagnose a failure and still fails the run if the retry passes.
  retries: CI ? 1 : 0,
  failOnFlakyTests: CI,
  timeout: 30000,
  reporter: "list",
  globalSetup: "./tests/server.ts",
  globalTeardown: "./tests/teardown.ts",
  use: { trace: "retain-on-failure" },
  projects: [
    {
      name: "chromium",
      testIgnore: [PERFORMANCE, SCREENSHOTS],
      use: { ...chromium, viewport: desktop },
    },
    {
      name: "chromium-mobile",
      testIgnore: [PERFORMANCE, SCREENSHOTS],
      use: { ...chromium, viewport: mobile },
    },
    {
      name: "webkit",
      testIgnore: [PERFORMANCE, SCREENSHOTS, CHROMIUM_ONLY],
      use: { browserName: "webkit", viewport: desktop },
    },
    {
      name: "webkit-mobile",
      testIgnore: [PERFORMANCE, SCREENSHOTS, CHROMIUM_ONLY],
      use: { browserName: "webkit", viewport: mobile },
    },
    // The performance budget starts its own large workspace (25,000 jobs).
    {
      name: "chromium-performance",
      testMatch: PERFORMANCE,
      timeout: 300000,
      use: { browserName: "chromium", viewport: desktop },
    },
    // Images of every screen for visual review and the README's pictures
    // (`npm run screenshots`);
    // each screen adds the owner cookie itself unless it shows sign-in.
    {
      name: "screenshots",
      testMatch: SCREENSHOTS,
      use: { ...capture, signedIn: false },
    },
  ],
});
