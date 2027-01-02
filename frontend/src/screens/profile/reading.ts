// The old CV on its way into the profile. It lives beside the pages: an AI goes
// on reading while the person looks at something else, and what was typed or
// found is a draft in this browser until it is added.
import { useSyncExternalStore } from "react";
import { ApiError, api, call, type Schema } from "../../api/client";
import { afterRefusal } from "../../query/ai";
import { aiAsked } from "../../query/shell";
import { forgetDraft, keepDraft, readDraft } from "../../ui/drafts";
import { cached } from "./data";
import type { Failure, Provider, Uses } from "../ai/programs";
import { foundByAi, type Found } from "./found";
import { INTERRUPTED, readRefused } from "./importWords";
import { carryOver, type LeftOut } from "./leftOut";

const DRAFT = "cv-import";
/** The most letters a CV may have. */
export const MOST = 100_000;

interface Bringing extends LeftOut {
  text: string;
  step: "paste" | "allow" | "read" | "check";
  found: Found | null;
  /** Older drafts also sent a position. A retry must send the same fields. */
  sent: Record<string, { position?: number; idempotency_key: string }>;
  /** Why the last try did not work; without it, `read` is still going on. */
  failure: Failure | null;
  // These two are not in the draft: one with another field is not opened any more.
  /** The file it came from. */
  file?: { name: string; gaps: string | null };
  /** The harness that was asked last. Another try begins with it. */
  provider?: Provider;
}
const START: Bringing = {
  name: null,
  proposed: null,
  omitted: [],
  again: false,
  text: "",
  step: "paste",
  found: null,
  sent: {},
  failure: null,
};

let now = START;
let running: AbortController | null = null;
const listeners = new Set<() => void>();

/** Take a change, keep it as a draft and tell the page. */
export function bring(change: Partial<Bringing>) {
  if (change.text !== undefined && change.text !== now.text)
    change = { ...carryOver(now, now.text, change.text), ...change };
  now = { ...now, ...change };
  const { file: _, provider: __, ...kept } = now;
  if (now.text || now.found) keepDraft(DRAFT, kept);
  else forgetDraft(DRAFT);
  for (const listener of listeners) listener();
}

/** Begin with the draft of this browser, unless an AI is reading it now. */
export function openDraft() {
  if (running) return;
  const kept = readDraft(DRAFT, START) ?? START;
  now = kept.text === now.text ? { ...now, ...kept } : kept;
  // chai was closed, or the page was loaded again, while the AI was reading.
  // Nothing starts by itself: the person says how it goes on.
  if (now.step === "read" && !now.failure)
    now = { ...now, failure: INTERRUPTED };
}

/** Copy a message into an empty import without disturbing a reading or another draft. */
export function bringMessage(text: string) {
  openDraft();
  if (running || now.found || now.text) return false;
  bring({ text });
  return true;
}

/** What is being brought in. */
export const useBringing = () =>
  useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => now,
  );

/**
 * Go on with the text of a file and return what was there before. A person who went
 * on without it keeps the text on their page, and this returns null.
 */
export function takeFile(text: string, file: Bringing["file"]) {
  const before = now;
  if (before.step !== "paste") return null;
  bring({ text, file, step: text.length > MOST ? "paste" : "allow" });
  return before;
}

/** Throw everything away: it is added, or the person begins anew. */
export function startAnew() {
  running?.abort();
  running = null;
  bring({ ...START, file: undefined, provider: undefined });
}

/** Stop the AI. The text stays. */
export function stopReading() {
  running?.abort();
  running = null;
  bring({ step: "allow" });
}

/** Let the AI read the text. `effort` only says what helps when it takes too long. */
export async function readWithAi(
  sent: string,
  provider: Provider,
  { account, login_version }: Schema<"AIProgram">,
  effort?: Uses["effort"],
) {
  if (running) return;
  const mine = new AbortController();
  running = mine;
  bring({ step: "read", failure: null, again: false, provider });
  aiAsked();
  try {
    const preview = await call(
      api.POST("/api/v1/career/import/read", {
        body: {
          text: now.text,
          // The one that stood on the page, also if chai proposed it or found none.
          name: now.name ?? now.proposed ?? "",
          sent,
          provider,
          account,
          login_version: login_version ?? null,
        },
        signal: mine.signal,
      }),
    );
    if (running !== mine) return;
    bring({
      step: "check",
      found: foundByAi(preview, cached.entries()),
    });
  } catch (error) {
    if (running !== mine) return;
    if (error instanceof ApiError) await afterRefusal(error.code);
    if (running !== mine) return;
    bring({
      // Without any answer chai itself has ended, or cannot be reached.
      failure:
        error instanceof ApiError
          ? readRefused(error, provider, effort)
          : INTERRUPTED,
    });
  } finally {
    if (running === mine) running = null;
  }
}
