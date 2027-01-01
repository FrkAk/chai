import { useState } from "react";
import { newKey } from "../api/key.ts";

// What was typed and not saved, kept in this browser until it is saved or
// thrown away. Closing a sheet or loading the page again loses nothing.

const PREFIX = "chai-draft:";
/** Whose drafts they are: the workspace that was signed in last. */
const OF = "chai-drafts-of";
/** Signed out: nothing is kept any more until the page is loaded again. */
let over = false;
/** What this page read or wrote last under a key, "" for nothing. */
const own = new Map<string, string>();
/** What this browser did not take: it lives as long as the page. */
const unkept = new Map<string, string>();

/** What is kept under a key, by whichever window. */
function stored(key: string) {
  try {
    return localStorage.getItem(PREFIX + key);
  } catch {
    return null; // Without storage nothing was kept.
  }
}

/** Whether another window keeps a draft of its own under this key. */
export const isTaken = (key: string) =>
  own.has(key) && ![null, own.get(key)].includes(stored(key));

/** Closing the page would lose something: the browser asks first. */
function ask(event: Event) {
  event.preventDefault();
}
/** Hold a draft here, or let it go once it is kept, saved or thrown away. */
function holdHere(key: string, value?: string) {
  if (value === undefined) unkept.delete(key);
  else unkept.set(key, value);
  const change = unkept.size ? "addEventListener" : "removeEventListener";
  globalThis[change]?.("beforeunload", ask);
}

/** Said when a form closes with something in it that was not kept. */
export const DRAFT_STAYS = "Not kept yet. Your draft stays in this browser.";

/** Whether a kept value still has the form the page works with today. */
function fits(kept: unknown, start: unknown) {
  if (kept === null || typeof kept !== typeof start) return kept === start;
  if (typeof start !== "object" || start === null) return true;
  if (Array.isArray(kept) !== Array.isArray(start)) return false;
  if (Array.isArray(start)) return true;
  return (
    Object.keys(start).sort().join() ===
    Object.keys(kept as object)
      .sort()
      .join()
  );
}

/** The kept draft, only to look at it. A form opens it with `readDraft`. */
export function peekDraft<T>(key: string, start: T): T | null {
  try {
    const kept = JSON.parse(unkept.get(key) ?? stored(key) ?? "null");
    return kept !== null && fits(kept, start) ? kept : null;
  } catch {
    return null; // Not JSON: there is no draft.
  }
}

/** The kept draft, or null without one that can be used. It is this page's. */
export function readDraft<T>(key: string, start: T): T | null {
  for (const at of [key, keyFor(key)])
    if (!unkept.has(at)) own.set(at, stored(at) ?? "");
  return peekDraft(key, start);
}

/** Keep words, but never in place of those of another window. */
function store(key: string, words: string) {
  if (over) return;
  try {
    if (isTaken(key)) return holdHere(key, words);
    localStorage.setItem(PREFIX + key, words);
    own.set(key, words);
    holdHere(key);
  } catch {
    holdHere(key, words);
  }
}

/** Keep a draft. One this browser does not take lives as long as the page. */
export const keepDraft = (key: string, value: unknown) =>
  store(key, JSON.stringify(value));

/** What this page holds under a key. */
const held = (key: string) => unkept.get(key) || own.get(key);

/** Whether this page has a draft that is not saved. */
export const hasDraft = (key: string) => !!held(key);

/** Try again to keep what this browser did not take, and the draft `key`. */
export function keepAgain(key = "") {
  for (const at of [...unkept.keys(), key]) {
    const words = held(at);
    if (words) store(at, words);
  }
}

/** The fields of a draft that say something else than in `other`. */
export function differing<T extends object>(draft: T, other: T) {
  const words = (value: unknown) =>
    typeof value === "string" ? value.trim() : JSON.stringify(value);
  return (Object.keys(draft) as (keyof T)[]).filter(
    (field) => words(draft[field]) !== words(other[field]),
  );
}

/** Whether a draft would still be there after the page is closed. */
export const isKept = (key: string) => !unkept.has(key);

/** Whether this browser did not take one of the drafts. */
export const someUnkept = () => unkept.size > 0;

/** Where the key of the record that a draft becomes is kept. */
const keyFor = (key: string) => `${key}:key`;

/**
 * The key to send a draft with, and what was chosen for it the first time. It
 * stays until it is known what became of it, also when the words are thrown
 * away and typed again, so that chai makes only one record of them. A draft of
 * another window has its own.
 */
export function attemptOf<T>(key: string, choice: T) {
  const kept = held(keyFor(key));
  if (kept) return JSON.parse(kept) as { key: string; choice: T };
  const made = { key: newKey(), choice };
  keepDraft(keyFor(key), made);
  return made;
}
export const keyOf = (key: string) => attemptOf(key, null).key;

/** Throw a draft away. It may have been sent: its key stays. */
export function dropDraft(key: string) {
  holdHere(key);
  try {
    if (!isTaken(key)) localStorage.removeItem(PREFIX + key);
  } catch {
    // Without storage nothing was kept.
  }
  own.set(key, "");
}

/** Forget the key of a draft: what comes next is another record. */
export const forgetKey = (key: string) => dropDraft(keyFor(key));

/** Forget a draft that is saved. That of another window stays. */
export function forgetDraft(key: string) {
  dropDraft(key);
  forgetKey(key);
}

/** Forget what was sent, once it is saved. The answer is what came since. */
export function dropSent<T>(key: string, sent: T): T | null {
  const now = held(key);
  if (now && now !== JSON.stringify(sent)) {
    forgetKey(key);
    return JSON.parse(now);
  }
  forgetDraft(key);
  return null;
}

/** Include drafts still held on the page when the browser ran out of room. */
export function draftKeys(prefix = "") {
  const keys = new Set(unkept.keys());
  try {
    for (const key of Object.keys(localStorage))
      if (key.startsWith(PREFIX)) keys.add(key.slice(PREFIX.length));
  } catch {
    // Without storage only the page holds drafts.
  }
  return [...keys].filter((key) => key.startsWith(prefix));
}

/** Forget all drafts of this browser. */
function forgetAll() {
  for (const key of unkept.keys()) holdHere(key);
  own.clear();
  try {
    for (const key of draftKeys()) localStorage.removeItem(PREFIX + key);
  } catch {
    // Without storage nothing was kept.
  }
}

/** Forget all drafts at sign out, and keep no new one from what still runs. */
export function endDrafts() {
  over = true;
  forgetAll();
}

/**
 * Take over the drafts for the workspace that is signed in. After a session
 * that ran out they are its own; those of another workspace are forgotten.
 * Returns whether there was another one: this page may still hold its words.
 */
export function ownDrafts(workspace: string) {
  try {
    const before = localStorage.getItem(OF);
    if (before === workspace) return false;
    forgetAll();
    localStorage.setItem(OF, workspace);
    return before !== null;
  } catch {
    return false; // Without storage nothing was kept.
  }
}

/**
 * A form's value that survives closing and loading again. `key` names the
 * form and the record with its version, so a draft of an older version is not
 * put over a newer one; give the form the same React key. Never keep a
 * password. Returns the value, how to change it, how to go back to `start`
 * once it is saved (`reset`) or thrown away (`drop`), and whether it differs.
 */
export function useDraft<T>(key: string, start: T) {
  const [value, setValue] = useState(() => readDraft(key, start) ?? start);
  const changed = JSON.stringify(value) !== JSON.stringify(start);
  /** Take a new value and keep it, or forget a draft that says nothing new. */
  function change(next: T) {
    setValue(next);
    if (JSON.stringify(next) === JSON.stringify(start)) dropDraft(key);
    else keepDraft(key, next);
  }
  /** Go back to the start: what was typed is saved. */
  function reset() {
    forgetDraft(key);
    setValue(start);
  }
  /** The same, but it is thrown away. */
  function drop() {
    dropDraft(key);
    setValue(start);
  }
  return { value, change, reset, drop, changed };
}
