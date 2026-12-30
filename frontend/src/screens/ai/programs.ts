// The AI programs chai can ask: who makes them, who is signed in, and why
// one cannot be asked now. Pure: tests/profile-display.test.mjs, tests/desk.test.mjs and
// tests/settings.test.mjs.
import type { Schema } from "../../api/client.ts";
import { thisComputer } from "../../ui/computer.ts";
import { capital } from "../../ui/format.ts";
import { capMarks } from "../jobs/summary.ts";
import { PROGRAMS, PROVIDERS, type Provider } from "./programNames.ts";

export { PROGRAMS, PROVIDERS, type Provider };

/** What went wrong, and what helps. */
export interface Failure {
  what: string;
  help: string;
}

/** chai stopped the run before it could use an answer. */
export const CODEX_WARNING: Failure = {
  what: "Chai stopped because Codex reported a warning.",
  help: "Check your Codex settings before trying again.",
};

/** The program refused the model for this account. */
export const NO_MODEL: Failure = {
  what: "Your account does not have this model.",
  help: "Choose another in Settings.",
};

/** The server starts nothing with a model or an effort the person did not see. */
export const CHOICE_CHANGED: Failure = {
  what: "The model or the effort has changed meanwhile.",
  help: "Nothing was sent. Look at it, then allow it again.",
};

type State = Schema<"AIProgram">["state"];

/** Demo mode applies to every harness in the workspace. */
export const isDemo = (programs?: Schema<"AIPrograms">) =>
  PROVIDERS.every((id) => programs?.[id].state === "demo");

/** Wording that depends on what the harness sends or can search. */
export const DETAILS = {
  claude: {
    work: "CVs, skills, chat, company searches and search suggestions",
    searchHelp: "choose another Claude Code model under Everything else.",
    companySearch: "",
    chatSearch: "",
    retry: "",
    instructions: "",
  },
  codex: {
    work: "CVs, skills, chat and search suggestions. Codex uses Luna for company searches and web searches in chat.",
    searchHelp: "stop company searches and choose another harness.",
    companySearch: ". Chai asks Codex to use saved pages only.",
    chatSearch: "Codex uses saved pages.",
    retry:
      "If Codex tries to open Kununu, Glassdoor or LinkedIn, chai stops the search and tries once more within the daily limit.",
    instructions:
      "Your own instructions for Codex (AGENTS.md), if you have any",
  },
  antigravity: {
    work: "CVs, skills, chat, company searches and search suggestions",
    searchHelp: "choose another Antigravity model under Everything else.",
    companySearch: "",
    chatSearch: "",
    retry: "",
    instructions: "",
    privacy:
      "Google stores what Antigravity gets and uses it to improve its products. People who work for Google may read it. You can change the use in Antigravity's settings.",
    cleanup:
      "A conversation may still be in Antigravity’s history on this computer.",
    unknown:
      "Chai could not see which hooks, tool servers or plugins start with Antigravity.",
    changed: {
      what: "The account or what starts with Antigravity has changed.",
      help: "Check what starts with each run, then allow it again.",
    },
    starts: "Antigravity may start each run with",
    moreModels:
      "Other models may appear after you allow Antigravity to check jobs or look up companies.",
  },
} satisfies Record<Provider, object>;

/** The models a program is offered with: the name it takes, and the short one. */
const MODELS = {
  claude: new Map([
    ["haiku", "Haiku"],
    ["sonnet", "Sonnet"],
    ["opus", "Opus"],
    ["fable", "Fable"],
  ]),
  codex: new Map([
    ["gpt-6-luna", "Luna"],
    ["gpt-6.1-terra", "Terra"],
    ["gpt-6.2-sol", "Sol"],
    ["gpt-6.3-astra", "Astra"],
  ]),
};

/** A saved choice can leave either value open. */
export interface Uses {
  model: string | null;
  effort: Schema<"AIEfforts">[Provider];
}

/** Fill each open choice with the default for this work. */
export function withDefaults(
  id: Provider,
  { model, effort }: Uses,
  defaults: Schema<"RunDefaults">,
) {
  return {
    model: model ?? defaults.models[id],
    effort: id === "antigravity" ? null : (effort ?? defaults.effort),
  };
}

/** What the permission names and the run sends. */
export const usesOf = (
  {
    models,
    efforts,
    defaults,
  }: Pick<Schema<"Preparation">, "models" | "efforts" | "defaults">,
  id: Provider,
) => withDefaults(id, { model: models[id], effort: efforts[id] }, defaults);

/** Antigravity supplies the choices the signed-in account can use. */
export const modelsOf = (id: Provider, program?: Schema<"AIProgram">) =>
  id === "antigravity"
    ? new Map(Object.entries(program?.models ?? {}))
    : MODELS[id];

/** A model as the lists call it, or the name that was typed. */
export const modelName = (
  id: Provider,
  model: string,
  program?: Schema<"AIProgram">,
) => modelsOf(id, program).get(model) ?? model;

/** The same in words: "Opus with high effort". */
export function usesWords(
  id: Provider,
  { model, effort }: Uses,
  program?: Schema<"AIProgram">,
) {
  if (!model) return "an unknown model";
  const name = modelName(id, model, program);
  return effort ? `${name} with ${effort} effort` : name;
}

/** The programs that can be asked. */
export const readyOf = (programs: Schema<"AIPrograms">) =>
  PROVIDERS.filter((one) => programs[one].state === "signed_in");

/** A local choice or the permission comes before the one that is signed in. */
export function chooseAi(
  programs: Schema<"AIPrograms"> | undefined,
  saved: Provider | null,
) {
  const inState = (state: State) =>
    PROVIDERS.filter((id) => programs?.[id].state === state);
  const signedIn = inState("signed_in");
  const elsewhere = inState("not_installed").length === PROVIDERS.length;
  const chosen = saved ?? (signedIn.length === 1 ? signedIn[0] : null);
  return {
    chosen,
    ready: !!chosen && (signedIn.includes(chosen) || (elsewhere && !!saved)),
    elsewhere,
  };
}

/**
 * An account or plan in the program's own words, without the control, format
 * and line characters that could reorder or break the text around it.
 */
export const reported = (text: string | null) =>
  capMarks((text ?? "").replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu, "")).trim();

/** The plan as a person calls it: "Max plan". */
export function planWords(plan: string | null) {
  const name = capital(reported(plan));
  return name && !/\bplan$/i.test(name) ? `${name} plan` : name;
}

/** Why a program cannot be asked now, in the words below its name. */
export const HINT = {
  get not_installed() {
    return `Not on ${thisComputer()}`;
  },
  signed_out: "Found, but signed out",
  unsupported_login: "Found, but signed in without your plan",
  timeout: "Found, but it did not answer",
  failed: "Found, but it did not say who is signed in",
  update_required: "Found, but it needs an update",
  demo: "Not used in a demo",
} satisfies Record<Exclude<State, "signed_in">, string>;

/** What is wrong with a program, and what the person can do about it. */
export function problemOf(id: Provider, state: keyof typeof HINT) {
  const { name } = PROGRAMS[id];
  switch (state) {
    case "not_installed":
      return {
        title: `${name} is not installed`,
        text: `If you want to use it, install it on ${thisComputer()}, then look again.`,
      };
    case "signed_out":
      return {
        title: `${name} is signed out`,
        text: "Sign in, then look again.",
      };
    case "unsupported_login":
      return {
        title: `${name} is signed in without your plan`,
        text: "Chai only uses your own plan. Sign in with it, then look again.",
      };
    case "failed":
      return {
        title: `${name} did not say who is signed in`,
        text: "Open it once yourself, then look again.",
      };
    case "update_required":
      return {
        title: `${name} needs an update`,
        text: "Chai needs a newer version. Update it, then look again.",
      };
    case "demo":
      return {
        title: "This is a demo",
        text: `Chai asks no ${name} here. With your own data it can.`,
      };
    default:
      return {
        title: `${name} did not answer`,
        text: "It may be busy. Look again in a moment.",
      };
  }
}

/** The same as two sentences, or null when the program can be asked. */
export function notReady(
  { state }: Pick<Schema<"AIProgram">, "state">,
  provider: Provider,
): Failure | null {
  if (state === "signed_in") return null;
  const { title, text } = problemOf(provider, state);
  return { what: `${title}.`, help: text };
}
