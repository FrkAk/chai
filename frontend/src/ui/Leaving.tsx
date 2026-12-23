import { useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { TextButton } from "./Button";
import { isKept, isTaken, keepAgain } from "./drafts";
import { Trouble } from "./Trouble";

/**
 * Leaving a form. If this browser cannot keep its draft, the form stays open
 * and says so. `close` leaves the draft, `drop` throws it away.
 */
export function useLeaving(draft: string, close: () => void, drop: () => void) {
  const [held, setHeld] = useState(false);
  const now = useRef(close);
  useLayoutEffect(() => {
    now.current = close;
  });
  return {
    leave: () => {
      // A word still being typed is taken when its field is left.
      const at = document.activeElement as HTMLElement | null;
      flushSync(() => at?.blur());
      keepAgain(draft);
      if (isKept(draft)) return now.current();
      at?.focus();
      setHeld(true);
    },
    noRoom: held && !isKept(draft) && (
      <Trouble
        short={
          isTaken(draft)
            ? "Another window has a draft of this, and chai keeps only one."
            : "This browser has no room for your draft."
        }
      >
        Yours is lost once you close this.{" "}
        <TextButton onClick={drop}>Throw it away</TextButton>
      </Trouble>
    ),
  };
}
