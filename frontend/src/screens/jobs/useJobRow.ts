// What an ad does wherever it stands, in the page of ads, in small print or in
// a table: it takes the place of the keys, and on a touch screen it can be
// swiped or held.
import { useEffect, useRef, type MouseEvent, type PointerEvent } from "react";
import { isStill } from "../../ui/look";
import { LONG_PRESS_MS, PRESS_SLOP, swipeOutcome } from "../../ui/gestures";
import { DELETED, isHidden, type JobSummary } from "./model";
import type { Find } from "./useFind";

type Choice = "shortlisted" | "dismissed" | "keep" | "new";
/** The words on the buttons of a decision. */
export const DECIDE: Record<Choice, string> = {
  shortlisted: "Circle it",
  dismissed: "Put aside",
  keep: "Keep it",
  new: "Take back",
};

/** What can be decided about a job: the first by a swipe right, then left. */
export function choicesOf(job: JobSummary): Choice[] {
  if (job.triage === "new")
    return [isHidden(job) ? "keep" : "shortlisted", "dismissed"];
  return job.triage === "dismissed" ? ["new"] : [];
}

/** The props of an ad's element. */
export function useJobRow(
  job: JobSummary,
  { setCursor, picked, decide, where }: Find,
) {
  const start = useRef<{
    x: number;
    y: number;
    job: JobSummary;
    choices: Choice[];
  } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  // A swipe or a hold has acted: the click after it does nothing.
  const acted = useRef(false);
  useEffect(() => () => clearTimeout(timer.current), []);

  /** Show how far the ad is pulled, and what letting go would do. */
  function pull(ad: HTMLElement, dx: number, words = "") {
    if (!words) {
      ad.style.translate = "";
      delete ad.dataset.pull;
      return;
    }
    if (!isStill()) ad.style.translate = `${dx}px`;
    ad.dataset.pull = words;
    ad.dataset.side = dx > 0 ? "right" : "left";
  }
  /** The finger is gone. */
  function end(ad: HTMLElement) {
    clearTimeout(timer.current);
    start.current = null;
    pull(ad, 0);
  }

  return {
    "data-job": job.id,
    onFocus: () => setCursor(job.id),
    onPointerDown(event: PointerEvent<HTMLElement>) {
      acted.current = false;
      if (event.pointerType !== "touch") return;
      const ad = event.currentTarget;
      start.current = {
        x: event.clientX,
        y: event.clientY,
        job,
        choices: where.get(job.id) === DELETED ? [] : choicesOf(job),
      };
      timer.current = setTimeout(() => {
        acted.current = true;
        end(ad);
        picked.toggle(job.id);
      }, LONG_PRESS_MS);
    },
    onPointerMove(event: PointerEvent<HTMLElement>) {
      const from = start.current;
      if (!from) return;
      const dx = event.clientX - from.x;
      const dy = event.clientY - from.y;
      if (Math.hypot(dx, dy) > PRESS_SLOP) clearTimeout(timer.current);
      if (Math.abs(dy) > Math.abs(dx)) return;
      const choice = from.choices[dx > 0 ? 0 : 1];
      pull(event.currentTarget, dx, choice && DECIDE[choice]);
    },
    onPointerUp(event: PointerEvent<HTMLElement>) {
      const from = start.current;
      const ad = event.currentTarget;
      end(ad);
      if (!from) return;
      const side = swipeOutcome(
        event.clientX - from.x,
        event.clientY - from.y,
        ad.offsetWidth,
      );
      const choice = side && from.choices[side === "right" ? 0 : 1];
      if (!choice) return;
      acted.current = true;
      void decide([from.job], choice);
    },
    onPointerCancel: (event: PointerEvent<HTMLElement>) =>
      end(event.currentTarget),
    onClickCapture(event: MouseEvent) {
      if (!acted.current) return;
      acted.current = false;
      event.preventDefault();
      event.stopPropagation();
    },
    onContextMenu(event: MouseEvent) {
      // Holding a link would open the menu of the browser over the picks.
      if (start.current || acted.current) event.preventDefault();
    },
  };
}
