// Answers that must not land on the next question.
import { useLayoutEffect, useRef } from "react";

/** A second press this soon was meant for what stood there before. */
const READ_MS = 400;

/** Guard presses after the words on the page change. */
export function usePress(shown: string | undefined, guardFirst = true) {
  const previous = useRef<string>(undefined);
  const since = useRef(-Infinity);
  useLayoutEffect(() => {
    if (shown === undefined || shown === previous.current) return;
    if (guardFirst || previous.current !== undefined)
      since.current = performance.now();
    previous.current = shown;
  }, [shown, guardFirst]);
  return (run: () => void) => () => {
    if (performance.now() - since.current > READ_MS) run();
  };
}
