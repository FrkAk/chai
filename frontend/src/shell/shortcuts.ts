// The keys that work everywhere: `g` and a letter goes to a place, `n` adds a
// job, `/` and ⌘K search, `?` shows them all. Pure, so it is tested directly;
// Shell.tsx binds it. A page's own keys (j, k, s, d…) come first: a key that
// the page used (defaultPrevented) is not read here.
import type { RouteId } from "./routes";

export type ShellAction =
  | { kind: "go"; route: RouteId }
  | { kind: "add-job" }
  | { kind: "search" }
  | { kind: "help" };

/** `g` and a letter. */
export const GO: Record<string, RouteId> = {
  t: "street",
  a: "desk",
  j: "jobs",
  p: "profile",
};

/** How long `g` waits for its second key. */
export const CHORD_MS = 1200;

/**
 * What a key does after the previous one: an action, or `pending` while `g`
 * waits for its second key. Keys come without a modifier.
 */
export function readKey(
  key: string,
  pending: string | null,
): { action: ShellAction | null; pending: string | null } {
  if (pending === "g") {
    const route = GO[key.toLowerCase()];
    return { action: route ? { kind: "go", route } : null, pending: null };
  }
  switch (key) {
    case "g":
      return { action: null, pending: "g" };
    case "n":
      return { action: { kind: "add-job" }, pending: null };
    case "/":
      return { action: { kind: "search" }, pending: null };
    case "?":
      return { action: { kind: "help" }, pending: null };
    default:
      return { action: null, pending: null };
  }
}

/** Every key, as the sheet shows them. "Mod" is ⌘ on a Mac, else Ctrl. */
export const SHEET: { title: string; items: [string[], string][] }[] = [
  {
    title: "Anywhere",
    items: [
      [["Mod", "K"], "Search"],
      [["n"], "Add a job"],
      [["g", "t"], "Go to Street"],
      [["g", "a"], "Go to Desk"],
      [["g", "j"], "Go to Jobs"],
      [["g", "p"], "Go to Profile"],
      [["?"], "This list"],
    ],
  },
  {
    title: "In a list",
    items: [
      [["j"], "Next"],
      [["k"], "Previous"],
      [["Enter"], "Open"],
      [["x"], "Pick"],
      [["Shift", "j"], "Pick the next too"],
      [["Esc"], "Let go"],
      [["Mod", "Z"], "Undo"],
    ],
  },
  {
    title: "Jobs",
    items: [
      [["s"], "Circle it"],
      [["d"], "Put aside"],
      [["r"], "Take back"],
      [["e"], "Correct details"],
      [["o"], "Open the ad"],
      [["/"], "Find in the list"],
      [["Mod", "F"], "Find on the page"],
    ],
  },
];
