// Answers that must not land on the next question.
import { useLayoutEffect, useRef } from "react";

/** A second press this soon was meant for what stood there before. */
const READ_MS = 400;

/** Take a press only once `shown` could be read. It names the words on the page. */
export function usePress(shown: string) {
  const since = useRef(0);
  useLayoutEffect(() => {
    since.current = performance.now();
  }, [shown]);
  return (run: () => void) => () => {
    if (performance.now() - since.current > READ_MS) run();
  };
}
