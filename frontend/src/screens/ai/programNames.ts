// Apart from programs.ts: a page that only names the program loads no more.
import type { Schema } from "../../api/client.ts";

/** The programs, who gets what is sent, and their own command and page. */
export const PROGRAMS = {
  claude: {
    name: "Claude Code",
    company: "Anthropic",
    signIn: "claude auth login",
    install: "https://code.claude.com/docs/en/setup",
  },
  codex: {
    name: "Codex",
    company: "OpenAI",
    signIn: "codex login",
    install: "https://learn.chatgpt.com/docs/codex/cli",
  },
} as const satisfies Record<keyof Schema<"AIPrograms">, object>;
