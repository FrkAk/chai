import { spawnSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

export type Workspace = "demo" | "empty";
const ROOT = resolve(import.meta.dirname, "../..");

/** Seed a workspace into a new snapshot; its owner session cookie. */
export function seedWorkspace(kind: Workspace) {
  const directory = mkdtempSync(join(tmpdir(), "chai-shots-"));
  const snapshot = join(directory, "snapshot.sqlite");
  const seeded = spawnSync(
    "uv",
    [
      "run",
      "--project",
      ROOT,
      "python",
      join(ROOT, "backend/tests/dashboard_server.py"),
      "--seed",
      snapshot,
      `--${kind}`,
    ],
    { encoding: "utf8", timeout: 120_000 },
  );
  const line = seeded.stdout?.match(/^\{.*\}$/m)?.[0];
  if (!line)
    throw Error(`The ${kind} workspace was not seeded.\n${seeded.stderr}`);
  return { directory, snapshot, session: JSON.parse(line).session as string };
}

/** The owner session as cookies for the browser. */
export const sessionCookies = (session: string) => {
  const [name, ...value] = session.split("=");
  return [
    {
      name,
      value: value.join("="),
      domain: "127.0.0.1",
      path: "/",
      httpOnly: true,
      sameSite: "Strict" as const,
    },
  ];
};
