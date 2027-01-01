// The old CV on its way into the profile. It lives beside the pages: an AI goes
// on reading while the person looks at something else, and what was typed or
// found is a draft in this browser until it is added.
import { useSyncExternalStore } from "react";
import { ApiError, api, call, type Schema } from "../../api/client";
import { afterRefusal } from "../../query/ai";
import { invalidate } from "../../query/query";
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
  /** What was sent to be added, with the key and the place of its first time:
   * sent again, the same content is the same entry. */
  sent: Record<string, { position: number; idempotency_key: string }>;
  /** Why the last try did not work; without it, `read` is still going on. */
  failure: Failure | null;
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
  if (now.text || now.found) keepDraft(DRAFT, now);
  else forgetDraft(DRAFT);
  for (const listener of listeners) listener();
}

/** Begin with the draft of this browser, unless an AI is reading it now. */
export function openDraft() {
  if (running) return;
  now = readDraft(DRAFT, START) ?? START;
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
 * Take the text of a file and return what was there before. A person who went
 * on without it keeps the text they are asked about, and this returns null.
 */
export function takeFile(text: string) {
  const before = now;
  if (before.step !== "paste") return null;
  bring({ text });
  return before;
}

/** Throw everything away: it is added, or the person begins anew. */
export function startAnew() {
  running?.abort();
  running = null;
  bring(START);
}

/** Stop the AI. The text stays. */
export function stopReading() {
  running?.abort();
  running = null;
  bring({ step: "allow" });
}

/** Let the AI read the text, this one time. */
export async function readWithAi(
  sent: string,
  provider: Provider,
  { account, login_version, model, effort }: Uses & Schema<"AIProgram">,
) {
  if (running) return;
  const mine = new AbortController();
  running = mine;
  bring({ step: "read", failure: null, again: false });
  aiAsked();
  try {
    const preview = await call(
      api.POST("/api/v1/career/import/read", {
        body: {
          text: now.text,
          name: now.name,
          sent,
          provider,
          account,
          login_version: login_version ?? null,
          model,
          effort,
          allow_once: true,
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
    // It may be refused for a choice of model that is not the one shown.
    void invalidate(["preparation"]);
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
