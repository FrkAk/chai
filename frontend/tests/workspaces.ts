import { rmSync } from "node:fs";
import { test as base } from "./fixtures";
import { startServer, type Server } from "./server";
import { seedWorkspace, type Workspace } from "./snapshot";

// The tests of the pictures: they show the demo or a first run, not the workspace of
// the browser tests.

/** A seeded workspace served by this worker. */
type Served = { server: Server; session: string; directory: string };

// Each worker starts a workspace's server the first time a test asks for it.
// The tests' own server (fixtures.ts) is never started: the base URL and the
// reset before each test are the chosen workspace's.
export const test = base.extend<
  { workspace: Workspace; session: string },
  { served: (kind: Workspace) => Promise<Served> }
>({
  workspace: ["demo", { option: true }],
  served: [
    async ({}, use) => {
      const running = new Map<Workspace, Promise<Served>>();
      await use((kind) => {
        if (!running.has(kind))
          running.set(
            kind,
            (async () => {
              const seeded = seedWorkspace(kind);
              const server = await startServer({ snapshot: seeded.snapshot });
              return { ...seeded, server };
            })(),
          );
        return running.get(kind)!;
      });
      for (const served of running.values()) {
        const { server, directory } = await served;
        await server.stop();
        rmSync(directory, { recursive: true, force: true });
      }
    },
    { scope: "worker", timeout: 300_000 },
  ],
  baseURL: async ({ workspace, served }, use) =>
    use((await served(workspace)).server.url),
  session: async ({ workspace, served }, use) =>
    use((await served(workspace)).session),
  seededWorkspace: [
    async ({ workspace, served }, use) => {
      const { server } = await served(workspace);
      const response = await fetch(server.url + "/__e2e__/reset", {
        method: "POST",
      });
      if (response.status !== 204)
        throw Error(`The workspace was not reset (${response.status}).`);
      await use();
    },
    { auto: true, timeout: 200_000 },
  ],
});
