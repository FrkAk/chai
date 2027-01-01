import {
  capital,
  dayName,
  daysBetween,
  formatTime,
  nearDay,
} from "../../ui/format.ts";
import { atTime } from "../sources/waiting.ts";

// What the settings work out, as pure functions without React
// (tests/settings.test.mjs).

/** The pages of the settings, in their order. The first opens by itself. */
export const SECTIONS = [
  { id: "preparation", label: "AI" },
  { id: "data", label: "Your data" },
  { id: "account", label: "Password and look" },
  { id: "advanced", label: "Job sites and version" },
  { id: "agents", label: "Connections" },
] as const;
export type SectionId = (typeof SECTIONS)[number]["id"];

/** The page that an address names, or the first. */
export const sectionOf = (value: string | null) =>
  SECTIONS.find(({ id }) => id === value) ?? SECTIONS[0];

/** A past moment: "Today, 11:08", "Yesterday, 11:07", "1 December, 09:00". */
export function moment(value: string, inside = false, now = new Date()) {
  const day = nearDay(value, now);
  return `${inside ? day : capital(day)}, ${formatTime(value)}`;
}

/** Bytes as people read them: "912 KB", "1.4 MB", "136 GB". */
export function bytes(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return "—";
  const units = ["bytes", "KB", "MB", "GB", "TB"];
  let size = value;
  let unit = 0;
  while (size >= 1000 && unit < units.length - 1) {
    size /= 1000;
    unit += 1;
  }
  if (unit === 0) return `${Math.round(size)} bytes`;
  return `${size >= 10 ? Math.round(size) : size.toFixed(1)} ${units[unit]}`;
}

export type TokenKind = "agent" | "owner";

/** What a key may do, as it is chosen. */
export const ACCESS: Record<TokenKind, { label: string; hint: string }> = {
  agent: {
    label: "Help me",
    hint: "Choose this for a harness. An agent can replace your lines in “What I look for” and remove recorded replies.",
  },
  owner: {
    label: "Everything",
    hint: "Use this only for your own scripts, which get full access and can delete jobs for good. MCP refuses this key.",
  },
};

/** What a key may do and when it was used: "Help me. Made today, never used". */
export function keyWords(
  key: {
    kind: string;
    scope?: string | null;
    created_at: string;
    last_used_at?: string | null;
  },
  now = new Date(),
) {
  const may =
    key.scope === "matching"
      ? "Checks jobs only"
      : ACCESS[key.kind === "owner" ? "owner" : "agent"].label;
  const on = (value: string) => {
    const days = daysBetween(value, now);
    return days === 0
      ? "today"
      : days === 1
        ? "yesterday"
        : `on ${dayName(value, now)}`;
  };
  const used = key.last_used_at ? `used ${on(key.last_used_at)}` : "never used";
  return `${may}. Made ${on(key.created_at)}, ${used}`;
}

/** The agents with a ready connect snippet, and any MCP client (JSON). */
export const CLIENTS = [
  { id: "claude", label: "Claude Code" },
  { id: "codex", label: "Codex" },
  { id: "json", label: "JSON" },
] as const;
export type ClientId = (typeof CLIENTS)[number]["id"];

/** The address the CLI uses unless CHAI_URL says another. */
export const DEFAULT_ORIGIN = "http://127.0.0.1:24240";

/** Leave off the final slash before adding a path or comparing addresses. */
const trimmed = (origin: string) => origin.replace(/\/+$/, "");

/** Only the one-time sheet has a token. The default address needs no line. */
export function exportLines(origin: string, token?: string) {
  const address = trimmed(origin);
  const lines = [];
  if (token) lines.push(`export CHAI_TOKEN=${token}`);
  if (address !== DEFAULT_ORIGIN) lines.push(`export CHAI_URL=${address}`);
  return lines.join("\n");
}

/** How an agent adds chai: its MCP address and the token's variable. */
export function connectSnippet(client: ClientId, origin: string) {
  const endpoint = `${trimmed(origin)}/mcp/`;
  if (client === "codex")
    return `codex mcp add chai-mcp --url ${endpoint} \\\n  --bearer-token-env-var CHAI_TOKEN`;
  if (client === "json")
    return JSON.stringify(
      {
        mcpServers: {
          "chai-mcp": {
            type: "http",
            url: endpoint,
            headers: { Authorization: "Bearer ${CHAI_TOKEN}" },
          },
        },
      },
      null,
      2,
    );
  return `claude mcp add --transport http chai-mcp ${endpoint} \\\n  --header 'Authorization: Bearer \${CHAI_TOKEN}'`;
}

/** How to see that the program found chai. */
export const CLIENT_CHECK = {
  claude:
    "Run it in the folder where you work with chai. To check, run “claude mcp list”. It should show chai-mcp as connected.",
  codex: "To check, run “codex mcp list”. It should show chai-mcp.",
  json: "It worked if your harness shows chai-mcp as connected.",
} as const;

/** What to ask first, in this order, and what each one does. */
export const FIRST_SESSION = [
  {
    prompt: "Go through my new jobs",
    result: "It checks each one and says why it fits or not.",
  },
  {
    prompt: "Prepare the CV and letter for Carbon Ledger",
    result:
      "It writes both from your facts and puts them on your desk in chai.",
  },
  {
    prompt: "Undo what you did yesterday",
    result: "It takes back its own changes and says what it could not.",
  },
] as const;

/** The project's repository, where help is asked for. */
export const REPOSITORY = "https://github.com/FrkAk/chai";

/** Where a problem is reported. */
export const NEW_ISSUE = `${REPOSITORY}/issues/new/choose`;

/** Where to go with a problem, a question or a vulnerability. */
export const HELP_LINKS = [
  { label: "Report a problem", href: NEW_ISSUE },
  { label: "Ask a question", href: `${REPOSITORY}/issues` },
  { label: "Security", href: `${REPOSITORY}/security/policy` },
];

/** What the rules of a site mean for the person who uses chai there. */
export const RISKS: Record<string, string> = {
  linkedin: "Its rules forbid automatic reading, and it may block it.",
  indeed:
    "Its rules do not allow programs to read it without permission, and it may block it.",
};

/** How a job site stands now. */
export function gateOf(
  provider: {
    id?: string;
    capability: Record<string, unknown>;
    policy: Record<string, unknown>;
    runtime: Record<string, unknown>;
  },
  now = new Date(),
) {
  const until = provider.runtime.cooldown_until;
  if (provider.capability.supported === false) return "Chai cannot read it";
  if (provider.policy.enabled === false) return "Off";
  const next = provider.runtime.next_allowed_at;
  if (
    typeof next === "string" &&
    new Date(next) > now &&
    (provider.id === "career_ops" ||
      typeof until !== "string" ||
      new Date(next) > new Date(until))
  )
    return `Can visit again ${atTime(next, now)}`;
  if (typeof until === "string" && new Date(until) > now)
    return `Asked us to wait until ${atTime(until, now).replace(/^at /, "")}`;
  return "Ready";
}

/** Seconds between requests as typed: a number from 0 to 3600, or null. */
export function spacing(value: string) {
  const number = Number(value.replace(",", "."));
  if (!value.trim() || !Number.isFinite(number)) return null;
  if (number < 0 || number > 3600) return null;
  return Math.round(number * 10) / 10;
}
