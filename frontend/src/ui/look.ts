// What a person chooses for this browser: the look, the light of the street and
// who walks it, moving pictures, the plain list and only new jobs in their
// languages.
// public/assets/look.js shows the look and the movement on <html>, before the
// first paint and after every choice.
import { useCallback, useSyncExternalStore } from "react";
import type { Light } from "./art";

/** Who can walk the street besides the figure with the red hat. */
export const WALKERS = [
  "bob",
  "short",
  "tail",
  "beard",
  "long",
  "bald",
  "wrapped",
  "fringe",
  "round",
  "parted",
] as const;
export type Walker = (typeof WALKERS)[number];

/** Every choice with its values. The first one is the start value. */
const CHOICES = {
  look: ["computer", "light", "dark"],
  street: ["clock", "dawn", "day"],
  motion: ["moving", "still"],
  you: ["", ...WALKERS],
  "list-only": ["no", "yes"],
  "my-languages": ["no", "yes"],
} as const;
type ChoiceName = keyof typeof CHOICES;
type ChoiceValue<N extends ChoiceName> = (typeof CHOICES)[N][number];

const CHOSEN = "chai-choice";
/** Choices that storage refused: they last for this page. */
const unsaved = new Map<ChoiceName, string>();

/** The value chosen in this browser, or the start value. */
export function readChoice<N extends ChoiceName>(name: N): ChoiceValue<N> {
  const values: readonly ChoiceValue<N>[] = CHOICES[name];
  let kept = unsaved.get(name) ?? null;
  try {
    kept ??= localStorage.getItem(`chai-${name}`);
  } catch {
    // Storage can be refused; the start value then holds.
  }
  return values.find((value) => value === kept) ?? values[0];
}

/** Keep a value in this browser and show it at once. */
export function choose<N extends ChoiceName>(name: N, value: ChoiceValue<N>) {
  unsaved.delete(name);
  try {
    localStorage.setItem(`chai-${name}`, value);
  } catch {
    unsaved.set(name, value);
  }
  window.dispatchEvent(new CustomEvent(CHOSEN, { detail: { name, value } }));
}

/** Call `changed` after every choice, until the returned function runs. */
function subscribe(changed: () => void) {
  window.addEventListener(CHOSEN, changed);
  return () => window.removeEventListener(CHOSEN, changed);
}

/** A choice of this browser, and a setter that shows and keeps it. */
export function useChoice<N extends ChoiceName>(name: N) {
  const value = useSyncExternalStore(subscribe, () => readChoice(name));
  const set = useCallback((next: ChoiceValue<N>) => choose(name, next), [name]);
  return [value, set] as const;
}

/** Whether chai is dark now, by choice or like the computer. */
export const isDark = () => document.documentElement.dataset.theme === "dark";

/**
 * The light on the street: the one chosen, else dawn before 9:00, from 17:00
 * and in the dark look.
 */
export function streetLight(now = new Date()): Light {
  const chosen = readChoice("street");
  if (chosen !== "clock") return chosen;
  const hour = now.getHours();
  return isDark() || hour < 9 || hour >= 17 ? "dawn" : "day";
}

/** The light can change with the look of the computer and while chai was away. */
function onLight(changed: () => void) {
  const systemLook = matchMedia("(prefers-color-scheme: dark)");
  document.addEventListener("visibilitychange", changed);
  systemLook.addEventListener("change", changed);
  // Paper is light: what was drawn again while printing is read once more.
  window.addEventListener("afterprint", changed);
  return () => {
    window.removeEventListener("afterprint", changed);
    document.removeEventListener("visibilitychange", changed);
    systemLook.removeEventListener("change", changed);
  };
}

/** The light on the street now. It is read again with every choice and visit. */
export function useStreetLight() {
  useChoice("look");
  useChoice("street");
  return useSyncExternalStore(onLight, () => streetLight());
}

/** `isDark`, for a part that shows it. */
export function useDark() {
  useChoice("look");
  return useSyncExternalStore(onLight, isDark);
}

/** Whether nothing may move: chosen here, or asked for by the computer. */
export function isStill() {
  return (
    readChoice("motion") === "still" ||
    matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}
